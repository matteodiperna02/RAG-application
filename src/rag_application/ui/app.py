"""Streamlit UI: add PDFs in the sidebar, then chat with them.

Run from the project root:  uv run streamlit run src/rag_application/ui/app.py
"""

import base64
from html import escape
from pathlib import Path

import streamlit as st

from rag_application.config import DEFAULT_TOP_K, SOURCE_URL
from rag_application.ui import evidence, rag_client
from rag_application.ui.library import doc_key, doc_label, scope
from rag_application.ui.sources import evidence_snippets, find_source_file, group_citations, quoted_groups
from rag_application.ui.uploads import remove_other_versions, same_name_conflicts, save_upload

st.set_page_config(page_title="RAG Application", page_icon=":material/menu_book:", layout="centered")

ss = st.session_state
ss.setdefault("messages", [])  # chat history: {"role", "content", "sources", "num_contexts", "citations", "error", "scope_note"}
ss.setdefault("uploader_key", 0)  # bumped to clear the uploader after a successful ingest
# ss.library: every stored document [{"doc_id", "source", "chunks"}], loaded from the backend (ADR-0013)
# ss.library_error: why the library couldn't be loaded, or None
# ss["lib_sel_<key>"]: checkbox of each document; checked = the questions search it


def load_library() -> None:
    """Reload the library through Inngest. Documents seen for the first time start selected."""
    try:
        ss.library, ss.library_error = rag_client.list_documents(), None
    except Exception as e:
        ss.library, ss.library_error = [], str(e)
    for d in ss.library:
        ss.setdefault(f"lib_sel_{doc_key(d)}", True)


def select_all(value: bool) -> None:
    for d in ss.library:
        ss[f"lib_sel_{doc_key(d)}"] = value


def selected_keys() -> set[str]:
    return {doc_key(d) for d in ss.library if ss.get(f"lib_sel_{doc_key(d)}")}


def ingest(files, replace: bool) -> None:
    if replace and (conflicts := same_name_conflicts([(f.name, f.getvalue()) for f in files])):
        st.error(
            f"Different files with the same name in this upload: {', '.join(conflicts)}. "
            "Turn off “Replace documents with the same name” to keep them all, or upload them one at a time."
        )
        return
    failed = False
    with st.status(f"Ingesting {len(files)} file(s)…", expanded=True) as status:
        for f in files:
            st.write(f"Reading and indexing **{f.name}**…")
            doc_id, path = save_upload(f.getvalue(), f.name)  # uploads/<doc_id>/<name> (ADR-0012)
            try:
                out = rag_client.ingest_pdf(path, source_name=f.name, replace=replace)
            except Exception as e:
                failed = True
                st.error(f"{f.name}: {e}")
                continue
            if replace:
                remove_other_versions(f.name, doc_id)
            replaced = replace and out["deleted"] > 0
            if out["superseded"]:
                # A newer upload of the same document or name finished first and was kept (ADR-0017)
                st.write(f"**{f.name}**: a newer upload of this document was kept instead.")
            elif out["ingested"] == 0:
                failed = True
                st.warning(
                    f"{f.name}: no text found (scanned PDF?), nothing was indexed."
                    + (" The previous version was removed." if replaced else "")
                )
            elif replaced:
                st.write(f"Replaced the previous version of **{f.name}**.")
        if failed:
            status.update(label="Some files were not indexed", state="error")
        else:
            status.update(label="Done", state="complete", expanded=False)
    load_library()  # also after a partial failure: the files that succeeded are stored
    if failed:
        return
    st.toast(f"Ingested {len(files)} file(s)", icon=":material/check_circle:")
    ss.uploader_key += 1
    st.rerun()


@st.cache_data(show_spinner=False, max_entries=64)
def locate_evidence(
    path: str, modified: float, snippets: tuple[tuple[int | None, str], ...], version: int = evidence.FORMAT_VERSION
) -> evidence.Evidence:
    # `modified` is part of the cache key, so a file rewritten at the same path is searched again;
    # `version` too, so results cached by an older shape of Evidence are never returned after an upgrade
    return evidence.find_evidence(Path(path), list(snippets))


@st.cache_data(show_spinner=False, max_entries=16)
def count_pages(path: str, modified: float) -> int:
    return evidence.page_count(Path(path))


