"""Command line for the evaluation suite.

    uv run python -m rag_application.evaluation run [--top-k N] [--no-judge] [--only ID,ID] [--output FILE]
    uv run python -m rag_application.evaluation compare A.json B.json
    uv run python -m rag_application.evaluation check [REPORT.json]     # regressions against eval/baseline.json
    uv run python -m rag_application.evaluation validate                # golden set consistency, no network

`run` needs Qdrant and a real OPENAI_API_KEY, and costs money: about 0.70 US dollars with the default golden
set and judge, a few cents with --no-judge (see docs/development.md § 7).
"""

import argparse
import logging
import sys
import tempfile
from pathlib import Path

from rag_application.config import (
    BM25_AVG_LEN,
    BM25_B,
    BM25_K1,
    BM25_LANGUAGE,
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    EMBED_DIM,
    EMBED_MODEL,
    EVAL_COLLECTION,
    EVAL_JUDGE_MODEL,
    EVAL_TOP_K,
    HYBRID_PREFETCH,
    LLM_MAX_TOKENS,
    LLM_MODEL,
    LLM_TEMPERATURE,
    QDRANT_URL,
    DEDUP_JACCARD,
    QUANTIZATION_OVERSAMPLING,
    RERANK_CANDIDATES,
    RERANK_MODEL,
    RERANK_THRESHOLD,
    SCORE_THRESHOLD,
    SEARCH_MODE,
    SEARCH_MODES,
)
from rag_application.backend import rerank
from rag_application.backend.sparse import ENCODER_VERSION
from rag_application.evaluation import dataset, report, runner
from rag_application.evaluation.judge import JUDGE_RUBRIC_VERSION


def run_eval(
    *,
    top_k: int = EVAL_TOP_K,
    judge_model: str | None = EVAL_JUDGE_MODEL,
    search_mode: str = SEARCH_MODE,
    score_threshold: float = SCORE_THRESHOLD,
    rerank_model: str = RERANK_MODEL,
    rerank_candidates: int = RERANK_CANDIDATES,
    rerank_threshold: float = RERANK_THRESHOLD,
    only: list[str] | None = None,
    collection: str = EVAL_COLLECTION,
    qdrant_url: str = QDRANT_URL,
    keep_collection: bool = False,
    golden_path: Path = dataset.GOLDEN_SET_PATH,
    corpus_dir: Path = dataset.CORPUS_DIR,
    progress=None,
) -> dict:
    """Index the corpus in a fresh collection, run the golden set, return the report (not written)."""
    corpus = dataset.load_corpus(corpus_dir)
    items = dataset.load_golden_set(golden_path)
    errors = dataset.validate(items, corpus)
    if errors:
        raise ValueError("the golden set is inconsistent:\n" + "\n".join(errors))
    if only:
        unknown = set(only) - {i.id for i in items}
        if unknown:
            raise ValueError(f"unknown item ids: {', '.join(sorted(unknown))}")
        items = [i for i in items if i.id in set(only)]

    options = runner.RunOptions(
        top_k=top_k, judge_model=judge_model, search_mode=search_mode, score_threshold=score_threshold,
        rerank_model=rerank_model, rerank_candidates=rerank_candidates, rerank_threshold=rerank_threshold,
    )
    if options.reranking:
        rerank.check_model(rerank_model)  # before indexing anything: fail fast on a wrong or non-commercial model

    storage = runner.fresh_storage(collection, qdrant_url)
    try:
        with tempfile.TemporaryDirectory(prefix="rag-eval-") as tmp:
            pdfs = dataset.build_pdfs(corpus, Path(tmp))
            corpus_stats = runner.ingest_corpus(storage, pdfs)
            results = runner.run(items, storage, pdfs, options, progress)
    finally:
        if not keep_collection:
            storage.client.delete_collection(collection)
        storage.client.close()

    meta = {
        "timestamp": report.now_iso(),
        "git": report.git_state(dataset.EVAL_DIR.parent),
        "dataset_fingerprint": dataset.fingerprint(golden_path, corpus_dir),
        "subset": sorted(only) if only else None,
        "top_k": top_k,
        "judge_model": judge_model,
        "judge_rubric_version": JUDGE_RUBRIC_VERSION,
        "corpus": corpus_stats,
        "config": {
            "embed_model": EMBED_MODEL,
            "embed_dim": EMBED_DIM,
            "llm_model": LLM_MODEL,
            "llm_temperature": LLM_TEMPERATURE,
            "llm_max_tokens": LLM_MAX_TOKENS,
            "chunk_size": CHUNK_SIZE,
            "chunk_overlap": CHUNK_OVERLAP,
            "search_mode": search_mode,
            "score_threshold": score_threshold,
            "dedup_jaccard": DEDUP_JACCARD,
            "quantization": {"type": "int8", "rescore": True, "oversampling": QUANTIZATION_OVERSAMPLING},
            "hybrid_prefetch": HYBRID_PREFETCH,
            "rerank": (
                {"model": rerank_model, "candidates": rerank_candidates, "threshold": rerank_threshold}
                if options.reranking else None
            ),
            "bm25": {"encoder_version": ENCODER_VERSION, "k1": BM25_K1, "b": BM25_B, "avg_len": BM25_AVG_LEN, "language": BM25_LANGUAGE},
        },
    }
    return report.build_report(results, meta)


