"""RAG store and document models."""

import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field, model_validator


# Of a chunk, for a model that reads it: all of one of the default size, and not everything when a store has larger ones.
MAX_CHUNK_CHARS = 2_000


class ChunkingConfig(BaseModel):
    strategy: str = "fixed"
    chunk_size: int = Field(default=1000, ge=1)
    chunk_overlap: int = Field(default=100, ge=0)
    semantic_threshold: float = 0.85


class OntologyConfig(BaseModel):
    entity_types: list[str] = Field(default_factory=lambda: ["Person", "Organization", "Location"])
    relationship_types: list[str] = Field(default_factory=lambda: ["WORKS_AT", "LOCATED_IN", "RELATED_TO"])
    custom_schema: dict[str, Any] = Field(default_factory=dict)


class PreprocessingConfig(BaseModel):
    clean_whitespace: bool = True
    remove_stop_words: bool = False
    ocr_images: bool = False


class RetrievalConfig(BaseModel):
    use_multi_query: bool = False
    multi_query_count: int = 3
    multi_query_llm_model: Optional[str] = None
    use_keyword_search: bool = True
    use_reranking: bool = False
    rerank_model: Optional[str] = None
    rerank_llm_model: Optional[str] = None
    rrf_constant: int = 60

    @model_validator(mode="before")
    @classmethod
    def _migrate_rerank_model(cls, data: Any) -> Any:
        """Migrate legacy ``rerank_model`` -> ``rerank_llm_model``."""
        if isinstance(data, dict):
            if data.get("rerank_model") and not data.get("rerank_llm_model"):
                data["rerank_llm_model"] = data["rerank_model"]
        return data


class RAGStoreConfig(BaseModel):
    chunking: ChunkingConfig = Field(default_factory=ChunkingConfig)
    ontology: OntologyConfig = Field(default_factory=OntologyConfig)
    preprocessing: PreprocessingConfig = Field(default_factory=PreprocessingConfig)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)
    extraction_llm_model: Optional[str] = None
    embedding_model: Optional[str] = None
    evaluator_llm_model: Optional[str] = None
    synthetic_llm_model: Optional[str] = None

    # Legacy fields kept for backward-compat deserialization
    llm_model: Optional[str] = Field(default=None, exclude=True)
    evaluator_model: Optional[str] = Field(default=None, exclude=True)

    @model_validator(mode="before")
    @classmethod
    def _migrate_legacy_fields(cls, data: Any) -> Any:
        """Auto-migrate old field names from existing DB rows."""
        if isinstance(data, dict):
            if data.get("llm_model") and not data.get("extraction_llm_model"):
                data["extraction_llm_model"] = data["llm_model"]
            if data.get("evaluator_model") and not data.get("evaluator_llm_model"):
                data["evaluator_llm_model"] = data["evaluator_model"]
        return data


class RAGStore(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: str
    description: str = ""
    mode: str = "graph"
    status: str = "draft"
    config: RAGStoreConfig = Field(default_factory=RAGStoreConfig)
    neo4j_database: Optional[str] = None
    document_count: int = 0
    triple_count: int = 0
    error_message: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class RAGDocument(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    rag_store_id: uuid.UUID
    filename: str
    file_type: Optional[str] = None
    file_size: Optional[int] = None
    storage_path: Optional[str] = None
    status: str = "uploaded"
    chunk_count: int = 0
    created_at: Optional[datetime] = None
