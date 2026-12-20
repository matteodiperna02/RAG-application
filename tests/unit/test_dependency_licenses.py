"""Every installed distribution has a license the AGPL-3.0 project can use (ADR-0019).

Reads the license metadata of the installed packages (no network). A new dependency fails this test if its
license is one the project can't combine with the AGPL (non-commercial, source-available, proprietary,
GPL-2.0-only), or if it declares no license at all and nobody has reviewed it yet: then check the license
at its source and add it to REVIEWED with what was found.
"""

import importlib.metadata as md
import re

# Packages whose metadata carries no license, checked by hand: name -> license and where it was checked.
REVIEWED = {
    "inngest": "Apache-2.0, LICENSE.md in github.com/inngest/inngest-py, checked 2026-12-19",
    "pymupdf4llm": "empty shim required by pymupdf 2.x (its METADATA says so); code is in pymupdf",
    "pymupdf-layout": "empty shim required by pymupdf 2.x (its METADATA says so); code is in pymupdf",
    "py-rust-stemmers": "MIT, LICENSE in github.com/qdrant/py-rust-stemmers, checked 2026-12-20 (dependency of fastembed)",
}

# Licenses that can't be combined with an AGPL-3.0 program offered to others.
INCOMPATIBLE = re.compile(
    r"non-?commercial|polyform|proprietary|\bSSPL\b|server side public|"
    r"\bBUSL\b|business source|elastic license|commons clause|GPL-2\.0-only|GPLv2 only",
    re.IGNORECASE,
)


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def license_text(dist: md.Distribution) -> str:
    """Everything the metadata says about the license: SPDX expression, classifiers and free text."""
    meta = dist.metadata
    parts = [meta.get("License-Expression") or "", meta.get("License") or ""]
    parts += [c for c in (meta.get_all("Classifier") or []) if c.startswith("License ::")]
    return " | ".join(p.strip() for p in parts if p and p.strip())


def is_compatible(text: str) -> bool:
    if "affero" in text.lower() or "AGPL" in text:
        return True  # dual-licensed AGPL or commercial (pymupdf): the AGPL option applies
    return not INCOMPATIBLE.search(text)


def installed():
    seen = {}
    for dist in md.distributions():
        name = dist.metadata["Name"]
        if name:
            seen.setdefault(_normalize(name), dist)
    return seen


def test_no_incompatible_license():
    bad = {name: text for name, dist in installed().items() if (text := license_text(dist)) and not is_compatible(text)}
    assert not bad, f"licenses not usable in an AGPL-3.0 project: {bad}"


def test_every_license_is_declared_or_reviewed():
    unknown = sorted(name for name, dist in installed().items() if not license_text(dist) and name not in REVIEWED)
    assert not unknown, f"no license in the metadata of {unknown}: check it at the source and add it to REVIEWED"


def test_reviewed_list_has_no_stale_entries():
    """A REVIEWED package that now declares its license, or is gone, should leave the list."""
    dists = installed()
    stale = sorted(n for n in REVIEWED if n not in dists or license_text(dists[n]))
    assert not stale, f"remove from REVIEWED: {stale}"


def test_classifier_checks():
    assert is_compatible("MIT")
    assert is_compatible("Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License")
    assert not is_compatible("PolyForm Noncommercial License 1.0.0")
    assert not is_compatible("SSPL-1.0")
    assert not is_compatible("GPL-2.0-only")
    assert is_compatible("LGPL-3.0-or-later")
