"""The full evaluation against the real OpenAI API and Qdrant. Paid, opt-in:

    RUN_EVAL=1 uv run pytest -m eval

Fails if a quality metric regresses against eval/baseline.json beyond its tolerance
(rag_application/evaluation/report.py, DEFAULT_TOLERANCE). The report is written to eval/results/.
"""

import uuid

import pytest

from conftest import TEST_COLLECTION_PREFIX
from rag_application.evaluation import dataset, report
from rag_application.evaluation.__main__ import run_eval

pytestmark = [pytest.mark.eval, pytest.mark.integration]


def test_golden_set_does_not_regress(real_openai_key, qdrant_url):
    rep = run_eval(collection=f"{TEST_COLLECTION_PREFIX}eval_{uuid.uuid4().hex[:8]}", qdrant_url=qdrant_url)
    path = report.write_report(rep, report.default_output_path(dataset.RESULTS_DIR, rep["meta"]["git"]))
    print(report.format_summary(rep), f"\nReport: {path}")

    assert rep["summary"]["errors"] == 0, [i["error"] for i in rep["items"] if "error" in i]
    if not dataset.BASELINE_PATH.exists():
        pytest.skip(f"no baseline yet: review {path} and copy it to {dataset.BASELINE_PATH}")
    baseline = report.load_report(dataset.BASELINE_PATH)
    assert report.comparable(baseline, rep) == [], "the baseline was recorded on another dataset or judge"
    assert report.regressions(baseline, rep) == []
