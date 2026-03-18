"""
Search Pydantic 스키마
"""
from pydantic import BaseModel, Field


class SearchQuery(BaseModel):
    """검색 쿼리"""
    q: str = Field("", description="검색어")
    category: str | None = Field(None, description="카테고리 필터")
    brand: str | None = Field(None, description="브랜드 필터")
    price_min: int | None = Field(None, ge=0, description="최소 가격")
    price_max: int | None = Field(None, ge=0, description="최대 가격")
    sort: str = Field("relevance", description="정렬: relevance, price_asc, price_desc, newest, popular")
    page: int = Field(1, ge=1, description="페이지 번호")
    size: int = Field(20, ge=1, le=100, description="페이지 크기")


class SearchResult(BaseModel):
    """개별 검색 결과"""
    id: str
    name: str
    description: str | None = None
    price: int
    sale_price: int | None = None
    brand: str | None = None
    category: str | None = None
    image_url: str | None = None
    rating_avg: float | None = None
    review_count: int = 0
    highlight: dict[str, list[str]] | None = None
    score: float | None = None


class FacetBucket(BaseModel):
    """패싯 항목"""
    key: str
    doc_count: int


class Facets(BaseModel):
    """패싯 (집계) 결과"""
    categories: list[FacetBucket] = []
    brands: list[FacetBucket] = []
    price_ranges: list[FacetBucket] = []


class SearchResponse(BaseModel):
    """검색 응답"""
    query: str
    total: int
    page: int
    size: int
    total_pages: int
    results: list[SearchResult]
    facets: Facets | None = None


class AutocompleteResponse(BaseModel):
    """자동 완성 응답"""
    query: str
    suggestions: list[str]


class PopularSearchResponse(BaseModel):
    """인기 검색어 응답"""
    searches: list[dict]  # [{"keyword": "아이폰", "score": 152.0}, ...]