@st.cache_data(show_spinner=False, max_entries=64)
def page_png(path: str, modified: float, index: int, scale: float, highlights: tuple) -> bytes:
    return evidence.render_page(Path(path), index, scale, list(highlights))


@st.cache_data(show_spinner=False, max_entries=64)
def crop_png(path: str, modified: float, index: int, boxes: tuple, scale: float) -> bytes:
    return evidence.render_crop(Path(path), index, list(boxes), scale)


PREVIEW_WIDTH = 800  # initial width in pixels of the preview drawer; the user can resize it
EVIDENCE, DOCUMENT = "Evidence", "Whole document"
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP, ZOOM_DEFAULT = 100, 275, 25, 125  # percent of the PDF's own size
HIDPI = 2  # images are rendered at twice their on-screen size, so text stays sharp on dense screens
# Height of what surrounds the image in the drawer (title, view switch, caption, toolbar, quote),
# so that the drawer fits in the viewport without scrolling; the image area scrolls instead.
CHROME_EVIDENCE, CHROME_DOCUMENT = 340, 230

STARTER_QUESTIONS = [  # shown on an empty chat; generic enough for any document
    "Summarize the key points",
    "What are the main dates and deadlines?",
    "Which terms are defined, and how?",
]

# Main area: header, empty state, source chips, preview drawer. Like SIDEBAR_CSS, no fixed text or
# background colours: text inherits the theme, surfaces are semi-transparent tints of the indigo accent.
PREVIEW_CSS = """
<style>
/* Header: title, subtitle and a chip that says which documents the next question searches */
.app-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 1rem; flex-wrap: wrap;
  padding: 0.25rem 0 0.9rem; margin-bottom: 0.5rem; border-bottom: 1px solid rgba(128, 128, 128, 0.22); }
.app-title { font-size: 1.6rem; font-weight: 700; letter-spacing: -0.02em; line-height: 1.2; margin: 0; padding: 0; }
.app-sub { font-size: 0.92rem; opacity: 0.75; margin: 0.2rem 0 0; line-height: 1.5; }
.scope-chip { display: inline-flex; align-items: center; gap: 0.4rem; white-space: nowrap; font-size: 0.82rem;
  font-weight: 550; padding: 0.3rem 0.7rem; border-radius: 999px;
  background: rgba(99, 102, 241, 0.1); border: 1px solid rgba(99, 102, 241, 0.3); }
.scope-chip .scope-dot { width: 0.45rem; height: 0.45rem; border-radius: 50%; background: #6366F1; }
.scope-chip.is-warn { background: rgba(245, 158, 11, 0.12); border-color: rgba(245, 158, 11, 0.45); }
.scope-chip.is-warn .scope-dot { background: #F59E0B; }

/* Empty state: three numbered steps */
.empty { padding: 1.25rem 1.25rem 0.5rem; border-radius: 0.85rem; border: 1px solid rgba(128, 128, 128, 0.22);
  background: rgba(99, 102, 241, 0.04); margin: 0.5rem 0 0.75rem; }
.empty h2 { font-size: 1.05rem; font-weight: 650; margin: 0 0 0.75rem; padding: 0; }
.empty ol { list-style: none; margin: 0; padding: 0; counter-reset: step; }
.empty li { counter-increment: step; display: flex; gap: 0.75rem; align-items: baseline; margin: 0 0 0.75rem;
  line-height: 1.5; font-size: 0.95rem; }
.empty li::before { content: counter(step); flex: none; width: 1.5rem; height: 1.5rem; border-radius: 50%;
  display: inline-grid; place-items: center; font-size: 0.8rem; font-weight: 650; color: #fff; background: #4F46E5; }
.empty li span { opacity: 0.8; }

/* Sources under an answer: one outlined chip per quoted document */
[class*="st-key-src_list_"] button { border: 1px solid rgba(99, 102, 241, 0.35) !important; border-radius: 999px;
  padding: 0.2rem 0.75rem; min-height: 2rem; transition: background 150ms ease-out, border-color 150ms ease-out; }
[class*="st-key-src_list_"] button:hover { background: rgba(99, 102, 241, 0.1); border-color: rgba(99, 102, 241, 0.6) !important; }

/* A visible ring on keyboard focus for the custom-styled buttons (chips, library rows) */
[class*="st-key-src_list_"] button:focus-visible, [class*="st-key-lib_"] button:focus-visible {
  outline: 2px solid #6366F1; outline-offset: 2px; }

@media (prefers-reduced-motion: reduce) {
  [class*="st-key-src_list_"] button, [class*="st-key-lib_row_"] { transition: none !important; }
  .stDialog { backdrop-filter: none !important; -webkit-backdrop-filter: none !important; }
}

.stDialog { backdrop-filter: blur(6px); -webkit-backdrop-filter: blur(6px); }
.pv-viewer { overflow: auto; border: 1px solid rgba(128, 128, 128, 0.25); border-radius: 0.5rem; }
.pv-viewer img { display: block; max-width: none; margin: 0 auto; }
.pv-quote {
  margin-top: 0.25rem; font-size: 0.875rem; opacity: 0.75;
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
}
</style>
"""


