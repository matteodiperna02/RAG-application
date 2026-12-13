import pydantic

class RAGIngestPlan(pydantic.BaseModel):
    """What `load-and-chunk` found: enough to plan the batches, without the chunk texts."""
    doc_id: str  # sha256 of the PDF: the document's identity (ADR-0012); each batch checks the file still matches
    source_name: str  # display name, stored as `source` in the payload
    replace: bool  # also remove other documents with the same name
    num_chunks: int
    num_pages: int  # pages with extractable text
    batch_size: int  # chunks per `embed-and-upsert-N` step, fixed for the whole run

class RAGDeleteResult(pydantic.BaseModel):
    """Output of `delete-old`: points removed before the new ones are stored."""
    deleted: int

class RAGUpsertResult(pydantic.BaseModel):
    ingested: int

class RAGIngestResult(pydantic.BaseModel):
    """Output of the ingest run."""
    doc_id: str
    source_name: str
    ingested: int  # chunks stored
    deleted: int  # points removed: an earlier copy of this document, and same-name documents with replace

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

class RAGSearchResult(pydantic.BaseModel):
    contexts: list[str]
    sources: list[str]
    citations: list[RAGCitation] = []

class RAGQueryResult(pydantic.BaseModel):
    answer: str
    sources: list[str]
    num_contexts: int
    citations: list[RAGCitation] = []