def _print_progress(n: int, total: int, result: dict) -> None:
    status = "ERROR " + result["error"] if "error" in result else (
        f"recall={result['recall_at_k']:.2f}" if "recall_at_k" in result else f"refused={result['refused']}"
    )
    print(f"  [{n:>3}/{total}] {result['id']:<8} {status}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m rag_application.evaluation", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="run the golden set and write a report (paid)")
    p_run.add_argument("--top-k", type=int, default=EVAL_TOP_K)
    p_run.add_argument("--no-judge", action="store_true", help="skip the LLM-as-judge scores (cheaper)")
    p_run.add_argument("--search-mode", choices=SEARCH_MODES, default=SEARCH_MODE, help="default: %(default)s (RAG_SEARCH_MODE)")
    p_run.add_argument(
        "--score-threshold", type=float, default=SCORE_THRESHOLD, help="minimum cosine similarity; 0 = off (default: %(default)s)"
    )
    p_run.add_argument(
        "--rerank-model", default=RERANK_MODEL, help="cross-encoder, or 'none' for no reranking (default: %(default)s)"
    )
    p_run.add_argument("--rerank-candidates", type=int, default=RERANK_CANDIDATES, help="default: %(default)s")
    p_run.add_argument(
        "--rerank-threshold", type=float, default=RERANK_THRESHOLD, help="minimum relevance 0-1; 0 = off (default: %(default)s)"
    )
    p_run.add_argument("--judge-model", default=EVAL_JUDGE_MODEL)
    p_run.add_argument("--only", help="comma-separated item ids, e.g. msa-01,hx-02")
    p_run.add_argument("--collection", default=EVAL_COLLECTION)
    p_run.add_argument("--keep-collection", action="store_true", help="don't delete the eval collection afterwards")
    p_run.add_argument("--output", type=Path, help="report path (default: eval/results/<date>-<git sha>.json)")

    p_cmp = sub.add_parser("compare", help="compare two reports")
    p_cmp.add_argument("a", type=Path)
    p_cmp.add_argument("b", type=Path)

    p_chk = sub.add_parser("check", help="fail if a report regresses against the baseline")
    p_chk.add_argument("report", type=Path, nargs="?", help="default: the newest file in eval/results/")
    p_chk.add_argument("--baseline", type=Path, default=dataset.BASELINE_PATH)

    sub.add_parser("validate", help="check the golden set against the corpus (no network)")

    args = parser.parse_args(argv)
    for name in ("httpx", "httpx2"):  # one INFO line per HTTP request otherwise (httpx2: the OpenAI SDK)
        logging.getLogger(name).setLevel(logging.WARNING)

    if args.command == "validate":
        corpus, items = dataset.load_corpus(), dataset.load_golden_set()
        errors = dataset.validate(items, corpus)
        with tempfile.TemporaryDirectory() as tmp:
            dataset.build_pdfs(corpus, Path(tmp))  # raises if a page doesn't fit
        print("\n".join(errors) if errors else f"OK: {len(items)} items, {len(corpus)} documents")
        return 1 if errors else 0

    if args.command == "compare":
        print(report.format_comparison(report.load_report(args.a), report.load_report(args.b)))
        return 0

    if args.command == "check":
        path = args.report or max(dataset.RESULTS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, default=None)
        if path is None:
            print("no report to check: run the evaluation first", file=sys.stderr)
            return 2
        base, cur = report.load_report(args.baseline), report.load_report(path)
        for w in report.comparable(base, cur):
            print(f"warning: {w}", file=sys.stderr)
        found = report.regressions(base, cur)
        print("\n".join(["Regressions:"] + found) if found else f"No regression in {path.name}")
        return 1 if found else 0

    only = [s.strip() for s in args.only.split(",")] if args.only else None
    rep = run_eval(
        top_k=args.top_k,
        judge_model=None if args.no_judge else args.judge_model,
        search_mode=args.search_mode,
        score_threshold=args.score_threshold,
        rerank_model=args.rerank_model,
        rerank_candidates=args.rerank_candidates,
        rerank_threshold=args.rerank_threshold,
        only=only,
        collection=args.collection,
        keep_collection=args.keep_collection,
        progress=_print_progress,
    )
    path = report.write_report(rep, args.output or report.default_output_path(dataset.RESULTS_DIR, rep["meta"]["git"]))
    print(report.format_summary(rep))
    print(f"\nReport: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
