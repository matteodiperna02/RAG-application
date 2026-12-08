# 0007. Structured JSON answer with verbatim evidence

- **Status:** Accepted
- **Date:** 2026-12-08

## Context
Listing source files isn't enough to trust an answer: the user needs to see which sentences support it. Free-text answers with inline citations are hard to parse reliably.

## Decision
Number the passages in the prompt (`[1] (source, page N)`) and require a strict JSON schema response (`ANSWER_FORMAT`): `answer` plus `evidence[]` of `{passage, quote}`, where `quote` is copied verbatim. The backend attaches each valid quote to its passage's `RAGCitation.quotes`. If the JSON can't be parsed, the raw text becomes the answer with no evidence.

## Consequences
- Each answer comes with checkable quotes, tied to a source and page.
- The UI can tell sources that were quoted from those only retrieved.
- Needs a model that supports structured outputs.
- The model may still paraphrase a quote; the UI reports quotes it can't locate ([ADR-0008](0008-evidence-highlighting-in-the-ui.md)).

## Alternatives considered
- Inline markers like `[1]` in free text: fragile parsing, no sentence-level evidence.
- Re-ranking or sentence-level retrieval to find support after the fact: more calls and more complexity.
