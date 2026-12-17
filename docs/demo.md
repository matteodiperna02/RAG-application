# Demo walkthrough

A guided tour of the application (version 0.3.0, light theme), from an empty session to a verified answer and a question scoped to one document, followed by the same workflows seen from the Inngest dashboard. The documents used are `GraphTheory.pdf`, a short paper on graph theory and its applications (5 chunks), and `Vector-Databases-Primer.pdf`, a three-page note on vector search (3 chunks).

To reproduce it, start the application as described in the [README § 7](../README.md#7-running-the-application).

---

## Part 1: the user interface

### 1.1 Start page

The sidebar has three sections, each of which can be collapsed: **Add documents** (uploader and ingest), **Library** (the stored documents) and **Retrieval** (how many passages to retrieve). The sidebar has a fixed width; it can only be collapsed with the « button. The main area is the chat. The library is empty, so the hint explains where to start.

![Start page of the Streamlit UI, empty library](images/demo/01-ui-home.png)

The theme follows the system setting; it can be switched between Light and Dark from the ⋮ menu → **Settings**.

### 1.2 Ingest PDFs

Several PDFs can be uploaded at once. **Ingest** sends one Inngest run per file and shows the progress. The toggle **Replace documents with the same name** (on by default) removes an earlier version of a file with the same name, so editing a PDF and uploading it again does not leave old passages behind.

![Two PDFs being ingested](images/demo/02a-ui-ingesting.png)

When ingestion ends, the files appear in the **Library**, each with the number of chunks stored in Qdrant. Every document is selected, so questions search all of them.

![The library with the two ingested documents](images/demo/02-ui-ingested-pdf.png)

### 1.3 Ask a question

Question: *"What is a weighted graph, and what are its primary applications?"*. The answer is built only from the retrieved passages. Under it, the sources list shows **only the documents the model quoted**, with the quoted pages: 5 passages were retrieved, but only `GraphTheory.pdf` is evidence, so the primer is not listed.

![Answer with its source](images/demo/03-ui-answer.png)

### 1.4 Check the evidence

Clicking a source opens the PDF preview in a panel on the right. The **Evidence** view shows one quoted sentence at a time, highlighted, with the quote as a caption underneath; the ‹ › buttons and the list move between them. The toolbar also has the zoom (100–275 %) and the download icon.

The definition, on page 1:

![Quoted definition highlighted on page 1](images/demo/04-ui-evidence-page-1.png)

The application to operations research, on page 4. The words are matched even though the PDF hyphenates them across lines ("manage-ment", "algo-rithms"):

![Quoted application highlighted on page 4](images/demo/05-ui-evidence-page-4.png)

The **Whole document** view shows one page at a time and starts on the first page with evidence; the list marks the pages that contain highlights.

![Whole-document view, page 1 with evidence](images/demo/06-ui-whole-document.png)

How the highlighting works: [technologies/streamlit.md § 5](technologies/streamlit.md#5-evidencepy-finding-quotes-in-the-pdf).

### 1.5 Ask about selected documents only

Unchecking a document in the library leaves it out of the next questions; **All** and **None** change the whole selection at once. Here `GraphTheory.pdf` is unchecked and the question is about vector search. The question shows the scope (*Asked about 1 of 2 documents*), and retrieval is limited to the selected document, so all 3 passages come from the primer ([ADR-0013](adr/0013-document-library-and-scoped-questions.md)).

![A question scoped to one of the two documents](images/demo/13-ui-scoped-question.png)

### 1.6 Open a document from the library

Clicking a document name in the library opens it in the same preview panel, without asking a question first: the whole document, page by page, with zoom and download.

![Vector-Databases-Primer.pdf opened from the library](images/demo/14-ui-library-preview.png)

---

## Part 2: behind the scenes, in the Inngest dashboard

Every action in the UI is an Inngest run. The same functions can be invoked by hand from the dashboard at http://localhost:8288.

### 2.1 Registered functions

The app `rag_app` exposes three functions (the screenshots show the first two; `RAG: List documents` was added later) at `http://localhost:8010/api/inngest`, each triggered by its own event.

![Functions list: RAG: Ingest PDF and RAG: Query PDF](images/demo/07-inngest-functions.png)

### 2.2 Ingest function

Function details: app, trigger `rag/ingest_pdf`, default retries (4) and concurrency.

![RAG: Ingest PDF details](images/demo/08-inngest-ingest-function.png)

**Invoke** with the PDF path as event data (`source_name` is optional and defaults to the file name; `replace` defaults to `true`). The screenshot was taken with 0.1.0, which named the field `source_id`; that name is still accepted:

![Invoking RAG: Ingest PDF with pdf_path](images/demo/09-inngest-invoke-ingest.png)

### 2.3 Query function

Function details: trigger `rag/query_pdf_ai`.

![RAG: Query PDF details](images/demo/10-inngest-query-function.png)

**Invoke** with a question (`top_k` is optional, default 5):

![Invoking RAG: Query PDF with a question](images/demo/11-inngest-invoke-query.png)

### 2.4 Run trace

The completed query run, 2.7 s end to end. The trace shows the `embed-and-search` step (1.6 s), then the `llm-answer` AI step (`step.ai`, about 0.9 s), whose output is the raw chat completion from `gpt-4o-mini`. **Rerun from step** repeats a single step without running the earlier ones again.

![Trace of a RAG: Query PDF run](images/demo/12-inngest-run-trace.png)

> This trace was recorded before answers became structured JSON. Today the `content` field holds `{"answer": ..., "evidence": [...]}` ([ADR-0007](adr/0007-structured-answer-with-evidence.md)).