import pydantic

class RAGIngestPlan(pydantic.BaseModel):
    """What `load-and-chunk` found: enough to plan the batches, without the chunk texts."""
    doc_id: str  # sha256 of the PDF: the document's identity (ADR-0012); each batch checks the file still matches
    source_name: str  # display name, stored as `source` in the payload
    replace: bool  # also remove other documents with the same name
    num_chunks: int
    num_pages: int  # pages with extractable text
    batch_size: int  # chunks per `embed-and-upsert-N` step, fixed for the whole run
    ingest_id: str = ""  # the run ID: tags the points of this ingestion until `activate` (ADR-0017)
    ingested_at: float = 0.0  # when `load-and-chunk` ran, in seconds since the epoch: the newest ingestion wins

class RAGActivateResult(pydantic.BaseModel):
    """Output of `activate`: the new points are searchable, the ones they replace removed (ADR-0017)."""
    deleted: int  # points of the replaced versions
    superseded: bool = False  # a newer ingestion of the same document or name was active: this one was dropped

class RAGCleanupResult(pydantic.BaseModel):
    """Output of the daily clean-up: points of ingestions never activated, removed."""
    discarded: int

class RAGUpsertResult(pydantic.BaseModel):
    ingested: int

class RAGIngestResult(pydantic.BaseModel):
    """Output of the ingest run."""
    doc_id: str
    source_name: str
    ingested: int  # chunks stored (0 when superseded)
    deleted: int  # points removed: an earlier copy of this document, and same-name documents with replace
    superseded: bool = False  # a newer ingestion of the same document or name won: nothing of this one was kept

class RAGDocument(pydantic.BaseModel):
    """One stored document, as listed in the library."""
    doc_id: str | None  # None for documents ingested by 0.1.0
    source: str
    chunks: int

class RAGDocumentList(pydantic.BaseModel):
    documents: list[RAGDocument]

class RAGCitation(pydantic.BaseModel):
    """One retrieved passage: where it comes from and its text."""
    doc_id: str | None = None  # None for chunks ingested by 0.1.0
    source: str
    page: int | None = None  # None for chunks ingested before page numbers were stored
    text: str
    quotes: list[str] = []  # sentences of this passage the model quoted as evidence
    rerank_score: float | None = None  # relevance from the reranker, 0-1 (ADR-0020); None without reranking

class RAGSearchResult(pydantic.BaseModel):
    contexts: list[str]
    sources: list[str]
    citations: list[RAGCitation] = []

class RAGQueryResult(pydantic.BaseModel):
    answer: str
    sources: list[str]
    num_contexts: int
    citations: list[RAGCitation] = []
