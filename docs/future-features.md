# Future features

Ideas for later implementations. They are not planned for a version yet: planned work and its order are in the [roadmap](known-issues.md#2-roadmap). When an idea is scheduled, move it there and link back here.

## How to add an idea

Copy the template below, give the idea the next free ID (`FF-N`) and add it to the index. An idea starts as **Idea**. It becomes **Planned** when it gets a roadmap version, and **Done** when it is released, with a link to the CHANGELOG.

```markdown
### FF-N. Title

- **Status:** Idea | Planned (version) | Done (version) | Dropped
- **Proposed:** YYYY-MM-DD

**Problem:** what the user can't do today.
**Idea:** what the feature does, from the user's point of view.
**How it could work:** components, data flow, technologies to evaluate.
**Open questions:** what has to be decided before building it.
**Depends on:** other features or known issues.
```

## Index

| ID | Feature | Status | Proposed |
|---|---|---|---|
| [FF-1](#ff-1-voice-questions) | Voice questions | Idea | 2026-12-08 |

---

## Ideas

### FF-1. Voice questions

- **Status:** Idea
- **Proposed:** 2026-12-08

**Problem:** the user can only type questions. Speaking is quicker when typing is inconvenient, for example when reading a printed document or working hands-free.

**Idea:** a microphone button next to the chat box. The user asks the question out loud, a speech-to-text model transcribes it, and the transcription is sent to the RAG pipeline as if it had been typed. The answer is text, with the usual sources and highlighted evidence. There is no spoken answer.

**How it could work:**

```
 microphone ──▶ audio (wav/webm) ──▶ speech-to-text ──▶ question text ──▶ rag/query_pdf_ai ──▶ answer (text) + sources
 (st.audio_input)                    (e.g. OpenAI transcription)          (unchanged pipeline)
```

1. **Capture.** Streamlit's `st.audio_input` records audio in the browser and returns it as a file, so no extra front-end code is needed.
2. **Transcription.** Two options:
   - *In the UI:* `rag_client` calls the speech-to-text API and then sends the text with `ask()` as today. This is the simplest, but the UI then calls OpenAI directly, which is against the rule that the UI talks only to Inngest ([ADR-0006](adr/0006-ui-talks-to-backend-through-inngest.md)).
   - *In the backend (preferred):* a new event, for example `rag/query_pdf_voice`, carries the audio file's path. Its function has a `transcribe` step followed by the same steps as `rag/query_pdf_ai`. Transcription is then traced and retried by Inngest like every other step.
3. **Show the transcription** in the chat as the user's message, so the user can see what was understood before reading the answer.

Models to evaluate: OpenAI `gpt-4o-mini-transcribe` or `gpt-4o-transcribe` (hosted, same API key), or a local Whisper model (no audio leaves the machine, but heavier to run).

**Open questions:**
- Language: detect it automatically, or let the user set it? Should a question asked in Italian about an English PDF be translated before retrieval, given that embeddings work across languages but less well?
- Should the user be able to edit the transcription before it is sent?
- Maximum recording length and audio format.
- Privacy: is sending audio to a hosted API acceptable for the target documents?

**Depends on:** the event payload carries a local file path, like ingestion does (KI-5), so the UI and the backend must still share a filesystem.
