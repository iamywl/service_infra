"""
Elasticsearch 기반 검색 비즈니스 로직
"""
import math

import redis.asyncio as redis
import structlog
from elasticsearch import AsyncElasticsearch

from src.config import get_settings
from src.schemas.search import (
    AutocompleteResponse,
    Facets,
    FacetBucket,
    PopularSearchResponse,
    SearchQuery,
    SearchResponse,
    SearchResult,
)

logger = structlog.get_logger()
settings = get_settings()

POPULAR_SEARCH_KEY = "search:popular"


class SearchService:
    """검색 서비스"""

    def __init__(self, es: AsyncElasticsearch, redis_client: redis.Redis):
        self.es = es
        self.redis = redis_client
        self.index = settings.ES_PRODUCT_INDEX

    async def search(self, query: SearchQuery) -> SearchResponse:
        """전문 검색 (nori 형태소 분석, 패싯, 하이라이트)"""
        body: dict = {"bool": {"must": [], "filter": []}}

        # 검색어가 있으면 multi_match (이름 가중치 > 설명)
        if query.q:
            body["bool"]["must"].append(
                {
                    "multi_match": {
                        "query": query.q,
                        "fields": ["name^3", "name.nori^2", "description", "brand^2"],
                        "type": "best_fields",
                        "fuzziness": "AUTO",
                    }
                }
            )
            # 인기 검색어 기록
            await self.record_search(query.q)
        else:
            body["bool"]["must"].append({"match_all": {}})

        # 필터
        if query.category:
            body["bool"]["filter"].append({"term": {"category.keyword": query.category}})
        if query.brand:
            body["bool"]["filter"].append({"term": {"brand.keyword": query.brand}})
        if query.price_min is not None or query.price_max is not None:
            price_range: dict = {}
            if query.price_min is not None:
                price_range["gte"] = query.price_min
            if query.price_max is not None:
                price_range["lte"] = query.price_max
            body["bool"]["filter"].append({"range": {"price": price_range}})

        # 정렬
        sort_map = {
            "relevance": [{"_score": "desc"}],
            "price_asc": [{"price": "asc"}],
            "price_desc": [{"price": "desc"}],
            "newest": [{"created_at": "desc"}],
            "popular": [{"review_count": "desc"}, {"rating_avg": "desc"}],
        }
        sort = sort_map.get(query.sort, sort_map["relevance"])

        # 페이지네이션
        from_offset = (query.page - 1) * query.size

        # 패싯 집계
        aggs = {
            "categories": {"terms": {"field": "category.keyword", "size": 20}},
            "brands": {"terms": {"field": "brand.keyword", "size": 20}},
            "price_ranges": {
                "range": {
                    "field": "price",
                    "ranges": [
                        {"key": "~1만원", "to": 10000},
                        {"key": "1~3만원", "from": 10000, "to": 30000},
                        {"key": "3~5만원", "from": 30000, "to": 50000},
                        {"key": "5~10만원", "from": 50000, "to": 100000},
                        {"key": "10만원~", "from": 100000},
                    ],
                }
            },
        }

        # 하이라이트
        highlight = {
            "fields": {
                "name": {"number_of_fragments": 1},
                "description": {"number_of_fragments": 2, "fragment_size": 150},
            },
            "pre_tags": ["<em>"],
            "post_tags": ["</em>"],
        }

        try:
            response = await self.es.search(
                index=self.index,
                query=body,
                sort=sort,
                from_=from_offset,
                size=query.size,
                aggregations=aggs,
                highlight=highlight,
            )
        except Exception:
            logger.exception("elasticsearch_search_failed", query=query.q)
            return SearchResponse(
                query=query.q,
                total=0,
                page=query.page,
                size=query.size,
                total_pages=0,
                results=[],
            )

        total = response["hits"]["total"]["value"]
        results = []
        for hit in response["hits"]["hits"]:
            source = hit["_source"]
            results.append(
                SearchResult(
                    id=hit["_id"],
                    name=source.get("name", ""),
                    description=source.get("description"),
                    price=source.get("price", 0),
                    sale_price=source.get("sale_price"),
                    brand=source.get("brand"),
                    category=source.get("category"),
                    image_url=source.get("image_url"),
                    rating_avg=source.get("rating_avg"),
                    review_count=source.get("review_count", 0),
                    highlight=hit.get("highlight"),
                    score=hit.get("_score"),
                )
            )

        # 패싯 파싱
        agg_data = response.get("aggregations", {})
        facets = Facets(
            categories=[
                FacetBucket(key=b["key"], doc_count=b["doc_count"])
                for b in agg_data.get("categories", {}).get("buckets", [])
            ],
            brands=[
                FacetBucket(key=b["key"], doc_count=b["doc_count"])
                for b in agg_data.get("brands", {}).get("buckets", [])
            ],
            price_ranges=[
                FacetBucket(key=b["key"], doc_count=b["doc_count"])
                for b in agg_data.get("price_ranges", {}).get("buckets", [])
            ],
        )

        return SearchResponse(
            query=query.q,
            total=total,
            page=query.page,
            size=query.size,
            total_pages=math.ceil(total / query.size) if total > 0 else 0,
            results=results,
            facets=facets,
        )

    async def autocomplete(self, q: str, limit: int = 10) -> AutocompleteResponse:
        """자동 완성 (prefix + edge_ngram)"""
        try:
            response = await self.es.search(
                index=self.index,
                query={
                    "bool": {
                        "should": [
                            {
                                "match_phrase_prefix": {
                                    "name.autocomplete": {
                                        "query": q,
                                        "max_expansions": 20,
                                    }
                                }
                            },
                            {
                                "match": {
                                    "name.nori": {
                                        "query": q,
                                        "boost": 0.5,
                                    }
                                }
                            },
                        ]
                    }
                },
                size=limit,
                _source=["name"],
            )
            suggestions = list(
                dict.fromkeys(
                    hit["_source"]["name"] for hit in response["hits"]["hits"]
                )
            )
        except Exception:
            logger.exception("autocomplete_failed", query=q)
            suggestions = []

        return AutocompleteResponse(query=q, suggestions=suggestions)

    async def record_search(self, keyword: str) -> None:
        """인기 검색어 기록 (Redis Sorted Set)"""
        try:
            normalized = keyword.strip().lower()
            if normalized:
                await self.redis.zincrby(POPULAR_SEARCH_KEY, 1, normalized)
        except Exception:
            logger.exception("record_search_failed", keyword=keyword)

    async def get_popular_searches(
        self, limit: int | None = None
    ) -> PopularSearchResponse:
        """인기 검색어 조회 (Redis ZREVRANGE)"""
        if limit is None:
            limit = settings.POPULAR_SEARCH_LIMIT
        try:
            results = await self.redis.zrevrange(
                POPULAR_SEARCH_KEY, 0, limit - 1, withscores=True
            )
            searches = [
                {"keyword": keyword.decode() if isinstance(keyword, bytes) else keyword, "score": score}
                for keyword, score in results
            ]
        except Exception:
            logger.exception("get_popular_searches_failed")
            searches = []

        return PopularSearchResponse(searches=searches)
