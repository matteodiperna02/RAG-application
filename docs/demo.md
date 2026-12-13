# Demo walkthrough

A guided tour of the application, from an empty session to a verified answer, followed by the same workflows seen from the Inngest dashboard. The document used is `GraphTheory.pdf`, a short paper on graph theory and its applications (5 chunks).

To reproduce it, start the application as described in the [README § 7](../README.md#7-running-the-application).

---

## Part 1: the user interface

### 1.1 Start page

The sidebar holds the document uploader and the retrieval settings; the main area is the chat. The hint reminds the user that documents ingested earlier are already searchable.

![Start page of the Streamlit UI](images/demo/01-ui-home.png)

### 1.2 Ingest a PDF

After **Upload** → **Ingest**, the file is indexed and listed under *Ingested this session* with the number of chunks stored in Qdrant.

![GraphTheory.pdf ingested, 5 chunks](images/demo/02-ui-ingested-pdf.png)

### 1.3 Ask a question

Question: *"What is a weighted graph, and what are its primary applications?"*, with 3 passages retrieved. The answer is built only from the retrieved passages, and the sources are listed under it.

![Answer with its sources](images/demo/03-ui-answer.png)

> This screenshot was taken with an earlier version of the sources list. In the current version each source is a button showing the file name and the quoted pages.

### 1.4 Check the evidence

Clicking a source opens the PDF preview in a panel on the right. The **Evidence** view shows one quoted sentence at a time, highlighted, with the quote as a caption underneath; the ‹ › buttons and the list move between them. The **Whole document** view shows one page at a time. The toolbar also has the zoom (100–275 %) and the download icon.

The definition, on page 1:

![Quoted definition highlighted on page 1](images/demo/04-ui-evidence-page-1.png)

The application to operations research, on page 4. The words are matched even though the PDF hyphenates them across lines ("manage-ment", "algo-rithms"):

![Quoted application highlighted on page 4](images/demo/05-ui-evidence-page-4.png)

Another quoted passage, from the *Applications* section:

![Quoted passage on computer science](images/demo/06-ui-evidence-zoom.png)

How the highlighting works: [technologies/streamlit.md § 5](technologies/streamlit.md#5-evidencepy-finding-quotes-in-the-pdf).

---

## Part 2: behind the scenes, in the Inngest dashboard

Every action in the UI is an Inngest run. The same functions can be invoked by hand from the dashboard at http://localhost:8288.

### 2.1 Registered functions

The app `rag_app` exposes two functions at `http://localhost:8000/api/inngest`, each triggered by its own event.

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