SIDEBAR_WIDTH = 340  # pixels; the sidebar can be collapsed but not resized
LIBRARY_ROWS = 7  # more documents than this scroll inside the library
LIBRARY_HEIGHT = 320  # pixels of the scrolling library
LIBRARY_SEARCH_FROM = 5  # show the search box when the library has more documents than this

SIDEBAR_CSS = f"""
<style>
/* Fixed width: hide the drag handle (and the wrapper that catches the drag); collapsing still works */
[data-testid="stSidebar"] div:has(> [data-testid="stSidebarResizeHandle"]),
[data-testid="stSidebarResizeHandle"] {{ display: none !important; }}
[data-testid="stSidebar"][data-collapsed="false"] {{
  width: {SIDEBAR_WIDTH}px !important; min-width: {SIDEBAR_WIDTH}px !important; max-width: {SIDEBAR_WIDTH}px !important;
}}
[data-testid="stSidebarUserContent"] {{ padding-top: 0.25rem; }}

/* No fixed text or background colours below: text inherits the theme's colour, and surfaces use
   semi-transparent tints, so everything works with the light and the dark theme */

/* Brand */
.sb-brand {{ display: flex; align-items: center; gap: 0.7rem; padding: 0.1rem 0.15rem 0.6rem; }}
.sb-mark {{
  width: 2.1rem; height: 2.1rem; border-radius: 0.65rem; display: grid; place-items: center; flex: none;
  background: linear-gradient(135deg, #6366F1, #4338CA); color: #fff; font-weight: 700; font-size: 1rem;
  box-shadow: 0 4px 12px rgba(79, 70, 229, 0.28);
}}
.sb-name {{ font-weight: 650; font-size: 0.98rem; letter-spacing: -0.01em; line-height: 1.2; }}
.sb-sub {{ font-size: 0.8rem; opacity: 0.72; line-height: 1.3; }}

/* Sections as cards (the card colour is the theme's sidebar secondaryBackgroundColor) */
[data-testid="stSidebar"] [data-testid="stExpander"] details {{
  border-radius: 0.85rem; box-shadow: 0 1px 2px rgba(16, 24, 40, 0.06);
}}
[data-testid="stSidebar"] [data-testid="stExpander"] summary {{ padding-top: 0.55rem; padding-bottom: 0.55rem; }}
[data-testid="stSidebar"] [data-testid="stExpander"] summary p {{ font-weight: 600; font-size: 0.86rem; letter-spacing: 0.01em; }}
[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] {{
  border: 1.5px dashed rgba(99, 102, 241, 0.45); background: rgba(99, 102, 241, 0.06); border-radius: 0.7rem;
}}

/* Library rows */
[class*="st-key-lib_row_"] {{ flex-wrap: nowrap; padding: 0.1rem 0.35rem; border-radius: 0.55rem; transition: background 120ms ease; }}
[class*="st-key-lib_row_"]:hover {{ background: rgba(99, 102, 241, 0.08); }}
/* The name button takes the free width and truncates long names with an ellipsis */
[class*="st-key-lib_open_"] {{ flex: 1 1 0 !important; min-width: 0 !important; }}
[class*="st-key-lib_open_"] * {{ min-width: 0; max-width: 100%; justify-content: flex-start; text-align: left; }}
[class*="st-key-lib_open_"] button {{ width: 100%; justify-content: flex-start; font-size: 0.86rem; }}
[class*="st-key-lib_open_"] button div, [class*="st-key-lib_open_"] button span {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.st-key-lib_toolbar button p {{ font-size: 0.8rem; }}

/* Footer */
.sb-status {{ display: inline-flex; align-items: center; gap: 0.4rem; font-size: 0.8rem; opacity: 0.75; }}
.sb-dot {{ width: 0.45rem; height: 0.45rem; border-radius: 50%; background: #22C55E; box-shadow: 0 0 0 3px rgba(34, 197, 94, 0.18); }}
.st-key-sb_footer {{ padding: 0.5rem 0.2rem 0; border-top: 1px solid rgba(128, 128, 128, 0.22); margin-top: 0.25rem; }}
</style>
"""


