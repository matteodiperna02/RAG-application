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
| **Dialogs** | `@st.dialog` opens a modal window; with `position="right"` it's a resizable side drawer, used for the source preview. |

Run it from the project root:

```bash
uv run streamlit run src/rag_application/ui/app.py
```

Streamlit reads [.streamlit/config.toml](../../.streamlit/config.toml) from the current folder: upload limit 50 MB per file, a light and a dark theme with an indigo accent (`[theme.light]`, `[theme.dark]`; the user chooses in the ⋮ menu), usage statistics off.

---

## 2. Modules

| File | Responsibility | Streamlit code? |
|---|---|---|
| [app.py](../../src/rag_application/ui/app.py) | Page layout, sidebar, chat, sources, preview drawer | yes |
| [rag_client.py](../../src/rag_application/ui/rag_client.py) | Send Inngest events and wait for run results | no |
| [evidence.py](../../src/rag_application/ui/evidence.py) | Find quotes in a PDF, highlight and render them | no |

Keeping transport and PDF logic out of `app.py` means they can be tested, or reused by another UI, without Streamlit.

---

## 3. `app.py`: the page

### 3.1 Session state

| Key | Content |
|---|---|
| `messages` | Chat history: `{"role", "content", "sources", "num_contexts", "citations", "error", "scope_note"}` |
| `library` | Every stored document `[{"doc_id", "source", "chunks"}]`, from `rag_client.list_documents()`; loaded on the first run, after each ingestion and on **↻** |
| `library_error` | Why the library couldn't be loaded, or `None` |
| `lib_sel_<key>` | Checkbox of each library document (`<key>` = `doc_id`, or `name:<source>` for 0.1.0 documents); new keys start checked |
| `preview_path` | Set by a click on a library name; the main area pops it and opens the preview drawer |
| `uploader_key` | Incremented after a successful ingest, to reset the file uploader |
| `starter` | The starter-question pills on an empty chat; cleared by their callback |
| `pending_question` | A clicked starter question, asked on the next run as if typed in the chat box |

### 3.2 Page structure, in execution order

1. **Styles and backend check:** `PREVIEW_CSS` is injected first. If `rag_client.is_dev_server_up()` is false, show the header (chip *Backend offline*), the error, the start commands and a **Try again** button (its click reruns the check), then `st.stop()`.
2. **Sidebar.** A fixed-width column (`SIDEBAR_WIDTH`, 340 px) that can be collapsed with Streamlit's own button but not resized: `SIDEBAR_CSS` hides the drag handle (`stSidebarResizeHandle` and the wrapper that catches the drag) and pins the width while the sidebar is open. A small brand header, then three **collapsible sections** (`st.expander` with a `key`, so each keeps its open/closed state across reruns), then a footer with the backend status and **Clear chat** (shown once there are messages; a popover asks to confirm, since the conversation can't be restored). Colours, radii and borders come from `[theme]` and `[theme.sidebar]` in `.streamlit/config.toml`; the section cards, library rows and footer are styled by `SIDEBAR_CSS`, which targets Streamlit's `data-testid`s and the `st-key-…` classes of keyed containers (check them after a Streamlit upgrade).
3. **Sidebar → Add documents** (open by default): file uploader (PDF only, multiple files), the toggle **Replace documents with the same name** (default on) and the **Ingest** button. `ingest(files, replace)`:
   - with *Replace* on, refuses an upload holding two different files with the same name (`uploads.same_name_conflicts`), since the last one would remove the others;
   - saves each file to `UPLOADS_DIR / <doc_id> / <name>` (`uploads.save_upload`; `doc_id` is the SHA-256 of the bytes, the same value the backend computes) and calls `rag_client.ingest_pdf(path, source_name=<name>, replace=replace)` inside an `st.status` box;
   - with *Replace* on, deletes the other PDFs with that name from `uploads/` (`uploads.remove_other_versions`) and says when a previous version was replaced. A PDF without text is reported as a warning ("no text found"), and also says if it removed the previous version;
   - reloads the library, then shows a toast and resets the uploader.
