"""Turns per-question results into a report: summary metrics, metadata, comparison with another run."""

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from rag_application.evaluation import metrics
from rag_application.evaluation.dataset import ITEM_TYPES

REPORT_VERSION = 1

# Summary metrics where a lower value is better; every other metric is better when higher
LOWER_IS_BETTER = {"errors", "refusal.false_refusal_rate"}
LOWER_IS_BETTER_PREFIXES = ("latency_s.", "tokens.")

# Allowed drop before a metric counts as a regression (absolute, on a 0-1 scale).
# Retrieval with the same corpus and models is nearly deterministic; LLM-generated scores vary.
DEFAULT_TOLERANCE = {"retrieval.": 0.02, "answer.": 0.08, "evidence.": 0.05, "refusal.": 0.15, "errors": 0}


def _judged(results: list[dict], key: str) -> list[float | None]:
    return [metrics.unit_score((r.get("judgement") or {}).get(key)) for r in results if r.get("judgement")]


def summarize(results: list[dict]) -> dict:
    ok = [r for r in results if "error" not in r]
    answerable = [r for r in ok if r["answerable"]]
    unanswerable = [r for r in ok if not r["answerable"]]
    quotes = sum(r["quotes"] for r in ok)

    def p(key: str, q: float):
        return metrics.percentile([r["latency_s"][key] for r in ok if key in r["latency_s"]], q)

    by_type = {}
    for t in ITEM_TYPES:
        rs = [r for r in ok if r["type"] == t]
        if rs:
            by_type[t] = {
                "n": len(rs),
                "recall_at_k": metrics.mean(r.get("recall_at_k") for r in rs),
                "correctness": metrics.mean(_judged(rs, "correctness")),
            }

    return {
        "questions": len(results),
        "errors": len(results) - len(ok),
        "retrieval": {
            "recall_at_1": metrics.mean(r["recall_at_1"] for r in answerable),
            "recall_at_k": metrics.mean(r["recall_at_k"] for r in answerable),
            "mrr": metrics.mean(r["reciprocal_rank"] for r in answerable),
            "ndcg_at_k": metrics.mean(r["ndcg_at_k"] for r in answerable),
        },
        "answer": {
            "faithfulness": metrics.mean(_judged(ok, "faithfulness")),
            "relevance": metrics.mean(_judged(ok, "relevance")),
            "correctness": metrics.mean(_judged(answerable, "correctness")),
            "judged": sum(1 for r in ok if r.get("judgement")),
        },
        "evidence": {
            "quotes": quotes,
            "located_rate": (sum(r["quotes_located"] for r in ok) / quotes) if quotes else None,
        },
        "refusal": {
            "correct_refusal_rate": metrics.mean(float(r["refused"]) for r in unanswerable),
            "false_refusal_rate": metrics.mean(float(r["refused"]) for r in answerable),
        },
        "latency_s": {
            "retrieval_p50": p("retrieval", 50),
            "retrieval_p95": p("retrieval", 95),
            "answer_p50": p("answer", 50),
            "answer_p95": p("answer", 95),
        },
        "tokens": {
            "answer_prompt_mean": metrics.mean(r["tokens"]["answer_prompt"] for r in ok),
            "answer_completion_mean": metrics.mean(r["tokens"]["answer_completion"] for r in ok),
            "judge_total": sum(r["tokens"].get("judge_prompt", 0) + r["tokens"].get("judge_completion", 0) for r in ok),
        },
        "by_type": by_type,
    }


def git_state(cwd: Path | None = None) -> dict:
    def git(*args):
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()

    try:
        return {"sha": git("rev-parse", "--short", "HEAD"), "dirty": bool(git("status", "--porcelain"))}
    except (OSError, subprocess.CalledProcessError):
        return {"sha": "unknown", "dirty": None}


def build_report(results: list[dict], meta: dict) -> dict:
    return {"report_version": REPORT_VERSION, "meta": meta, "summary": summarize(results), "items": results}


def default_output_path(results_dir: Path, git: dict, now: datetime | None = None) -> Path:
    """results/<date>-<git sha>[-dirty].json, with -2, -3, ... when that name is taken."""
    now = now or datetime.now(timezone.utc)
    stem = f"{now:%Y-%m-%d}-{git['sha']}{'-dirty' if git.get('dirty') else ''}"
    path, n = results_dir / f"{stem}.json", 2
    while path.exists():
        path, n = results_dir / f"{stem}-{n}.json", n + 1
    return path


