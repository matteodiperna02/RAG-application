from pathlib import Path
from openai import OpenAI 
from llama_index.readers.file import PDFReader 
from llama_index.core.node_parser import SentenceSplitter
from rag_application.config import CHUNK_OVERLAP, CHUNK_SIZE, EMBED_MODEL

client = OpenAI()

# split entire pdf in chunks (sizes are in tokens)
splitter = SentenceSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)

def load_and_chunk_pdf(path: str) -> tuple[list[str], list[int]]:
    """Split a PDF into chunks. Returns the chunks and the 1-based page number of each one."""
    docs = PDFReader().load_data(file=Path(path))  # one Document per page
    chunks, pages = [], []
    for page_number, d in enumerate(docs, start=1):
        if not getattr(d, "text", None):
            continue
        for chunk in splitter.split_text(d.text):
            chunks.append(chunk)
            pages.append(page_number)
    return chunks, pages

def embed_texts(texts: list[str]): 
    response = client.embeddings.create(
        model=EMBED_MODEL,
        input=texts
    )
    return [item.embedding for item in response.data]