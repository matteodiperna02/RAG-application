"""Command line of the evaluation suite: the commands that need no network."""

import pytest

from rag_application.evaluation import report
from rag_application.evaluation.__main__ import main, run_eval
from test_eval_runner import _report


def test_validate_passes_on_the_committed_golden_set(capsys):
    assert main(["validate"]) == 0
    assert capsys.readouterr().out.startswith("OK:")


def test_compare_prints_both_reports(tmp_path, capsys):
    a, b = report.write_report(_report(), tmp_path / "a.json"), report.write_report(_report(retrieval__mrr=0.9), tmp_path / "b.json")
    assert main(["compare", str(a), str(b)]) == 0
    assert "retrieval.mrr" in capsys.readouterr().out


def test_check_fails_on_a_regression(tmp_path, capsys):
    base = report.write_report(_report(), tmp_path / "base.json")
    good = report.write_report(_report(), tmp_path / "good.json")
    bad = report.write_report(_report(retrieval__recall_at_k=0.5), tmp_path / "bad.json")
    assert main(["check", str(good), "--baseline", str(base)]) == 0
    assert main(["check", str(bad), "--baseline", str(base)]) == 1
    assert "retrieval.recall_at_k" in capsys.readouterr().out


def test_run_refuses_unknown_item_ids():
    with pytest.raises(ValueError, match="unknown item ids: nope"):
        run_eval(only=["nope"])
