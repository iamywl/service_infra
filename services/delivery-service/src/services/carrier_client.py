"""
택배사 API 클라이언트 (Mock)
실제 CJ대한통운, 롯데택배 등의 API를 모사한다.
"""
import random
import uuid
from datetime import datetime, timedelta, timezone

import structlog

from src.models.delivery import Carrier, ShipmentStatus

logger = structlog.get_logger()

# 택배사별 추적 시나리오 (한국 물류 허브 기반)
TRACKING_SCENARIOS: dict[Carrier, list[dict]] = {
    Carrier.CJ: [
        {"status": ShipmentStatus.PICKED_UP, "location": "서울 강남 집하점", "description": "상품을 인수하였습니다"},
        {"status": ShipmentStatus.IN_TRANSIT, "location": "서울 송파 Hub", "description": "서울 송파 Hub에서 분류 중입니다"},
        {"status": ShipmentStatus.IN_TRANSIT, "location": "대전 허브 터미널", "description": "대전 허브 터미널에 도착하였습니다"},
        {"status": ShipmentStatus.IN_TRANSIT, "location": "부산 사상 Hub", "description": "부산 사상 Hub에서 분류 중입니다"},
        {"status": ShipmentStatus.OUT_FOR_DELIVERY, "location": "부산 해운대 배송센터", "description": "배달 준비 중입니다"},
        {"status": ShipmentStatus.DELIVERED, "location": "부산 해운대구", "description": "배달 완료되었습니다 (문 앞)"},
    ],
    Carrier.LOTTE: [
        {"status": ShipmentStatus.PICKED_UP, "location": "서울 영등포 집하", "description": "택배 접수 완료"},
        {"status": ShipmentStatus.IN_TRANSIT, "location": "서울 물류센터", "description": "간선 상차 완료"},
        {"status": ShipmentStatus.IN_TRANSIT, "location": "대전 물류센터", "description": "간선 하차 완료"},
        {"status": ShipmentStatus.IN_TRANSIT, "location": "대구 물류센터", "description": "간선 상차 완료"},
        {"status": ShipmentStatus.OUT_FOR_DELIVERY, "location": "대구 수성 배송점", "description": "배송 출발"},
        {"status": ShipmentStatus.DELIVERED, "location": "대구 수성구", "description": "배송 완료 (경비실)"},
    ],
    Carrier.HANJIN: [
        {"status": ShipmentStatus.PICKED_UP, "location": "서울 마포 영업소", "description": "집하 처리"},
        {"status": ShipmentStatus.IN_TRANSIT, "location": "서울 Mega Hub", "description": "허브 도착 및 분류"},
        {"status": ShipmentStatus.IN_TRANSIT, "location": "광주 허브", "description": "허브 간 이동 완료"},
        {"status": ShipmentStatus.OUT_FOR_DELIVERY, "location": "광주 북구 영업소", "description": "배송 출발"},
        {"status": ShipmentStatus.DELIVERED, "location": "광주 북구", "description": "배송 완료 (본인 수령)"},
    ],
    Carrier.POST: [
        {"status": ShipmentStatus.PICKED_UP, "location": "서울 종로우체국", "description": "접수"},
        {"status": ShipmentStatus.IN_TRANSIT, "location": "서울교환센터", "description": "발송"},
        {"status": ShipmentStatus.IN_TRANSIT, "location": "인천교환센터", "description": "도착"},
        {"status": ShipmentStatus.OUT_FOR_DELIVERY, "location": "인천 남동우체국", "description": "배달 준비"},
        {"status": ShipmentStatus.DELIVERED, "location": "인천 남동구", "description": "배달 완료"},
    ],
}

KST = timezone(timedelta(hours=9))


class CarrierClient:
    """택배사 Mock API 클라이언트"""

    @staticmethod
    def generate_tracking_number(carrier: Carrier) -> str:
        """택배사별 운송장번호 생성"""
        prefix_map = {
            Carrier.CJ: "CJ",
            Carrier.LOTTE: "LT",
            Carrier.HANJIN: "HJ",
            Carrier.POST: "EP",
        }
        prefix = prefix_map[carrier]
        number = random.randint(100000000000, 999999999999)
        return f"{prefix}{number}"

    @staticmethod
    def get_tracking_events(
        carrier: Carrier,
        base_time: datetime | None = None,
    ) -> list[dict]:
        """
        택배사 추적 API Mock 호출.
        실 운영에서는 httpx로 택배사 API를 호출하여 파싱한다.
        """
        scenario = TRACKING_SCENARIOS.get(carrier, TRACKING_SCENARIOS[Carrier.CJ])
        if base_time is None:
            base_time = datetime.now(KST) - timedelta(days=2)

        events = []
        current_time = base_time
        for step in scenario:
            current_time += timedelta(hours=random.randint(2, 12))
            events.append(
                {
                    "status": step["status"],
                    "location": step["location"],
                    "description": step["description"],
                    "event_at": current_time,
                }
            )
        return events

    @staticmethod
    def estimate_delivery_days(carrier: Carrier, zipcode: str) -> int:
        """배송 예상 소요일 계산 (Mock)"""
        # 수도권 우편번호 (0~2로 시작)
        if zipcode[:1] in ("0", "1", "2"):
            return 1 if carrier == Carrier.CJ else 2
        # 경상/전라/충청
        if zipcode[:1] in ("3", "4", "5", "6"):
            return 2 if carrier == Carrier.CJ else 3
        # 제주 및 도서산간
        return 3 if carrier == Carrier.CJ else 4
