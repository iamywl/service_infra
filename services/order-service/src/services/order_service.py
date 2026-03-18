"""
주문 핵심 비즈니스 로직
- Saga 패턴을 통한 분산 트랜잭션 관리
- 주문 상태 머신 검증
"""

import math
import uuid
from datetime import datetime, date, timedelta, timezone
from decimal import Decimal
from typing import Optional

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.models.order import (
    Order,
    OrderItem,
    OrderStateHistory,
    OrderStatus,
    VALID_TRANSITIONS,
)
from src.repositories.order_repository import OrderRepository
from src.schemas.order import (
    OrderCreate,
    OrderResponse,
    OrderDetailResponse,
    OrderListResponse,
    OrderItemResponse,
    OrderStateHistoryResponse,
)
from src.services.cart_service import CartService
from src.services.saga_orchestrator import (
    SagaOrchestrator,
    SagaContext,
    ReserveInventoryStep,
    ProcessPaymentStep,
)

logger = structlog.get_logger()
settings = get_settings()


def _generate_order_number() -> str:
    """주문번호 생성: ORD-YYYYMMDD-XXXXX"""
    today = date.today().strftime("%Y%m%d")
    suffix = uuid.uuid4().hex[:5].upper()
    return f"ORD-{today}-{suffix}"


