# Documentation

Documentation for **RAG-application** `0.5.0`, a PDF question-answering service (SaaS) built on Retrieval-Augmented Generation. This release is the single-tenant core, run in development mode on one host. For installation and first run, start from the [project README](../README.md).

## Map

| Document | Type | Read it to… |
|---|---|---|
| [demo.md](demo.md) | Walkthrough | see the application in action, with screenshots |
| [architecture.md](architecture.md) | Design | understand the system: context, components, runtime flows, data model, quality attributes |
| [interfaces.md](interfaces.md) | Reference | call the functions: Inngest events, run outputs, Qdrant payload, Pydantic models |
| [configuration.md](configuration.md) | Reference | change a setting: environment variables and every constant, with its file |
| [development.md](development.md) | Guide | work on the code: workflow, conventions, manual test plan, how to extend |
| [troubleshooting.md](troubleshooting.md) | Guide | fix a problem: symptoms, causes and fixes by component |
| [known-issues.md](known-issues.md) | Status | know what doesn't work yet and what's planned |
| [future-features.md](future-features.md) | Ideas | see ideas for later implementations, and add new ones |
| [optimization-analysis.md](optimization-analysis.md) | Analysis | see what can be optimized (retrieval, cost, latency, cloud, multi-tenancy) and how |
| [adr/](adr/README.md) | Decisions | know why the main design choices were made |
| [plans/](plans/) | Plans | see how a roadmap item was planned: [automated tests](plans/0.2.0-automated-tests.md), [document identity](plans/0.2.0-document-identity.md) (0.2.0), [document library](plans/0.3.0-document-library.md) (0.3.0); proposed: [the RAG as a reusable API (1.0.0)](plans/1.0.0-reusable-rag-api.md), with [core service](plans/0.6.0-core-service.md) (0.6.0), [public API](plans/0.7.0-public-api.md) (0.7.0), [deployment and clients](plans/0.8.0-deployment-and-clients.md) (0.8.0), [hardening and release](plans/1.0.0-hardening-and-release.md) (1.0.0) |
| [technologies/inngest.md](technologies/inngest.md) | Explainer | learn Inngest and how the backend uses it |
| [technologies/qdrant.md](technologies/qdrant.md) | Explainer | learn Qdrant and the `QdrantStorage` class |
| [technologies/docker.md](technologies/docker.md) | Explainer | learn Docker and run the Qdrant container |
| [technologies/streamlit.md](technologies/streamlit.md) | Explainer | learn how the UI, the Inngest client and the evidence highlighter work |
| [../CHANGELOG.md](../CHANGELOG.md) | History | see what changed in each milestone |

## Suggested reading order

1. New to the project: [README](../README.md) → [demo.md](demo.md) → [architecture.md](architecture.md) → the technology explainers.
2. Changing code: [development.md](development.md) (workflow and tests: `uv run pytest`) → [interfaces.md](interfaces.md) → [configuration.md](configuration.md).
3. Something is broken: [troubleshooting.md](troubleshooting.md) → [known-issues.md](known-issues.md).

## Conventions

- Documentation is written in English, in Markdown, and lives next to the code: update it in the same commit as the change it describes.
- Paths are relative to the project root unless a link says otherwise.
- Commands are run from the project root, with `uv run` for anything Python.
- Each significant design choice gets a new ADR in [adr/](adr/README.md); ADRs are never edited after acceptance, only superseded.
- Images go in [images/](images/); demo screenshots in [images/demo/](images/demo/), numbered in walkthrough order.
- User-visible changes are recorded in [CHANGELOG.md](../CHANGELOG.md).
