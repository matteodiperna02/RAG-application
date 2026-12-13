"""Streamlit UI: add PDFs in the sidebar, then chat with them.

Run from the project root:  uv run streamlit run src/rag_application/ui/app.py
"""

import base64
from html import escape
from pathlib import Path

import streamlit as st

from rag_application.config import DEFAULT_TOP_K
from rag_application.ui import evidence, rag_client
from rag_application.ui.sources import evidence_snippets, find_source_file, group_citations
from rag_application.ui.uploads import remove_other_versions, same_name_conflicts, save_upload

st.set_page_config(page_title=" RAG Application", page_icon="📄", layout="centered")

ss = st.session_state
ss.setdefault("messages", [])  # chat history: {"role", "content", "sources", "num_contexts", "citations", "error"}
ss.setdefault("documents", {})  # doc_id -> {"name", "chunks"}, for files ingested this session
ss.setdefault("uploader_key", 0)  # bumped to clear the uploader after a successful ingest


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
                ss.documents = {k: d for k, d in ss.documents.items() if d["name"] != f.name}
            ss.documents[doc_id] = {"name": f.name, "chunks": out["ingested"]}
            replaced = replace and out["deleted"] > 0
            if out["ingested"] == 0:
                failed = True
                st.warning(
                    f"{f.name}: no text found (scanned PDF?), nothing was indexed."
                    + (" The previous version was removed." if replaced else "")
                )
            elif replaced:
                st.write(f"Replaced the previous version of **{f.name}**.")
        if failed:
            status.update(label="Some files were not indexed", state="error")
            return
        status.update(label="Done", state="complete", expanded=False)
    st.toast(f"Ingested {len(files)} file(s)", icon="✅")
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

PREVIEW_CSS = """
<style>
.stDialog { backdrop-filter: blur(6px); -webkit-backdrop-filter: blur(6px); }
.pv-viewer { overflow: auto; border: 1px solid rgba(128, 128, 128, 0.25); border-radius: 0.5rem; }
.pv-viewer img { display: block; max-width: none; margin: 0 auto; }
.pv-quote {
  margin-top: 0.25rem; font-size: 0.875rem; opacity: 0.75;
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
}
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

    @st.dialog(path.name, width=PREVIEW_WIDTH, position="right", icon="📄")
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
    # One line per document, not per name: two files with the same name are listed apart (ADR-0012)
    groups = group_citations(m.get("citations") or [], m["sources"])

    label = f"Sources · {len(groups)} file(s)"
    if m.get("num_contexts"):
        label += f", {m['num_contexts']} passages"
    st.caption(label)
    for i, g in enumerate(groups):
        cits = g.citations
        path = find_source_file(cits[0]["source"] if cits else g.name, g.doc_id)
        quoted = [c for c in cits if c.get("quotes")]
        pages = sorted({c["page"] for c in (quoted or cits) if c.get("page")})
        text = f"📄 {g.label}" + (f" · p. {', '.join(map(str, pages))}" if pages else "")
        if cits and not quoted:
            text += " (retrieved, not quoted)"
        if path is None:
            st.caption(f"{text} (file not found, no preview)")
        elif st.button(text, key=f"src_{msg_index}_{i}", help="Show the evidence in this PDF", type="tertiary"):
            open_preview(path, cits)


def render_message(m: dict, msg_index: int) -> None:
    with st.chat_message(m["role"]):
        if m.get("error"):
            st.error(m["content"])
            return
        st.markdown(m["content"])
        if m["role"] == "assistant":
            render_sources(m, msg_index)


# --- Backend check -----------------------------------------------------------
if not rag_client.is_dev_server_up():
    st.title("📄 Ask your PDFs")
    st.error(
        f"Can't reach the Inngest dev server at {rag_client.INNGEST_DEV_URL}. "
        "Start the backend (see the README), then reload this page."
    )
    st.code(
        "uv run uvicorn rag_application.backend.main:app --reload\n"
        "npx inngest-cli@latest dev -u http://127.0.0.1:8000/api/inngest --no-discovery",
        language="bash",
    )
    st.stop()

# --- Sidebar: documents and settings ----------------------------------------
with st.sidebar:
    st.header("Documents")
    files = st.file_uploader(
        "Add PDFs",
        type=["pdf"],
        accept_multiple_files=True,
        key=f"uploader_{ss.uploader_key}",
        help="Files are saved to uploads/<content hash>/ and indexed in Qdrant.",
    )
    replace = st.checkbox(
        "Replace documents with the same name",
        value=True,
        help="On: a stored document with the same file name is removed, so only this version is searched. "
        "Off: a file with the same name as a stored document is added next to it instead of replacing it.",
    )
    if st.button("Ingest", type="primary", disabled=not files, width="stretch"):
        ingest(files, replace)

    if ss.documents:
        st.caption("Ingested this session")
        names = [d["name"] for d in ss.documents.values()]
        for doc_id, d in ss.documents.items():
            short = f" · {doc_id[:6]}" if names.count(d["name"]) > 1 else ""
            st.markdown(f"✅ **{d['name']}**{short} · {d['chunks']} chunks")

    st.divider()
    st.header("Settings")
    top_k = st.slider(
        "Passages to retrieve",
        min_value=1,
        max_value=20,
        value=DEFAULT_TOP_K,
        help="More passages give the model more context, but answers get slower and cost more.",
    )
    if ss.messages and st.button("Clear chat", width="stretch"):
        ss.messages = []
        st.rerun()

# --- Main: chat --------------------------------------------------------------
st.html(PREVIEW_CSS)  # blurred backdrop behind the preview drawer, image viewer styles
st.title("RAG-APPLICATION")
st.caption("Answers use only your ingested documents and list their sources.")

if not ss.messages:
    st.info("Add a PDF in the sidebar, then ask a question below. Documents ingested earlier are already searchable.")

for i, m in enumerate(ss.messages):
    render_message(m, i)

if question := st.chat_input("Ask a question about your documents"):
    user_msg = {"role": "user", "content": question}
    ss.messages.append(user_msg)
    render_message(user_msg, len(ss.messages) - 1)

    with st.chat_message("assistant"):
        try:
            with st.spinner("Searching your documents and writing an answer…"):
                out = rag_client.ask(question, top_k)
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