def write_report(report: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_report(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def flatten(summary: dict, prefix: str = "") -> dict[str, float | None]:
    """{"retrieval.mrr": 0.8, ...}: the numeric summary metrics, without the per-type breakdown."""
    flat = {}
    for key, value in summary.items():
        if key == "by_type":
            continue
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(flatten(value, f"{name}."))
        elif isinstance(value, (int, float)) or value is None:
            flat[name] = value
    return flat


def lower_is_better(metric: str) -> bool:
    return metric in LOWER_IS_BETTER or metric.startswith(LOWER_IS_BETTER_PREFIXES)


def _tolerance(metric: str, tolerances: dict[str, float]) -> float | None:
    for prefix, tol in tolerances.items():
        if metric == prefix or metric.startswith(prefix):
            return tol
    return None  # not guarded (counts, latency, tokens)


def regressions(baseline: dict, current: dict, tolerances: dict[str, float] = DEFAULT_TOLERANCE) -> list[str]:
    """Quality metrics of `current` that are worse than `baseline` by more than their tolerance."""
    base, cur = flatten(baseline["summary"]), flatten(current["summary"])
    found = []
    for metric, b in base.items():
        tol = _tolerance(metric, tolerances)
        c = cur.get(metric)
        if tol is None or b is None or c is None or metric.endswith((".judged", ".quotes")):
            continue
        worse = (c - b) if lower_is_better(metric) else (b - c)
        if worse > tol:
            found.append(f"{metric}: {b:.3f} -> {c:.3f} (tolerance {tol})")
    return found


def comparable(a: dict, b: dict) -> list[str]:
    """Reasons why two reports measure different things (other dataset, judge or top-k)."""
    reasons = []
    for key in ("dataset_fingerprint", "judge_model", "judge_rubric_version", "top_k"):
        if a["meta"].get(key) != b["meta"].get(key):
            reasons.append(f"{key} differs: {a['meta'].get(key)} vs {b['meta'].get(key)}")
    return reasons


def _fmt(v) -> str:
    if v is None:
        return "-"
    return f"{v:.3f}" if isinstance(v, float) else str(v)


def format_summary(report: dict) -> str:
    meta, flat = report["meta"], flatten(report["summary"])
    lines = [
        f"Eval {meta['timestamp']}  git {meta['git']['sha']}{' (dirty)' if meta['git'].get('dirty') else ''}  "
        f"top_k={meta['top_k']}  search={meta['config'].get('search_mode', 'dense')}  "
        f"threshold={meta['config'].get('score_threshold', 0)}  "
        f"rerank={(meta['config'].get('rerank') or {}).get('model', 'off')}  "
        f"llm={meta['config']['llm_model']}  judge={meta['judge_model'] or 'off'}",
        "",
    ]
    width = max(len(k) for k in flat)
    lines += [f"  {k.ljust(width)}  {_fmt(v)}" for k, v in flat.items()]
    lines.append("")
    lines.append("  by type: " + ", ".join(
        f"{t} n={s['n']} recall={_fmt(s['recall_at_k'])} correct={_fmt(s['correctness'])}"
        for t, s in report["summary"]["by_type"].items()
    ))
    return "\n".join(lines)


def format_comparison(a: dict, b: dict) -> str:
    """Side-by-side table of two reports, with the change and whether it's an improvement."""
    fa, fb = flatten(a["summary"]), flatten(b["summary"])
    width = max(len(k) for k in fa | fb)
    lines = [f"  {'metric'.ljust(width)}  {'A':>9}  {'B':>9}  {'change':>9}"]
    for metric in fa | fb:
        va, vb = fa.get(metric), fb.get(metric)
        change, mark = "", ""
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            delta = vb - va
            change = f"{delta:+.3f}" if isinstance(delta, float) else f"{delta:+d}"
            if delta:
                better = delta < 0 if lower_is_better(metric) else delta > 0
                mark = " better" if better else " worse"
        lines.append(f"  {metric.ljust(width)}  {_fmt(va):>9}  {_fmt(vb):>9}  {change:>9}{mark}")
    warnings = comparable(a, b)
    if warnings:
        lines += ["", "  Not directly comparable:"] + [f"  - {w}" for w in warnings]
    return "\n".join(lines)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