def show_png(png: bytes, chrome: int) -> None:
    """The image at its rendered size (divided by HIDPI), in a box that scrolls when it's larger."""
    width = int.from_bytes(png[16:20], "big") // HIDPI  # from the PNG header
    st.markdown(
        f'<div class="pv-viewer" style="max-height: calc(100vh - {chrome}px)">'
        f'<img src="data:image/png;base64,{base64.b64encode(png).decode()}" width="{width}" alt=""></div>',
        unsafe_allow_html=True,
    )


def toolbar(labels: list[str], key: str, noun: str, path: Path, not_found: list[str]) -> tuple[int, int]:
    """Previous / picker / next, zoom, download, and the snippets that weren't located.

    Returns (selected index, zoom percent). The index is plain state in ss[key], not a widget key,
    so the position survives while the other view is shown.
    """
    n = len(labels)
    if ss.get(key) not in range(n):
        ss[key] = 0
    picker = f"{key}_picker"
    ss[picker] = ss[key]

    def go(index: int) -> None:
        ss[key] = max(0, min(n - 1, index))

    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        st.button(
            ":material/chevron_left:",
            key=f"{key}_prev",
            help=f"Previous {noun}",
            on_click=lambda: go(ss[key] - 1),
            disabled=ss[key] == 0,
        )
        st.selectbox(
            noun.capitalize(),
            options=range(n),
            format_func=lambda i: labels[i],
            key=picker,
            on_change=lambda: go(ss[picker]),
            label_visibility="collapsed",
            width=210,
        )
        st.button(
            ":material/chevron_right:",
            key=f"{key}_next",
            help=f"Next {noun}",
            on_click=lambda: go(ss[key] + 1),
            disabled=ss[key] == n - 1,
        )
        st.caption(f"{ss[key] + 1} of {n}")
        st.space("stretch")
        zoom = st.number_input(
            "Zoom",
            min_value=ZOOM_MIN,
            max_value=ZOOM_MAX,
            value=ZOOM_DEFAULT,
            step=ZOOM_STEP,
            format="%d",
            key="pv_zoom",
            icon=":material/zoom_in:",
            help=f"Zoom in percent, from {ZOOM_MIN} to {ZOOM_MAX} (100 = the PDF's own size)",
            label_visibility="collapsed",
            width=140,
        )
        st.caption("%")
        if not_found:
            with st.popover(f":material/warning: {len(not_found)}", help="Highlights that couldn't be located"):
                st.caption(
                    f"{len(not_found)} highlight(s) couldn't be located in the PDF, "
                    "for example because it's a scanned image without a text layer."
                )
                for text in not_found:
                    st.markdown(f"> {text}")
        st.download_button(
            ":material/download:",
            data=path.read_bytes(),
            file_name=path.name,
            mime="application/pdf",
            on_click="ignore",
            key="pv_download",
            help="Download PDF",
        )
    return ss[key], int(zoom)


