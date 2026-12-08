import pydantic

class RAGChunkAndSrc(pydantic.BaseModel):
    chunks: list[str]
    pages: list[int] = []  # 1-based page number of each chunk
    source_id: str | None = None

class RAGUpsertResult(pydantic.BaseModel):
    ingested: int

class RAGCitation(pydantic.BaseModel):
    """One retrieved passage: where it comes from and its text."""
    source: str
    page: int | None = None  # None for chunks ingested before page numbers were stored
    text: str
    quotes: list[str] = []  # sentences of this passage the model quoted as evidence

class RAGSearchResult(pydantic.BaseModel):
    contexts: list[str]
    sources: list[str]
    citations: list[RAGCitation] = []

class RAGQueryResult(pydantic.BaseModel):
    answer: str
    sources: list[str]
    num_contexts: int
    citations: list[RAGCitation] = []
