import pydantic

class RAGIngestPlan(pydantic.BaseModel):
    """What `load-and-chunk` found: enough to plan the batches, without the chunk texts."""
    source_id: str
    file_hash: str  # sha256 of the PDF; each batch checks the file hasn't changed since
    num_chunks: int
    num_pages: int  # pages with extractable text
    batch_size: int  # chunks per `embed-and-upsert-N` step, fixed for the whole run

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