def open_preview(path: Path, citations: list[dict]) -> None:
    # Opened only on click, so PDFs are not rendered for every message on every rerun.
    # The drawer is a dialog, so widgets inside it rerun only the drawer, not the chat.
    for k in ("pv_evidence", "pv_page"):
        ss.pop(k, None)

    @st.dialog(path.name, width=PREVIEW_WIDTH, position="right", icon=":material/picture_as_pdf:")
    def _preview() -> None:
        modified = path.stat().st_mtime
        snippets, quoted = evidence_snippets(citations)
        ev = None
        if snippets:
            with st.spinner("Finding the evidence in the PDF…"):
                ev = locate_evidence(str(path), modified, snippets)
        not_found = ev.not_found if ev else []
        # One entry per located snippet, in page order: (0-based page index, text, word boxes)
        items = [(p.page_number - 1, t, b) for p in (ev.pages if ev else []) for t, b in zip(p.snippets, p.boxes)]

        mode = DOCUMENT
        if items:
            mode = st.segmented_control(
                "View", [EVIDENCE, DOCUMENT], default=EVIDENCE, required=True, key="pv_mode", label_visibility="collapsed"
            )

        if mode == EVIDENCE:
            if quoted:
                st.caption("Highlighted: the sentences the model quoted to build its answer.")
            else:
                st.caption("The model didn't quote this file. Highlighted: the passages retrieved from it.")
            labels = [f"Evidence {i + 1} · page {page + 1}" for i, (page, _, _) in enumerate(items)]
            i, zoom = toolbar(labels, "pv_evidence", "evidence", path, not_found)
            page, text, boxes = items[i]
            show_png(crop_png(str(path), modified, page, tuple(boxes), zoom / 100 * HIDPI), CHROME_EVIDENCE)
            if quoted:
                st.html(f'<div class="pv-quote" title="{escape(text)}">“{escape(text)}”</div>')
        else:
            highlights: dict[int, list] = {}
            for page, _, boxes in items:
                highlights.setdefault(page, []).extend(boxes)
            total = count_pages(str(path), modified)
            labels = [f"Page {i + 1}" + (" · evidence" if i in highlights else "") for i in range(total)]
            if "pv_page" not in ss and highlights:
                ss.pv_page = min(highlights)  # start on the first page with evidence
            index, zoom = toolbar(labels, "pv_page", "page", path, not_found)
            png = page_png(str(path), modified, index, zoom / 100 * HIDPI, tuple(highlights.get(index, ())))
            show_png(png, CHROME_DOCUMENT)

    _preview()


def render_sources(m: dict, msg_index: int) -> None:
    if not m.get("sources"):
        return
    # One line per document, not per name: two files with the same name are listed apart (ADR-0012).
    # Only the documents the model quoted: the others were context, not evidence (ADR-0013).
    groups = quoted_groups(group_citations(m.get("citations") or [], m["sources"]))

    retrieved = f"{m['num_contexts']} passages retrieved" if m.get("num_contexts") else ""
    if not groups:
        st.caption(" · ".join(filter(None, ["No source quoted", retrieved])))
        return
    st.caption(" · ".join(filter(None, [f"Sources · {len(groups)} file(s)", retrieved])))
    # Chips that wrap onto the next line; a click opens the evidence drawer
    with st.container(horizontal=True, wrap=True, gap="small", key=f"src_list_{msg_index}"):
        for i, g in enumerate(groups):
            cits = g.citations
            path = find_source_file(cits[0]["source"], g.doc_id)
            pages = sorted({c["page"] for c in cits if c.get("quotes") and c.get("page")})
            text = g.label + (f" · p. {', '.join(map(str, pages))}" if pages else "")
            if path is None:
                st.caption(f":material/link_off: {text} (file not found, no preview)")
            elif st.button(
                text, key=f"src_{msg_index}_{i}", icon=":material/picture_as_pdf:", type="tertiary",
                help="Show the evidence in this PDF",
            ):
                open_preview(path, cits)


def render_message(m: dict, msg_index: int) -> None:
    with st.chat_message(m["role"]):
        if m.get("error"):
            st.error(m["content"], icon=":material/error:")
            return
        st.markdown(m["content"])
        if m.get("scope_note"):
            st.caption(f":material/filter_list: {m['scope_note']}")
        if m["role"] == "assistant":
            render_sources(m, msg_index)


# --- Backend check -----------------------------------------------------------
def header(chip: str, warn: bool = False) -> None:
    """Page title and subtitle, with a chip on the right saying what the next question searches."""
    st.html(
        '<div class="app-head"><div><h1 class="app-title">Ask your documents</h1>'
        '<p class="app-sub">Answers use only your ingested PDFs and cite the passages they quote.</p></div>'
        f'<span class="scope-chip{" is-warn" if warn else ""}" role="status">'
        f'<span class="scope-dot" aria-hidden="true"></span>{escape(chip)}</span></div>'
    )


