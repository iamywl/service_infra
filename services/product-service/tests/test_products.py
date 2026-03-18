"""
상품 API 테스트
SQLite async in-memory 를 사용하여 외부 의존성 없이 테스트한다.
"""
import uuid
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from jose import jwt
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.config import get_settings
from src.models import Base, get_db

settings = get_settings()

# ── 테스트용 DB 설정 ──

TEST_DB_URL = "sqlite+aiosqlite:///./test_product.db"

test_engine = create_async_engine(TEST_DB_URL, echo=False)
test_session_factory = async_sessionmaker(
    test_engine, class_=AsyncSession, expire_on_commit=False
)


async def override_get_db():
    async with test_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def create_test_token(user_id: str | None = None) -> str:
    """테스트용 JWT 토큰 생성"""
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id or str(uuid.uuid4()),
        "exp": now + timedelta(hours=1),
        "iat": now,
        "type": "access",
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


# ── Fixtures ──


@pytest_asyncio.fixture(autouse=True)
async def setup_db():
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture
async def client():
    with (
        patch("src.api.v1.products.publish_event", new_callable=AsyncMock),
        patch("src.events.consumer.start_consuming", new_callable=AsyncMock),
    ):
        from src.main import app

        app.dependency_overrides[get_db] = override_get_db

        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as ac:
            yield ac

        app.dependency_overrides.clear()


@pytest_asyncio.fixture
def auth_headers():
    token = create_test_token()
    return {"Authorization": f"Bearer {token}"}


# ── 테스트 케이스 ──

SAMPLE_PRODUCT = {
    "name": "테스트 상품",
    "slug": "test-product",
    "description": "테스트용 상품입니다",
    "base_price": "29900.00",
    "brand": "테스트브랜드",
    "skus": [
        {
            "sku_code": "TST-BLK-L",
            "option_name": "색상: 블랙 / 사이즈: L",
            "additional_price": "0",
            "stock_quantity": 100,
        }
    ],
}


@pytest.mark.asyncio
async def test_create_product(client: AsyncClient, auth_headers: dict):
    """상품 생성"""
    response = await client.post(
        "/api/v1/products", json=SAMPLE_PRODUCT, headers=auth_headers
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "테스트 상품"
    assert data["base_price"] == "29900.00"
    assert len(data["skus"]) == 1
    assert data["skus"][0]["sku_code"] == "TST-BLK-L"


@pytest.mark.asyncio
async def test_create_product_unauthorized(client: AsyncClient):
    """인증 없이 상품 생성 시 403"""
    response = await client.post("/api/v1/products", json=SAMPLE_PRODUCT)
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_list_products_empty(client: AsyncClient):
    """빈 상품 목록"""
    response = await client.get("/api/v1/products")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 0
    assert data["items"] == []


@pytest.mark.asyncio
async def test_list_products_with_data(client: AsyncClient, auth_headers: dict):
    """상품 생성 후 목록 조회"""
    await client.post("/api/v1/products", json=SAMPLE_PRODUCT, headers=auth_headers)
    response = await client.get("/api/v1/products")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["name"] == "테스트 상품"


@pytest.mark.asyncio
async def test_get_product_detail(client: AsyncClient, auth_headers: dict):
    """상품 상세 조회"""
    create_resp = await client.post(
        "/api/v1/products", json=SAMPLE_PRODUCT, headers=auth_headers
    )
    product_id = create_resp.json()["id"]

    response = await client.get(f"/api/v1/products/{product_id}")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == product_id
    assert len(data["skus"]) == 1


@pytest.mark.asyncio
async def test_get_product_not_found(client: AsyncClient):
    """존재하지 않는 상품 조회 시 404"""
    fake_id = str(uuid.uuid4())
    response = await client.get(f"/api/v1/products/{fake_id}")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_product(client: AsyncClient, auth_headers: dict):
    """상품 수정"""
    create_resp = await client.post(
        "/api/v1/products", json=SAMPLE_PRODUCT, headers=auth_headers
    )
    product_id = create_resp.json()["id"]

    response = await client.put(
        f"/api/v1/products/{product_id}",
        json={"name": "수정된 상품명", "base_price": "39900.00"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["name"] == "수정된 상품명"


@pytest.mark.asyncio
async def test_delete_product(client: AsyncClient, auth_headers: dict):
    """상품 소프트 삭제"""
    create_resp = await client.post(
        "/api/v1/products", json=SAMPLE_PRODUCT, headers=auth_headers
    )
    product_id = create_resp.json()["id"]

    response = await client.delete(
        f"/api/v1/products/{product_id}", headers=auth_headers
    )
    assert response.status_code == 204

    # 삭제 후 목록에서 조회 안 됨 (is_active=False)
    list_resp = await client.get("/api/v1/products")
    assert list_resp.json()["total"] == 0


@pytest.mark.asyncio
async def test_get_product_variants(client: AsyncClient, auth_headers: dict):
    """상품 SKU 목록 조회"""
    create_resp = await client.post(
        "/api/v1/products", json=SAMPLE_PRODUCT, headers=auth_headers
    )
    product_id = create_resp.json()["id"]

    response = await client.get(f"/api/v1/products/{product_id}/variants")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["option_name"] == "색상: 블랙 / 사이즈: L"


@pytest.mark.asyncio
async def test_health_check(client: AsyncClient):
    """헬스체크"""
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
