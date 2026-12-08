"""Streamlit UI: add PDFs in the sidebar, then chat with them.

Run from the project root:  uv run streamlit run src/rag_application/ui/app.py
"""

from pathlib import Path

import streamlit as st

from rag_application.config import DEFAULT_TOP_K, UPLOADS_DIR
from rag_application.ui import evidence, rag_client

st.set_page_config(page_title="Ask your PDFs", page_icon="📄", layout="centered")

ss = st.session_state
ss.setdefault("messages", [])  # chat history: {"role", "content", "sources", "num_contexts", "citations", "error"}
ss.setdefault("documents", {})  # filename -> chunks stored, for files ingested this session
ss.setdefault("uploader_key", 0)  # bumped to clear the uploader after a successful ingest


def ingest(files) -> None:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    failed = False
    with st.status(f"Ingesting {len(files)} file(s)…", expanded=True) as status:
        for f in files:
            st.write(f"Reading and indexing **{f.name}**…")
            path = UPLOADS_DIR / f.name
            path.write_bytes(f.getbuffer())
            try:
                ss.documents[f.name] = rag_client.ingest_pdf(path, source_id=f.name)
            except Exception as e:
                failed = True
                st.error(f"{f.name}: {e}")
        if failed:
            status.update(label="Some files could not be ingested", state="error")
            return
        status.update(label="Done", state="complete", expanded=False)
    st.toast(f"Ingested {len(files)} file(s)", icon="✅")
    ss.uploader_key += 1
    st.rerun()


def find_source_file(source: str) -> Path | None:
    """Map a source id from Qdrant to a PDF on disk: an absolute path, or a file in uploads/."""
    path = Path(source)
    if path.is_absolute() and path.is_file():
        return path
    path = UPLOADS_DIR / path.name
    return path if path.is_file() else None


@st.cache_data(show_spinner=False, max_entries=64)
def locate_evidence(path: str, modified: float, snippets: tuple[tuple[int | None, str], ...]) -> evidence.Evidence:
    # `modified` is part of the cache key, so a re-uploaded file with the same name is re-rendered
    return evidence.find_evidence(Path(path), list(snippets))


def evidence_snippets(citations: list[dict]) -> tuple[tuple[tuple[int | None, str], ...], bool]:
    """What to highlight for one file: the model's quotes if it quoted this file, else the retrieved passages."""
    quoted = tuple((c.get("page"), q) for c in citations for q in c.get("quotes") or [])
    if quoted:
        return quoted, True
    return tuple((c.get("page"), c["text"]) for c in citations), False


def open_preview(path: Path, citations: list[dict]) -> None:
    # Opened only on click, so PDFs are not rendered for every message on every rerun.
    @st.dialog(path.name, width="large", icon="📄")
    def _preview() -> None:
        snippets, quoted = evidence_snippets(citations)
        ev = None
        if snippets:
            with st.spinner("Finding the evidence in the PDF…"):
                ev = locate_evidence(str(path), path.stat().st_mtime, snippets)
            if quoted:
                st.caption("Highlighted: the sentences the model quoted to build its answer.")
            else:
                st.caption("The model didn't quote this file. Highlighted: the passages retrieved from it.")

        pages = ev.pages if ev else []
        tabs = st.tabs([f"Page {p.page_number}" for p in pages] + ["Whole document"])
        for tab, page in zip(tabs, pages):
            with tab:
                for snippet, png in zip(page.snippets, page.zoom_pngs):
                    st.image(png, width="stretch")
                    if quoted:
                        st.caption(f"“{snippet}”")
                with st.expander("Show the full page"):
                    st.image(page.page_png, width="stretch")
        with tabs[-1]:
            st.pdf(path, height=700)

        if ev and ev.not_found:
            st.warning(
                f"{len(ev.not_found)} highlight(s) couldn't be located in the PDF, "
                "for example because it's a scanned image without a text layer."
            )
            with st.expander("Show the text that wasn't located"):
                for text in ev.not_found:
                    st.markdown(f"> {text}")

        st.download_button(
            "Download PDF",
            data=path.read_bytes(),
            file_name=path.name,
            mime="application/pdf",
            on_click="ignore",
        )

    _preview()


def render_sources(m: dict, msg_index: int) -> None:
    sources = m.get("sources") or []
    if not sources:
        return
    citations = m.get("citations") or []
    by_source = {s: [c for c in citations if c.get("source") == s] for s in sources}
    # Files the model quoted first, then alphabetical
    sources = sorted(sources, key=lambda s: (not any(c.get("quotes") for c in by_source[s]), s))

    label = f"Sources · {len(sources)} file(s)"
    if m.get("num_contexts"):
        label += f", {m['num_contexts']} passages"
    st.caption(label)
    for i, source in enumerate(sources):
        path = find_source_file(source)
        cits = by_source[source]
        quoted = [c for c in cits if c.get("quotes")]
        pages = sorted({c["page"] for c in (quoted or cits) if c.get("page")})
        name = Path(source).name
        text = f"📄 {name}" + (f" · p. {', '.join(map(str, pages))}" if pages else "")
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
        help="Files are saved to uploads/ and indexed in Qdrant.",
    )
    if st.button("Ingest", type="primary", disabled=not files, width="stretch"):
        ingest(files)

    if ss.documents:
        st.caption("Ingested this session")
        for name, chunks in ss.documents.items():
            st.markdown(f"✅ **{name}** · {chunks} chunks")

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
st.title("📄 Ask your PDFs")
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