def plural(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def use_starter() -> None:
    """A starter question was clicked: ask it on this rerun and clear the pills."""
    if ss.get("starter"):
        ss.pending_question = ss.starter
        ss.starter = None


st.html(PREVIEW_CSS)  # header, empty state, source chips, focus rings, preview drawer

# --- Backend check -----------------------------------------------------------
if not rag_client.is_dev_server_up():
    header("Backend offline", warn=True)
    st.error(
        f"Can't reach the Inngest dev server at {rag_client.INNGEST_DEV_URL}. "
        "Start the backend with `./start.sh` (or by hand, as below), then try again.",
        icon=":material/cloud_off:",
    )
    st.code(
        "uv run uvicorn rag_application.backend.main:app --reload --port 8010\n"
        "npx inngest-cli@latest dev -u http://127.0.0.1:8010/api/inngest --no-discovery",
        language="bash",
    )
    st.button("Try again", icon=":material/refresh:", type="primary")  # a click reruns the check
    st.stop()

if "library" not in ss:
    load_library()

# --- Sidebar: three collapsible sections ------------------------------------
st.html(SIDEBAR_CSS)  # fixed-width sidebar (collapsible, not resizable), card-style sections
with st.sidebar:
    st.html(
        '<div class="sb-brand"><div class="sb-mark">R</div>'
        '<div><div class="sb-name">RAG Application</div><div class="sb-sub">Ask questions about your PDFs</div></div></div>'
    )

    # 1. Add documents
    with st.expander("Add documents", expanded=True, key="sec_upload", icon=":material/upload_file:"):
        files = st.file_uploader(
            "PDF files",
            type=["pdf"],
            accept_multiple_files=True,
            key=f"uploader_{ss.uploader_key}",
            label_visibility="collapsed",
            help="Files are saved to uploads/<content hash>/ and indexed in Qdrant.",
        )
        replace = st.toggle(
            "Replace documents with the same name",
            value=True,
            key="replace_same_name",
            help="On: a stored document with the same file name is removed, so only this version is searched. "
            "Off: a file with the same name as a stored document is added next to it instead of replacing it.",
        )
        if st.button("Ingest", type="primary", icon=":material/bolt:", disabled=not files, width="stretch"):
            ingest(files, replace)

    # 2. Library: every stored document; checked ones are searched, a click on the name opens it (ADR-0013)
    with st.expander("Library", expanded=True, key="sec_library", icon=":material/folder_open:"):
        n_docs, n_selected = len(ss.library), len(selected_keys())
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key="lib_toolbar"):
            st.caption(f"{n_selected} of {n_docs} selected" if n_docs else "No documents yet: ingest a PDF above.")
            st.space("stretch")
            if n_docs:
                st.button("All", key="lib_all", type="tertiary", on_click=select_all, args=(True,), help="Ask about every document")
                st.button("None", key="lib_none", type="tertiary", on_click=select_all, args=(False,), help="Clear the selection")
            st.button(
                "", icon=":material/refresh:", key="lib_refresh", type="tertiary", on_click=load_library,
                help="Reload the list of stored documents",
            )
        if ss.library_error:
            st.error(f"Couldn't load the library: {ss.library_error}. Questions search every document.", icon=":material/error:")
        elif ss.library:
            query = ""
            if n_docs > LIBRARY_SEARCH_FROM:
                query = st.text_input(
                    "Search documents", key="lib_query", placeholder="Search documents",
                    icon=":material/search:", label_visibility="collapsed",
                )
            shown = [d for d in ss.library if query.lower() in d["source"].lower()]
            with st.container(height=LIBRARY_HEIGHT if len(shown) > LIBRARY_ROWS else "content", border=False, key="lib_list"):
                if not shown:
                    st.caption("No document matches.")
                for i, d in enumerate(shown):
                    key, label = doc_key(d), doc_label(d, ss.library)
                    path = find_source_file(d["source"], d["doc_id"])
                    with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"lib_row_{i}"):
                        # persist_state: a checkbox hidden by the search keeps its value
                        st.checkbox(
                            label, key=f"lib_sel_{key}", label_visibility="collapsed",
                            help="Include this document in questions", persist_state="session",
                        )
                        st.button(
                            label,
                            key=f"lib_open_{key}",
                            type="tertiary",
                            icon=":material/description:",
                            disabled=path is None,
                            help="Open this document" if path else "File not found in uploads/: no preview",
                            on_click=lambda p=path: ss.update(preview_path=p),
                        )
                        st.badge(str(d["chunks"]), color="gray", help=f"{d['chunks']} chunks stored")

    # 3. Retrieval
    with st.expander("Retrieval", expanded=False, key="sec_retrieval", icon=":material/tune:"):
        top_k = st.slider(
            "Passages to retrieve",
            min_value=1,
            max_value=20,
            value=DEFAULT_TOP_K,
            key="top_k",
            help="More passages give the model more context, but answers get slower and cost more.",
        )

    # Footer
    with st.container(horizontal=True, vertical_alignment="center", key="sb_footer"):
        st.html('<span class="sb-status"><span class="sb-dot" aria-hidden="true"></span>Backend connected</span>')
        st.space("stretch")
        if ss.messages:
            # Confirm first: the conversation can't be restored
            with st.popover("Clear chat", icon=":material/delete_sweep:", type="tertiary", key="clear_chat"):
                st.caption("Delete this conversation? Your documents stay in the library.")
                if st.button("Clear", type="primary", icon=":material/delete:", key="clear_chat_confirm", width="stretch"):
                    ss.messages = []
                    st.rerun()
    # AGPL § 13: users of the app over a network are offered its source (ADR-0019)
    st.caption(f"[Source code]({SOURCE_URL}) · AGPL-3.0")

