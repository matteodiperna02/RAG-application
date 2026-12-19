# 0019. The project is licensed under the AGPL-3.0

- **Status:** Accepted
- **Date:** 2026-12-19

## Context
The repository had no license, so legally nobody could reuse it, even though it is public on GitHub. The project also depends on PyMuPDF ([ADR-0008](0008-evidence-highlighting-in-the-ui.md)), which is dual-licensed: AGPL-3.0 or a commercial license from Artifex. The AGPL's § 13 covers software offered to users over a network. A hosted service built on PyMuPDF must therefore either offer its users its whole source under the AGPL, or buy the commercial license ([optimization analysis § 7.3](../optimization-analysis.md#73-licensing-pymupdf-is-agpl), plan item 0.6).

We considered three options:

| Option | For | Against |
|---|---|---|
| Buy PyMuPDF's commercial license | The code can stay closed | A recurring cost, before there is any revenue |
| Replace PyMuPDF with `pypdfium2` / `pdfplumber` | Permissive licenses, any license for the project | About 1–2 days of work; evidence location may get worse and must be checked with the evaluation |
| **License the project under the AGPL-3.0** | No cost and no code change; the repository is already public | Anyone may run the code as a competing service, if they publish their own source too |

## Decision
The project is licensed under the **GNU Affero General Public License v3.0 or later** (`AGPL-3.0-or-later`).

- The full text is in `LICENSE`, and `pyproject.toml` declares `license = "AGPL-3.0-or-later"`.
- **Offer of the source (AGPL § 13).** The UI sidebar shows a *Source code · AGPL-3.0* link to `RAG_SOURCE_URL`, which defaults to the public repository. A deployment must point it at the source of the version that is running, for example the release tag, and publish every change it makes.
- **Dependencies must remain compatible.** `tests/unit/test_dependency_licenses.py` reads the license metadata of every installed package. It fails if one is incompatible with the AGPL: non-commercial, source-available (SSPL, BUSL, Elastic), proprietary or GPL-2.0-only. It also fails if a package declares no license and nobody has reviewed it. Packages without license metadata that were checked by hand are listed in that test, with the license found and where it was checked. The test runs in CI with the rest of the suite.

## Consequences
- Using PyMuPDF in a hosted service is covered at no cost, and the current dependency tree is compatible: MIT, BSD, Apache-2.0, ISC, PSF and MPL-2.0. The Inngest Python SDK (Apache-2.0) has no license metadata and is in the reviewed list.
- The business has to be built on the service, not on the code: hosting, support, operations, enterprise features. A competitor may host the same code, as long as it publishes its own changes.
- **Secrets never go in the repository.** The git history was checked on 2026-12-19: `.env` was never committed, and no API keys were found.
- Contributions from other people come in under the AGPL. Relicensing the project later, for example to a closed or dual license, would need their consent. Ask for a contributor license agreement (CLA) before accepting external contributions, if that option must stay open.
- Closing the code later remains possible for our own code. It would then need PyMuPDF's commercial license, or replacing PyMuPDF, which supersedes this ADR.
- The Inngest dev server and Qdrant are separate programs reached over the network, not part of this program. Their own licenses only matter when they are deployed, in Phase 2.
