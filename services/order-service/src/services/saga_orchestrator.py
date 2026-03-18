"""
Saga 패턴 구현: 분산 트랜잭션 오케스트레이터

각 SagaStep은 execute()와 compensate()를 가지며,
실행 중 실패 시 역순으로 보상 트랜잭션을 수행한다.
"""

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx
import structlog

from src.config import get_settings

logger = structlog.get_logger()
settings = get_settings()


@dataclass
class SagaContext:
    """Saga 실행 컨텍스트: 각 단계 간 데이터 공유"""
    order_id: str
    user_id: str
    data: dict = field(default_factory=dict)

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)


class SagaStep(ABC):
    """Saga 단계 추상 클래스"""

    @property
    @abstractmethod
    def name(self) -> str:
        """단계 이름"""
        pass

    @abstractmethod
    async def execute(self, context: SagaContext) -> bool:
        """정방향 실행: 성공 시 True, 실패 시 False"""
        pass

    @abstractmethod
    async def compensate(self, context: SagaContext) -> None:
        """보상 트랜잭션: 실패 시 이전 상태로 복구"""
        pass


class ReserveInventoryStep(SagaStep):
    """재고 예약 단계: product-service에 재고 차감 요청"""

    @property
    def name(self) -> str:
        return "reserve_inventory"

    async def execute(self, context: SagaContext) -> bool:
        items = context.get("order_items", [])
        reserved_items = []

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                for item in items:
                    response = await client.post(
                        f"{settings.PRODUCT_SERVICE_URL}/api/v1/inventory/reserve",
                        json={
                            "order_id": context.order_id,
                            "product_id": item["product_id"],
                            "sku_id": item["sku_id"],
                            "quantity": item["quantity"],
                        },
                    )
                    if response.status_code != 200:
                        logger.warning(
                            "inventory_reserve_failed",
                            product_id=item["product_id"],
                            sku_id=item["sku_id"],
                            status=response.status_code,
                        )
                        # 이미 예약된 재고 롤백
                        context.set("reserved_items", reserved_items)
                        return False

                    reserved_items.append(item)

            context.set("reserved_items", reserved_items)
            logger.info("inventory_reserved", order_id=context.order_id, count=len(reserved_items))
            return True

        except httpx.RequestError as e:
            logger.error("inventory_service_error", error=str(e))
            context.set("reserved_items", reserved_items)
            return False

    async def compensate(self, context: SagaContext) -> None:
        """예약한 재고 복구"""
        reserved_items = context.get("reserved_items", [])
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                for item in reserved_items:
                    await client.post(
                        f"{settings.PRODUCT_SERVICE_URL}/api/v1/inventory/release",
                        json={
                            "order_id": context.order_id,
                            "product_id": item["product_id"],
                            "sku_id": item["sku_id"],
                            "quantity": item["quantity"],
                        },
                    )
            logger.info("inventory_released", order_id=context.order_id)
        except Exception as e:
            # 보상 실패 시 알림 (수동 처리 필요)
            logger.critical(
                "inventory_release_failed",
                order_id=context.order_id,
                error=str(e),
            )


class ProcessPaymentStep(SagaStep):
    """결제 처리 단계: payment-service에 결제 요청 발행"""

    def __init__(self, publisher):
        self.publisher = publisher

    @property
    def name(self) -> str:
        return "process_payment"

    async def execute(self, context: SagaContext) -> bool:
        """결제 이벤트 발행 (비동기 처리)"""
        try:
            await self.publisher.publish(
                "order.created",
                {
                    "order_id": context.order_id,
                    "user_id": context.user_id,
                    "amount": str(context.get("final_amount", "0")),
                    "order_number": context.get("order_number"),
                },
            )
            logger.info("payment_requested", order_id=context.order_id)
            return True
        except Exception as e:
            logger.error("payment_request_failed", error=str(e))
            return False

    async def compensate(self, context: SagaContext) -> None:
        """결제 취소 이벤트 발행"""
        try:
            await self.publisher.publish(
                "order.cancelled",
                {
                    "order_id": context.order_id,
                    "user_id": context.user_id,
                    "reason": "saga_compensation",
                },
            )
            logger.info("payment_cancel_requested", order_id=context.order_id)
        except Exception as e:
            logger.critical(
                "payment_cancel_failed",
                order_id=context.order_id,
                error=str(e),
            )


class SagaOrchestrator:
    """Saga 오케스트레이터: 단계별 실행 및 보상 관리"""

    def __init__(self, steps: list[SagaStep]):
        self.steps = steps

    async def execute(self, context: SagaContext) -> bool:
        """
        Saga 실행: 각 단계를 순차 실행.
        실패 시 이미 완료된 단계를 역순으로 보상.
        """
        completed_steps: list[SagaStep] = []

        for step in self.steps:
            logger.info("saga_step_start", step=step.name, order_id=context.order_id)

            success = await step.execute(context)
            if not success:
                logger.warning(
                    "saga_step_failed",
                    step=step.name,
                    order_id=context.order_id,
                )
                # 역순으로 보상 트랜잭션 실행
                for completed_step in reversed(completed_steps):
                    logger.info(
                        "saga_compensating",
                        step=completed_step.name,
                        order_id=context.order_id,
                    )
                    await completed_step.compensate(context)

                return False

            completed_steps.append(step)
            logger.info("saga_step_completed", step=step.name, order_id=context.order_id)

        logger.info("saga_completed", order_id=context.order_id)
        return True