4. **Sidebar → Library** (open by default): a toolbar with "N of M selected", **All** / **None** and a **↻** button (`load_library`); a search box when there are more than `LIBRARY_SEARCH_FROM` (5) documents; one row per document: a checkbox (whether questions search it), the name as a tertiary button (truncated with an ellipsis when long) that opens the document in the drawer (**Whole document** view, `open_preview(path, [])`; disabled when the PDF isn't in `uploads/`), and the chunk count as a badge. The checkboxes use `persist_state="session"`, so a document hidden by the search keeps its selection. Labels come from `library.doc_label`: a short `doc_id` when names clash, *0.1.0* for old documents. More than `LIBRARY_ROWS` (7) rows scroll inside a `LIBRARY_HEIGHT` (320 px) container. The preview is opened from the main area (`preview_path`), not from inside the sidebar.
5. **Sidebar → Retrieval** (closed by default): **Passages to retrieve** slider (1–20, default `DEFAULT_TOP_K`).
6. **Main area:** `header()`: title, subtitle and a **scope chip** saying what the next question searches (*Searching all N documents*, *Searching K of N documents*, or, in amber, *No documents yet* / *No document selected*). Then the drawer if a library document was clicked; on an empty chat, an empty state (three numbered steps: how to start without documents, how to ask and check sources with documents) and, when there are documents, `STARTER_QUESTIONS` as `st.pills` (a click stores `pending_question`, asked as if typed); the history; and `st.chat_input`. A new question calls `rag_client.ask(question, top_k, **library.scope(library, selected))` under a spinner: no scope fields when every document is checked, otherwise `doc_ids` / `legacy_sources`, and the question gets the caption "Asked about N of M documents". With nothing checked, `st.chat_input` is disabled with a hint. The reply (or the error) is appended to `messages`.

### 3.3 Sources and preview

`render_sources` shows one outlined **chip** per document (a tertiary button with a PDF icon, in a wrapping horizontal container keyed `src_list_<message>`). It groups the citations by **document** with `group_citations` (in `ui/sources.py`): by `doc_id`, or by name for points stored by 0.1.0. Two documents with the same name are two lines, labelled `report.pdf · 3f2a9c`. Only the documents the model quoted are listed (`quoted_groups`), with their quoted pages; the caption counts the passages retrieved, and reads "No source quoted" when there's none ([ADR-0013](../adr/0013-document-library-and-scoped-questions.md)). `find_source_file(source, doc_id)` maps a group to its file: `UPLOADS_DIR / <doc_id> / <name>` when there's a `doc_id` (that exact version or nothing), otherwise an absolute path if it exists, then `UPLOADS_DIR / <name>`.

Clicking a source opens `open_preview`: a dialog shown as a right-hand drawer (`st.dialog(position="right")`, initial width `PREVIEW_WIDTH`, resizable by the user) with:

- a `st.segmented_control` choosing between two views, shown only when evidence was located:
  - **Evidence**: one located snippet at a time, as a highlighted crop (`evidence.render_crop`, cached by `crop_png`), with the quote underneath (clamped to 3 lines, full text on hover);
  - **Whole document**: one page at a time (`evidence.render_page`, cached by `page_png`), with every located snippet of that page highlighted. It opens on the first page with evidence; those pages are marked *evidence* in the page list;
- in both views a `toolbar`: previous / list / next and "N of M"; the zoom (`st.number_input` `pv_zoom`, `ZOOM_MIN`–`ZOOM_MAX` = 100–275 % in steps of 25, default 125, shared by both views); a popover listing snippets that couldn't be located (only if any); the download icon. The current item is kept in plain session state (`pv_evidence`, `pv_page`), not as a widget key, so switching views doesn't lose it. Both are reset each time a source is clicked.

**Zoom.** 100 % is the PDF's own size (72 dpi). Images are rendered at `zoom / 100 × HIDPI` (2) and shown at half their pixel width, so they stay sharp on high-density screens. `show_png` puts the image in a `.pv-viewer` box whose `max-height` is `calc(100vh - CHROME_…)`: the drawer always fits the viewport and only the image box scrolls when the image is larger. `CHROME_EVIDENCE` and `CHROME_DOCUMENT` are the heights of everything else in the drawer; adjust them if the layout above or below the image changes.

**Blur.** `PREVIEW_CSS`, injected with `st.html` at the start of the page, sets `backdrop-filter: blur(6px)` on `.stDialog`, the full-screen overlay Streamlit draws behind any dialog. It relies on that class name, so check it after a Streamlit upgrade. The same CSS styles the header, the empty state and the source chips, adds a visible focus ring (`:focus-visible`) to the custom-styled buttons and, under `prefers-reduced-motion: reduce`, turns off their transitions and the blur. Icons are Material Symbols (`:material/…:`), not emoji.

Changes inside the drawer rerun only the drawer, because a dialog behaves like a fragment. The drawer is modal: the chat behind it is inactive until it's closed.

What gets highlighted (`evidence_snippets`, in `ui/sources.py`): the model's quotes from that file. (Its fallback, the full retrieved passages of a file that wasn't quoted, is no longer reached from an answer, since such files aren't listed.) Both helpers have no Streamlit code, so they are unit tested (`tests/unit/test_sources.py`).

The dialog is built only on click, so PDFs aren't rendered for every message on every rerun. `locate_evidence` is cached on the path, the file's modification time and the snippets. Since each version of a file has its own folder, a new version never reuses the cache of an old one.

---

## 4. `rag_client.py`: talking to the backend

```
ingest_pdf(path, name, …) ─── send "rag/ingest_pdf" ──┐
ask(question, top_k, …) ────── send "rag/query_pdf_ai" ┤
list_documents() ───────────── send "rag/list_documents" ┤──▶ event_id ──▶ poll POST /v0/gql (every 0.2 s; REST fallback)
                                                       │                    ├─ Completed → return output
                                                       │                    ├─ Failed / Cancelled → RunFailed
                                                       │                    └─ deadline → TimeoutError
```

| Function | Timeout | Returns |
|---|---|---|
| `is_dev_server_up()` | 2 s | `True` if `INNGEST_DEV_URL` answers |
| `ingest_pdf(path, source_name, replace=True)` | 1800 s | the whole run output (`doc_id`, `source_name`, `ingested`, `deleted`) |
| `ask(question, top_k, doc_ids, legacy_sources)` | 120 s | the whole run output (`answer`, `sources`, `num_contexts`, `citations`) |
| `list_documents()` | 60 s | the `documents` list of the `rag/list_documents` run |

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
6. **Rendering** (separate, on demand): `render_crop` renders one snippet's area plus a `MARGIN` of 30 points, `render_page` a whole page, both at a given scale and with highlight annotations on the given word boxes. The annotations are added in memory only; the file is never saved.

### 5.2 Output

```python
Evidence(
    pages=[EvidencePage(page_number=12, snippets=[...], boxes=[[(x0, y0, x1, y1), ...], ...], coverage=0.94)],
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
