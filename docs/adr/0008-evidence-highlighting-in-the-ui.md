# 0008. Locate and highlight evidence in the UI with PyMuPDF

- **Status:** Accepted
- **Date:** 2026-12-08

## Context
Quotes must be shown where they appear in the PDF. The text extracted at ingest (`pypdf`) and the text of the rendered page differ in spacing, hyphenation and ligatures, so exact string search fails.

## Decision
In `ui/evidence.py`, extract words and boxes with PyMuPDF, normalize them (NFKC, lowercase, alphanumerics only, rejoin words hyphenated across lines), and align the quote's words with `difflib.SequenceMatcher`. Accept runs of at least 4 consecutive words, and a page when at least 30 % of the quote's words match there. Try the stored page first, then every page. Add highlight annotations and render zoomed crops and the full page as PNG. Run it only when the user opens a source, and cache the result per file, modification time and set of quotes.

## Consequences
- Evidence is located despite extraction differences, with no extra backend call or stored coordinates.
- The UI must have the PDF locally (`uploads/`).
- Scanned pages or heavily paraphrased quotes can't be located; they are listed as "not located".
- Adds the `pymupdf` dependency (AGPL license: relevant if the app is ever distributed).

## Alternatives considered
- Storing character offsets or bounding boxes at ingest: precise, but couples ingest to rendering and needs a migration of existing points.
- Using the browser PDF viewer's text search: no control over matching and no zoomed crops.
