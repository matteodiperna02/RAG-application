# Streamlit UI: how the user interface works

This document explains the user interface in [src/rag_application/ui/](../../src/rag_application/ui/): what Streamlit is, how the page is built, how it reaches the backend through Inngest, and how quoted evidence is found and highlighted in the PDF. For the overall design, see [architecture.md](../architecture.md).

---

## 1. What Streamlit is

Streamlit turns a Python script into a web app. You write `st.title(...)`, `st.file_uploader(...)` or `st.chat_input(...)`, and Streamlit renders the widgets in the browser.

| Feature | What it means here |
|---|---|
| **Rerun model** | The whole script runs top to bottom on every interaction (click, upload, message). |
| **Session state** | `st.session_state` keeps values between reruns, per browser tab: chat history, ingested files. |
| **Caching** | `@st.cache_data` stores the result of slow functions, here the PDF evidence rendering. |
| **Dialogs** | `@st.dialog` opens a modal window, used for the source preview. |
| **PDF viewer** | `st.pdf` (from the `streamlit[pdf]` extra) embeds a PDF in the page. |

Run it from the project root:

```bash
uv run streamlit run src/rag_application/ui/app.py
```

Streamlit reads [.streamlit/config.toml](../../.streamlit/config.toml) from the current folder: upload limit 50 MB per file, usage statistics off.

---

## 2. Modules

| File | Responsibility | Streamlit code? |
|---|---|---|
| [app.py](../../src/rag_application/ui/app.py) | Page layout, sidebar, chat, sources, preview dialog | yes |
| [rag_client.py](../../src/rag_application/ui/rag_client.py) | Send Inngest events and wait for run results | no |
| [evidence.py](../../src/rag_application/ui/evidence.py) | Find quotes in a PDF, highlight and render them | no |

Keeping transport and PDF logic out of `app.py` means they can be tested, or reused by another UI, without Streamlit.

---

## 3. `app.py`: the page

### 3.1 Session state

| Key | Content |
|---|---|
| `messages` | Chat history: `{"role", "content", "sources", "num_contexts", "citations", "error"}` |
| `documents` | File name → number of chunks, for files ingested in this session |
| `uploader_key` | Incremented after a successful ingest, to reset the file uploader |

### 3.2 Page structure, in execution order

1. **Backend check:** if `rag_client.is_dev_server_up()` is false, show the error and the start commands, then `st.stop()`.
2. **Sidebar → Documents:** file uploader (PDF only, multiple files) and **Ingest** button. `ingest(files)` saves each file to `UPLOADS_DIR / <name>`, calls `rag_client.ingest_pdf(path, source_id=<name>)` inside an `st.status` box, then shows a toast and resets the uploader.
3. **Sidebar → Settings:** **Passages to retrieve** slider (1–20, default `DEFAULT_TOP_K`) and **Clear chat**.
4. **Main area:** title, hint when the chat is empty, the history, and `st.chat_input`. A new question calls `rag_client.ask(question, top_k)` under a spinner, and the reply (or the error) is appended to `messages`.

### 3.3 Sources and preview

`render_sources` groups the citations by file. Files the model quoted come first and show the quoted pages; files that were only retrieved are marked *"retrieved, not quoted"*. `find_source_file` maps the stored `source` to a file: an absolute path if it exists, otherwise `UPLOADS_DIR / <name>`.

Clicking a source opens `open_preview`, a large dialog with:

- one tab per page holding evidence: a zoomed, highlighted crop for each snippet (with the quote as a caption) and **Show the full page**;
- a **Whole document** tab with `st.pdf`;
- a warning listing snippets that couldn't be located;
- **Download PDF**.

What gets highlighted (`evidence_snippets`): the model's quotes from that file, or, if it quoted nothing from it, the full retrieved passages.

The dialog is built only on click, so PDFs aren't rendered for every message on every rerun. `locate_evidence` is cached on the path, the file's modification time and the snippets, so re-uploading a file with the same name renders it again.

---

## 4. `rag_client.py`: talking to the backend

```
ingest_pdf(path, source_id) ── send "rag/ingest_pdf" ──┐
ask(question, top_k) ───────── send "rag/query_pdf_ai" ┤──▶ event_id ──▶ poll GET /v1/events/{id}/runs (every 0.5 s)
                                                       │                    ├─ Completed → return output
                                                       │                    ├─ Failed / Cancelled → RunFailed
                                                       │                    └─ deadline → TimeoutError
```

| Function | Timeout | Returns |
|---|---|---|
| `is_dev_server_up()` | 2 s | `True` if `INNGEST_DEV_URL` answers |
| `ingest_pdf(path, source_id)` | 300 s | `output["ingested"]` |
| `ask(question, top_k)` | 120 s | the whole run output (`answer`, `sources`, `num_contexts`, `citations`) |

Events go through the Inngest SDK client (`app_id` from `config.py`, dev mode). Why the UI doesn't call the backend directly: [ADR-0006](../adr/0006-ui-talks-to-backend-through-inngest.md).

---

## 5. `evidence.py`: finding quotes in the PDF

The quote the model returns comes from text extracted by `pypdf` at ingest time. The page rendered on screen is read by PyMuPDF, which may space, hyphenate or ligature words differently. Exact string search would often fail, so matching is done word by word.

### 5.1 Algorithm

1. **Words of the page:** `page.get_text("words")` gives each word with its bounding box. Words hyphenated at a line break (`man-` + `ageable`) are joined into one word with two boxes.
2. **Normalization:** NFKC (turns ligatures like `ﬁ` into `fi`), lowercase, keep only letters and digits.
3. **Alignment:** `difflib.SequenceMatcher` aligns the page's words with the quote's words. Only runs of at least `MIN_RUN = 4` consecutive matching words count, which filters out common words matched by chance.
4. **Coverage:** the share of the quote's words matched. A page is accepted at `MIN_COVERAGE = 0.3` or more.
5. **Page choice:** the stored page is tried first; if it's missing or coverage is too low, every page is tried and the best one wins.
6. **Rendering:** highlight annotations are added to the matched boxes; each snippet's area plus a `MARGIN` of 30 points is rendered at 2.5× as a crop, and the full page at 1.5×.

### 5.2 Output

```python
Evidence(
    pages=[EvidencePage(page_number=12, snippets=[...], zoom_pngs=[...], page_png=b"...", coverage=0.94)],
    not_found=["quote that couldn't be located"],
)
```

Why it's done in the UI and not at ingest: [ADR-0008](../adr/0008-evidence-highlighting-in-the-ui.md).

---

## 6. Troubleshooting

See [troubleshooting.md § 1](../troubleshooting.md#1-streamlit-ui).

---

## 7. References

- Streamlit API: https://docs.streamlit.io/develop/api-reference
- Chat elements: https://docs.streamlit.io/develop/api-reference/chat
- `st.dialog`: https://docs.streamlit.io/develop/api-reference/execution-flow/st.dialog
- PyMuPDF text extraction: https://pymupdf.readthedocs.io/en/latest/recipes-text.html
- Python `difflib`: https://docs.python.org/3/library/difflib.html