class OrderService:
    def __init__(
        self,
        session: AsyncSession,
        cart_service: CartService,
        publisher=None,
    ):
        self.session = session
        self.repo = OrderRepository(session)
        self.cart_service = cart_service
        self.publisher = publisher

    async def create_order(
        self, user_id: str, order_data: OrderCreate
    ) -> OrderDetailResponse:
        """
        주문 생성 (체크아웃 프로세스)
        1. 장바구니 검증 및 아이템 조회
        2. 재고 확인 / 가격 재계산
        3. 주문 레코드 생성
        4. Saga 실행 (재고 예약 -> 결제 요청)
        5. 장바구니 비우기
        """
        # 1. 장바구니 아이템 조회 (최신 가격/재고 검증 포함)
        cart_items = await self.cart_service.get_cart_items_for_checkout(user_id)
        if not cart_items:
            raise ValueError("장바구니가 비어있습니다")

        # 2. 재고 확인
        for item in cart_items:
            available = item.get("available_stock", 0)
            if item["quantity"] > available:
                raise ValueError(
                    f"'{item.get('product_name', '')}' 재고 부족 "
                    f"(요청: {item['quantity']}, 재고: {available})"
                )

        # 3. 금액 계산
        total_amount = sum(
            Decimal(str(item["subtotal"])) for item in cart_items
        )
        # 배송비: 50,000원 이상 무료, 미만 3,000원
        shipping_fee = Decimal("0") if total_amount >= Decimal("50000") else Decimal("3000")
        discount_amount = Decimal("0")  # 쿠폰/할인 로직은 추후 확장
        final_amount = total_amount + shipping_fee - discount_amount

        # 4. 주문 생성
        order_id = str(uuid.uuid4())
        order_number = _generate_order_number()

        order = Order(
            id=order_id,
            order_number=order_number,
            user_id=user_id,
            status=OrderStatus.CREATED,
            total_amount=total_amount,
            shipping_fee=shipping_fee,
            discount_amount=discount_amount,
            final_amount=final_amount,
            shipping_address_id=order_data.shipping.shipping_address_id,
            recipient_name=order_data.shipping.recipient_name,
            recipient_phone=order_data.shipping.recipient_phone,
            shipping_zipcode=order_data.shipping.shipping_zipcode,
            shipping_address1=order_data.shipping.shipping_address1,
            shipping_address2=order_data.shipping.shipping_address2,
            order_note=order_data.order_note,
        )

        # 주문 아이템 생성
        order_items = []
        for item in cart_items:
            order_item = OrderItem(
                order_id=order_id,
                product_id=item["product_id"],
                sku_id=item["sku_id"],
                product_name=item.get("product_name", ""),
                sku_option_name=item.get("sku_option_name"),
                unit_price=Decimal(str(item["unit_price"])),
                quantity=item["quantity"],
                subtotal=Decimal(str(item["subtotal"])),
            )
            order_items.append(order_item)

        order.items = order_items

        # 초기 상태 이력
        history = OrderStateHistory(
            order_id=order_id,
            from_status=None,
            to_status=OrderStatus.CREATED.value,
            reason="주문 생성",
            changed_by=user_id,
        )
        order.state_history = [history]

        await self.repo.create_order(order)

        # 5. Saga 실행
        saga_context = SagaContext(order_id=order_id, user_id=user_id)
        saga_context.set("order_items", [
            {
                "product_id": item["product_id"],
                "sku_id": item["sku_id"],
                "quantity": item["quantity"],
            }
            for item in cart_items
        ])
        saga_context.set("final_amount", str(final_amount))
        saga_context.set("order_number", order_number)

        steps = [ReserveInventoryStep()]
        if self.publisher:
            steps.append(ProcessPaymentStep(self.publisher))

        saga = SagaOrchestrator(steps)
        saga_success = await saga.execute(saga_context)

        if not saga_success:
            # Saga 실패 -> 주문 취소
            await self._transition_status(
                order, OrderStatus.CANCELLED, reason="Saga 실패로 자동 취소", changed_by="system"
            )
            raise ValueError("주문 처리 중 오류가 발생했습니다. 잠시 후 다시 시도해주세요.")

        # 결제 대기 상태로 전환
        await self._transition_status(
            order, OrderStatus.PENDING_PAYMENT, reason="결제 대기", changed_by="system"
        )

        # 6. 장바구니 비우기
        await self.cart_service.clear_cart(user_id)

        logger.info(
            "order_created",
            order_id=order_id,
            order_number=order_number,
            final_amount=str(final_amount),
        )

        await self.session.flush()
        return self._to_detail_response(order)

    async def get_order(self, order_id: str, user_id: str) -> Optional[OrderDetailResponse]:
        """주문 상세 조회"""
        order = await self.repo.get_by_id(order_id)
        if not order or order.user_id != user_id:
            return None
        return self._to_detail_response(order)

    async def list_orders(
        self,
        user_id: str,
        status: Optional[str] = None,
        page: int = 1,
        size: int = 20,
    ) -> OrderListResponse:
        """주문 목록 조회"""
        order_status = OrderStatus(status) if status else None
        orders, total = await self.repo.list_by_user(user_id, order_status, page, size)

        return OrderListResponse(
            items=[self._to_response(o) for o in orders],
            total=total,
            page=page,
            size=size,
            pages=math.ceil(total / size) if total > 0 else 0,
        )

    async def cancel_order(
        self, order_id: str, user_id: str, reason: Optional[str] = None
    ) -> Optional[OrderDetailResponse]:
        """
        주문 취소
        - CREATED 또는 PENDING_PAYMENT 상태에서만 가능
        - 재고 복구 이벤트 발행
        """
        order = await self.repo.get_by_id(order_id)
        if not order or order.user_id != user_id:
            return None

        if order.status not in (OrderStatus.CREATED, OrderStatus.PENDING_PAYMENT):
            raise ValueError(
                f"현재 상태({order.status.value})에서는 취소할 수 없습니다. "
                "결제 완료 이후에는 환불을 요청해주세요."
            )

        await self._transition_status(
            order,
            OrderStatus.CANCELLED,
            reason=reason or "사용자 취소 요청",
            changed_by=user_id,
        )

        # 취소 이벤트 발행 (재고 복구, 결제 취소)
        if self.publisher:
            await self.publisher.publish(
                "order.cancelled",
                {
                    "order_id": order_id,
                    "user_id": user_id,
                    "reason": reason or "사용자 취소 요청",
                    "items": [
                        {
                            "product_id": item.product_id,
                            "sku_id": item.sku_id,
                            "quantity": item.quantity,
                        }
                        for item in order.items
                    ],
                },
            )

        logger.info("order_cancelled", order_id=order_id, reason=reason)
        return self._to_detail_response(order)

    async def update_order_status(
        self,
        order_id: str,
        new_status: OrderStatus,
        reason: Optional[str] = None,
        changed_by: Optional[str] = None,
    ) -> Optional[Order]:
        """
        주문 상태 업데이트 (상태 머신 검증 포함)
        - 내부 서비스 / 이벤트 핸들러에서 호출
        """
        order = await self.repo.get_by_id(order_id)
        if not order:
            return None

        await self._transition_status(order, new_status, reason, changed_by)

        # 상태별 타임스탬프 업데이트
        now = datetime.now(timezone.utc)
        if new_status == OrderStatus.PAID:
            order.paid_at = now
        elif new_status == OrderStatus.SHIPPED:
            order.shipped_at = now
        elif new_status == OrderStatus.DELIVERED:
            order.delivered_at = now
        elif new_status == OrderStatus.COMPLETED:
            order.completed_at = now
        elif new_status == OrderStatus.CANCELLED:
            order.cancelled_at = now

        await self.repo.update(order)

        # 이벤트 발행
        if self.publisher:
            event_name = f"order.{new_status.value.lower()}"
            if new_status == OrderStatus.PAID:
                event_name = "order.confirmed"
            await self.publisher.publish(
                event_name,
                {
                    "order_id": order_id,
                    "user_id": order.user_id,
                    "status": new_status.value,
                    "order_number": order.order_number,
                },
            )

        return order

    async def auto_complete_orders(self) -> int:
        """
        자동 구매확정: 배송 완료 후 N일 경과 시 자동 완료 처리
        - 스케줄러에서 주기적으로 호출
        """
        threshold = datetime.now(timezone.utc) - timedelta(days=settings.AUTO_COMPLETE_DAYS)
        orders = await self.repo.get_delivered_orders_for_auto_complete(threshold)

        count = 0
        for order in orders:
            try:
                await self._transition_status(
                    order,
                    OrderStatus.COMPLETED,
                    reason=f"배송 완료 후 {settings.AUTO_COMPLETE_DAYS}일 경과, 자동 구매확정",
                    changed_by="system",
                )
                order.completed_at = datetime.now(timezone.utc)
                await self.repo.update(order)

                if self.publisher:
                    await self.publisher.publish(
                        "order.completed",
                        {
                            "order_id": order.id,
                            "user_id": order.user_id,
                            "order_number": order.order_number,
                            "auto_completed": True,
                        },
                    )
                count += 1
            except Exception as e:
                logger.error(
                    "auto_complete_failed", order_id=order.id, error=str(e)
                )

        logger.info("auto_complete_finished", completed_count=count)
        return count

    async def get_order_history(
        self, order_id: str, user_id: str
    ) -> Optional[list[OrderStateHistoryResponse]]:
        """주문 상태 변경 이력 조회"""
        order = await self.repo.get_by_id(order_id)
        if not order or order.user_id != user_id:
            return None

        histories = await self.repo.get_state_history(order_id)
        return [
            OrderStateHistoryResponse.model_validate(h) for h in histories
        ]

    async def _transition_status(
        self,
        order: Order,
        new_status: OrderStatus,
        reason: Optional[str] = None,
        changed_by: Optional[str] = None,
    ) -> None:
        """상태 전이 (유효성 검증 포함)"""
        current = order.status
        allowed = VALID_TRANSITIONS.get(current, [])

        if new_status not in allowed:
            raise ValueError(
                f"상태 전이 불가: {current.value} -> {new_status.value}. "
                f"허용된 전이: {[s.value for s in allowed]}"
            )

        # 상태 변경 이력 기록
        history = OrderStateHistory(
            order_id=order.id,
            from_status=current.value,
            to_status=new_status.value,
            reason=reason,
            changed_by=changed_by,
        )
        await self.repo.add_state_history(history)

        order.status = new_status
        logger.info(
            "order_status_changed",
            order_id=order.id,
            from_status=current.value,
            to_status=new_status.value,
        )

    def _to_response(self, order: Order) -> OrderResponse:
        return OrderResponse.model_validate(order)

    def _to_detail_response(self, order: Order) -> OrderDetailResponse:
        return OrderDetailResponse(
            **OrderResponse.model_validate(order).model_dump(),
            items=[OrderItemResponse.model_validate(item) for item in order.items],
            state_history=[
                OrderStateHistoryResponse.model_validate(h)
                for h in order.state_history
            ],
        )
