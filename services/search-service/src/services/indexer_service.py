"""
Elasticsearch 인덱싱 서비스
상품 색인 생성, 업데이트, 삭제, 벌크 리인덱싱
"""
import structlog
from elasticsearch import AsyncElasticsearch
from elasticsearch.helpers import async_bulk

from src.config import get_settings

logger = structlog.get_logger()
settings = get_settings()

# nori 한국어 분석기를 활용한 인덱스 매핑 설정
PRODUCT_INDEX_SETTINGS = {
    "settings": {
        "analysis": {
            "analyzer": {
                "nori_analyzer": {
                    "type": "custom",
                    "tokenizer": "nori_tokenizer",
                    "filter": ["nori_readingform", "lowercase"],
                },
                "autocomplete_analyzer": {
                    "type": "custom",
                    "tokenizer": "standard",
                    "filter": ["lowercase", "edge_ngram_filter"],
                },
            },
            "filter": {
                "edge_ngram_filter": {
                    "type": "edge_ngram",
                    "min_gram": 1,
                    "max_gram": 20,
                }
            },
        },
        "number_of_shards": 2,
        "number_of_replicas": 1,
    },
    "mappings": {
        "properties": {
            "name": {
                "type": "text",
                "analyzer": "nori_analyzer",
                "fields": {
                    "keyword": {"type": "keyword"},
                    "nori": {"type": "text", "analyzer": "nori_analyzer"},
                    "autocomplete": {
                        "type": "text",
                        "analyzer": "autocomplete_analyzer",
                        "search_analyzer": "standard",
                    },
                },
            },
            "description": {
                "type": "text",
                "analyzer": "nori_analyzer",
            },
            "price": {"type": "integer"},
            "sale_price": {"type": "integer"},
            "brand": {
                "type": "text",
                "analyzer": "nori_analyzer",
                "fields": {"keyword": {"type": "keyword"}},
            },
            "category": {
                "type": "text",
                "analyzer": "nori_analyzer",
                "fields": {"keyword": {"type": "keyword"}},
            },
            "image_url": {"type": "keyword", "index": False},
            "rating_avg": {"type": "float"},
            "review_count": {"type": "integer"},
            "is_active": {"type": "boolean"},
            "created_at": {"type": "date"},
            "updated_at": {"type": "date"},
        }
    },
}


class IndexerService:
    """Elasticsearch 인덱싱 서비스"""

    def __init__(self, es: AsyncElasticsearch):
        self.es = es
        self.index = settings.ES_PRODUCT_INDEX

    async def ensure_index(self) -> None:
        """인덱스 존재 여부 확인 후 생성"""
        exists = await self.es.indices.exists(index=self.index)
        if not exists:
            await self.es.indices.create(
                index=self.index, body=PRODUCT_INDEX_SETTINGS
            )
            logger.info("index_created", index=self.index)

    async def index_product(self, product_id: str, product_data: dict) -> None:
        """상품 색인 추가/업데이트"""
        await self.es.index(
            index=self.index,
            id=product_id,
            document=product_data,
        )
        logger.info("product_indexed", product_id=product_id)

    async def delete_product(self, product_id: str) -> None:
        """상품 색인 삭제"""
        try:
            await self.es.delete(index=self.index, id=product_id)
            logger.info("product_deleted_from_index", product_id=product_id)
        except Exception:
            logger.warning("product_not_found_in_index", product_id=product_id)

    async def reindex_all(self, products: list[dict]) -> int:
        """전체 상품 벌크 리인덱싱"""
        # 기존 인덱스 삭제 후 재생성
        exists = await self.es.indices.exists(index=self.index)
        if exists:
            await self.es.indices.delete(index=self.index)
        await self.es.indices.create(
            index=self.index, body=PRODUCT_INDEX_SETTINGS
        )

        actions = [
            {
                "_index": self.index,
                "_id": product.get("id", product.get("product_id")),
                "_source": product,
            }
            for product in products
        ]

        if not actions:
            return 0

        success, errors = await async_bulk(self.es, actions, raise_on_error=False)
        if errors:
            logger.warning("reindex_errors", error_count=len(errors))

        logger.info("reindex_completed", success_count=success)
        return success

    async def update_product_rating(
        self, product_id: str, rating_avg: float, review_count: int
    ) -> None:
        """상품 평점 정보 업데이트"""
        try:
            await self.es.update(
                index=self.index,
                id=product_id,
                doc={"rating_avg": rating_avg, "review_count": review_count},
            )
            logger.info(
                "product_rating_updated",
                product_id=product_id,
                rating_avg=rating_avg,
            )
        except Exception:
            logger.exception("product_rating_update_failed", product_id=product_id)