# --- Main: chat --------------------------------------------------------------
selected = selected_keys()
fields = scope(ss.library, selected)
n_docs = len(ss.library)
nothing_selected = bool(ss.library) and not selected
if ss.library_error:
    header("Searching all documents")
elif not n_docs:
    header("No documents yet", warn=True)
elif nothing_selected:
    header("No document selected", warn=True)
elif not fields:
    header(f"Searching all {plural(n_docs, 'document')}" if n_docs > 1 else "Searching 1 document")
else:
    header(f"Searching {len(selected)} of {plural(n_docs, 'document')}")

if preview_path := ss.pop("preview_path", None):  # a document clicked in the library
    open_preview(preview_path, [])

if not ss.messages and not ss.get("pending_question"):
    if n_docs or ss.library_error:
        st.html(
            '<div class="empty"><h2>What would you like to know?</h2><ol>'
            "<li><div>Ask a question below <span>— in your own words, about the selected documents.</span></div></li>"
            "<li><div>Open a source under the answer <span>to see the quoted passage highlighted in the PDF.</span></div></li>"
            "<li><div>Narrow the search <span>by unchecking documents in the sidebar Library.</span></div></li>"
            "</ol></div>"
        )
        st.pills(
            "Try asking", STARTER_QUESTIONS, key="starter", on_change=use_starter, disabled=nothing_selected,
        )
    else:
        st.html(
            '<div class="empty"><h2>Start by adding a document</h2><ol>'
            "<li><div>Add PDFs <span>in the sidebar, under <b>Add documents</b>, then click <b>Ingest</b>.</span></div></li>"
            "<li><div>Choose what to search <span>by checking documents in the <b>Library</b>.</span></div></li>"
            "<li><div>Ask a question <span>below: every answer cites the passages it used.</span></div></li>"
            "</ol></div>"
        )

for i, m in enumerate(ss.messages):
    render_message(m, i)

placeholder = "Select at least one document in the sidebar" if nothing_selected else "Ask a question about your documents"
question = st.chat_input(placeholder, disabled=nothing_selected)
if not question and not nothing_selected:
    question = ss.pop("pending_question", None)  # a starter question clicked above
if question:
    user_msg = {"role": "user", "content": question}
    if fields:
        user_msg["scope_note"] = f"Asked about {len(selected)} of {len(ss.library)} documents"
    ss.messages.append(user_msg)
    render_message(user_msg, len(ss.messages) - 1)

    with st.chat_message("assistant"):
        try:
            with st.spinner("Searching your documents and writing an answer…"):
                out = rag_client.ask(question, top_k, **fields)
            reply = {
                "role": "assistant",
                "content": out.get("answer") or "(No answer)",
                "sources": out.get("sources", []),
                "num_contexts": out.get("num_contexts"),
                "citations": out.get("citations", []),
            }
        except Exception as e:
            reply = {"role": "assistant", "content": f"Couldn't get an answer: {e}", "error": True}
    ss.messages.append(reply)
    st.rerun()
