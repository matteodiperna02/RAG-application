# 0005. Chunk page by page and store the page number

- **Status:** Accepted
- **Date:** 2026-12-08

## Context
Citations are more useful with a page number, and the evidence viewer needs to know where to look in the PDF. `PDFReader` returns one document per page.

## Decision
Split each page separately with `SentenceSplitter(chunk_size=1000, chunk_overlap=200)` (tokens) and store `page` (1-based) in each point's payload. Pages without text are skipped.

## Consequences
- Every citation carries its page; the evidence search starts from that page.
- A chunk never spans two pages, so a passage cut by a page break is split into two chunks.
- Points ingested before this change have no `page`; readers treat it as `None` and the UI searches the whole PDF.

## Alternatives considered
- Chunking the whole document and mapping character offsets back to pages: chunks cross pages, at the cost of more complex bookkeeping.
