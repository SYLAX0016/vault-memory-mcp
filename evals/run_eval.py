"""Deterministic offline retrieval benchmark for vault-memory-mcp."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from vault_memory_mcp.consolidation import MemoryStore
from vault_memory_mcp.index import STOPWORDS
from vault_memory_mcp.vault import iter_vault_note_files

EVALS_DIR = Path(__file__).resolve().parent
DEFAULT_VAULT_DIR = EVALS_DIR / "sample_vault"
DEFAULT_QUERIES_PATH = EVALS_DIR / "queries.jsonl"

BUCKETS: tuple[str, ...] = (
    "exact_technical",
    "stale_superseded",
    "paraphrase_hard",
    "ranking_disambiguation",
)

THRESHOLDS = {
    "stale_leak_rate_pct_eq": 0.0,
    "exact_technical_recall_at_3_min": 0.90,
    "stale_superseded_recall_at_3_min": 0.90,
    "global_recall_at_3_min": 0.65,
    "token_reduction_pct_min": 85.0,
    "p95_latency_ms_max": 50.0,
    "total_runtime_s_max": 5.0,
}

_WORD_RE = re.compile(r"\w+", flags=re.UNICODE)
_FRONTMATTER_ID_RE = re.compile(r"^id:\s*([^\s#]+)", flags=re.MULTILINE)
_FRONTMATTER_ARCHIVED_RE = re.compile(
    r"""^status:\s*["']?archived["']?\s*$""", flags=re.MULTILINE
)


def _extract_frontmatter(raw_text: str) -> str:
    """Return the YAML frontmatter block if present, otherwise an empty string."""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.startswith("---\n"):
        return ""
    rest = normalized[4:]
    closing_idx = rest.find("\n---\n")
    if closing_idx != -1:
        return rest[:closing_idx]
    if rest.endswith("\n---"):
        return rest[:-4]
    return ""


def _load_raw_corpus(vault_root: Path) -> list[tuple[str, str, str, bool]]:
    """Load (note_id, raw_text, lowered_text, is_archived) once for non-MCP baselines."""
    corpus: list[tuple[str, str, str, bool]] = []
    for path in sorted(iter_vault_note_files(vault_root)):
        raw_text = path.read_text(encoding="utf-8")
        frontmatter = _extract_frontmatter(raw_text)
        match = _FRONTMATTER_ID_RE.search(frontmatter or raw_text[:1024])
        note_id = match.group(1) if match else path.stem
        is_archived = bool(frontmatter and _FRONTMATTER_ARCHIVED_RE.search(frontmatter))
        corpus.append((note_id, raw_text, raw_text.lower(), is_archived))
    return corpus


def load_queries(queries_path: Path) -> list[dict[str, Any]]:
    """Load evaluation queries from a JSONL file."""
    queries: list[dict[str, Any]] = []
    for raw_line in queries_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line:
            queries.append(json.loads(line))
    return queries


def compute_recall_at_k(returned_ids: list[str], expected_ids: list[str], k: int = 3) -> float:
    """Compute fraction of expected_ids present in the top-k returned_ids."""
    if not expected_ids:
        return 1.0
    top_k = set(returned_ids[:k])
    hits = sum(1 for eid in expected_ids if eid in top_k)
    return hits / len(expected_ids)


def compute_mrr(returned_ids: list[str], expected_ids: list[str]) -> float:
    """Compute Mean Reciprocal Rank for a single query."""
    expected_set = set(expected_ids)
    for rank, nid in enumerate(returned_ids, start=1):
        if nid in expected_set:
            return 1.0 / rank
    return 0.0


def has_stale_leak(returned_ids: list[str], stale_ids: list[str]) -> bool:
    """Return True if any known stale/superseded note ID appears in returned_ids."""
    if not stale_ids:
        return False
    stale_set = set(stale_ids)
    return any(nid in stale_set for nid in returned_ids)


def percentile_95(samples_ms: list[float]) -> float:
    """Compute the 95th percentile latency in milliseconds."""
    if not samples_ms:
        return 0.0
    ordered = sorted(samples_ms)
    idx = min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[idx]


def _extract_grep_tokens(query: str) -> list[str]:
    """Extract lowercase non-stopword tokens for naive grep matching."""
    tokens = [tok.lower() for tok in _WORD_RE.findall(query) if any(c.isalnum() for c in tok)]
    non_stop = [tok for tok in tokens if tok not in STOPWORDS]
    return non_stop if non_stop else tokens


def _summarize_records(
    records: list[dict[str, Any]],
    *,
    baseline_chars: int,
) -> dict[str, Any]:
    """Aggregate query-level evaluation records into summary metrics."""
    count = len(records)
    if count == 0:
        return {
            "count": 0,
            "recall_at_3": 0.0,
            "mrr": 0.0,
            "stale_leak_rate_pct": 0.0,
            "token_reduction_pct": 0.0,
            "p95_latency_ms": 0.0,
            "avg_tokens": 0.0,
        }

    avg_recall = sum(r["recall_at_3"] for r in records) / count
    avg_mrr = sum(r["mrr"] for r in records) / count
    stale_pct = (sum(1 for r in records if r["stale_leak"]) / count) * 100.0
    avg_chars = sum(r["response_chars"] for r in records) / count
    avg_tokens = avg_chars / 4.0
    baseline_tokens = baseline_chars / 4.0 if baseline_chars > 0 else 1.0
    token_reduction = (1.0 - (avg_tokens / baseline_tokens)) * 100.0
    p95_ms = percentile_95([r["latency_ms"] for r in records])

    return {
        "count": count,
        "recall_at_3": round(avg_recall, 4),
        "mrr": round(avg_mrr, 4),
        "stale_leak_rate_pct": round(stale_pct, 2),
        "token_reduction_pct": round(token_reduction, 2),
        "p95_latency_ms": round(p95_ms, 3),
        "avg_tokens": round(avg_tokens, 1),
    }


def _eval_full_context_dump(
    corpus: list[tuple[str, str, str, bool]],
    queries: list[dict[str, Any]],
) -> tuple[dict[str, Any], int]:
    """Evaluate dumping every Markdown file in the vault into context."""
    raw_texts = [raw_text for _, raw_text, _, _ in corpus]
    baseline_chars = len("\n\n".join(raw_texts))
    all_ids = [nid for nid, _, _, _ in corpus]

    records: list[dict[str, Any]] = []
    for q in queries:
        t0 = time.perf_counter()
        dumped_context = "\n\n".join(raw_texts)
        total_chars = len(dumped_context)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        records.append(
            {
                "id": q["id"],
                "bucket": q["bucket"],
                "recall_at_3": compute_recall_at_k(all_ids, q["expected_ids"], k=len(all_ids)),
                "mrr": compute_mrr(all_ids, q["expected_ids"]),
                "stale_leak": has_stale_leak(all_ids, q["stale_ids"]),
                "response_chars": total_chars,
                "latency_ms": elapsed_ms,
            }
        )

    return _summarize_records(records, baseline_chars=baseline_chars), baseline_chars


def _eval_grep_baseline(
    corpus: list[tuple[str, str, str, bool]],
    queries: list[dict[str, Any]],
    *,
    baseline_chars: int,
    exclude_archived: bool,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Evaluate keyword grep returning top-3 raw Markdown files."""
    records: list[dict[str, Any]] = []
    for q in queries:
        t0 = time.perf_counter()
        tokens = _extract_grep_tokens(q["query"])
        scored: list[tuple[int, int, str, str]] = []
        if tokens:
            pattern = re.compile(r"\b(?:" + "|".join(re.escape(tok) for tok in tokens) + r")\b")
            for nid, raw_text, lowered, is_archived in corpus:
                if exclude_archived and is_archived:
                    continue
                matches = pattern.findall(lowered)
                if matches:
                    scored.append((len(set(matches)), len(matches), nid, raw_text))

        scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
        top_matches = scored[:3]
        returned_ids = [item[2] for item in top_matches]
        response_chars = sum(len(item[3]) for item in top_matches)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        records.append(
            {
                "id": q["id"],
                "bucket": q["bucket"],
                "recall_at_3": compute_recall_at_k(returned_ids, q["expected_ids"], k=3),
                "mrr": compute_mrr(returned_ids, q["expected_ids"]),
                "stale_leak": has_stale_leak(returned_ids, q["stale_ids"]),
                "response_chars": response_chars,
                "latency_ms": elapsed_ms,
            }
        )

    global_summary = _summarize_records(records, baseline_chars=baseline_chars)
    by_bucket: dict[str, dict[str, Any]] = {}
    for bucket in BUCKETS:
        bucket_records = [r for r in records if r["bucket"] == bucket]
        by_bucket[bucket] = _summarize_records(bucket_records, baseline_chars=baseline_chars)
    return global_summary, by_bucket


def _eval_vault_memory_mcp(
    vault_root: Path,
    queries: list[dict[str, Any]],
    *,
    baseline_chars: int,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Evaluate MemoryStore.search() (includes incremental sync()) using an isolated temp DB."""
    records: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="vault_eval_") as tmp_dir:
        db_path = Path(tmp_dir) / "eval_index.sqlite3"
        with MemoryStore(vault_root, db_path=db_path) as store:
            store.reindex()
            for q in queries:
                t0 = time.perf_counter()
                payload = store.search(
                    q["query"], status="active", limit=3, snippet_chars=240
                )
                serialized = json.dumps(payload, ensure_ascii=False)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0

                returned_ids = [item["id"] for item in payload["results"]]
                records.append(
                    {
                        "id": q["id"],
                        "bucket": q["bucket"],
                        "recall_at_3": compute_recall_at_k(returned_ids, q["expected_ids"], k=3),
                        "mrr": compute_mrr(returned_ids, q["expected_ids"]),
                        "stale_leak": has_stale_leak(returned_ids, q["stale_ids"]),
                        "response_chars": len(serialized),
                        "latency_ms": elapsed_ms,
                    }
                )

    global_summary = _summarize_records(records, baseline_chars=baseline_chars)
    by_bucket: dict[str, dict[str, Any]] = {}
    for bucket in BUCKETS:
        bucket_records = [r for r in records if r["bucket"] == bucket]
        by_bucket[bucket] = _summarize_records(bucket_records, baseline_chars=baseline_chars)
    return global_summary, by_bucket


def run_benchmark(vault_root: Path, queries_path: Path) -> dict[str, Any]:
    """Execute the full benchmark suite across all four retrieval methods."""
    t_start = time.perf_counter()
    queries = load_queries(queries_path)
    corpus = _load_raw_corpus(vault_root)

    full_dump_summary, baseline_chars = _eval_full_context_dump(corpus, queries)
    naive_grep_summary, _ = _eval_grep_baseline(
        corpus, queries, baseline_chars=baseline_chars, exclude_archived=False
    )
    grep_active_summary, grep_active_by_bucket = _eval_grep_baseline(
        corpus, queries, baseline_chars=baseline_chars, exclude_archived=True
    )
    mcp_global, mcp_by_bucket = _eval_vault_memory_mcp(
        vault_root, queries, baseline_chars=baseline_chars
    )

    total_runtime_s = round(time.perf_counter() - t_start, 3)

    return {
        "vault_root": str(vault_root),
        "queries_count": len(queries),
        "baseline_chars": baseline_chars,
        "baseline_tokens": round(baseline_chars / 4.0, 1),
        "total_runtime_s": total_runtime_s,
        "methods": {
            "Full-Context Dump": full_dump_summary,
            "Naive Grep": naive_grep_summary,
            "Grep (active only)": grep_active_summary,
            "Vault Memory MCP": mcp_global,
        },
        "grep_active_by_bucket": grep_active_by_bucket,
        "vault_memory_mcp_by_bucket": mcp_by_bucket,
    }


def check_thresholds(report: dict[str, Any]) -> list[str]:
    """Verify benchmark results against release thresholds; return failure messages."""
    failures: list[str] = []
    mcp_global = report["methods"]["Vault Memory MCP"]
    by_bucket = report["vault_memory_mcp_by_bucket"]

    if mcp_global["stale_leak_rate_pct"] != THRESHOLDS["stale_leak_rate_pct_eq"]:
        failures.append(
            f"Stale-Leak Rate {mcp_global['stale_leak_rate_pct']}% != 0.0%"
        )
    exact_r3 = by_bucket["exact_technical"]["recall_at_3"]
    if exact_r3 < THRESHOLDS["exact_technical_recall_at_3_min"]:
        failures.append(
            f"exact_technical Recall@3 {exact_r3:.4f} < {THRESHOLDS['exact_technical_recall_at_3_min']}"
        )
    stale_r3 = by_bucket["stale_superseded"]["recall_at_3"]
    if stale_r3 < THRESHOLDS["stale_superseded_recall_at_3_min"]:
        failures.append(
            f"stale_superseded Recall@3 {stale_r3:.4f} < "
            f"{THRESHOLDS['stale_superseded_recall_at_3_min']}"
        )
    if mcp_global["recall_at_3"] < THRESHOLDS["global_recall_at_3_min"]:
        failures.append(
            f"Global Recall@3 {mcp_global['recall_at_3']:.4f} < "
            f"{THRESHOLDS['global_recall_at_3_min']}"
        )
    if mcp_global["token_reduction_pct"] < THRESHOLDS["token_reduction_pct_min"]:
        failures.append(
            f"Token Reduction {mcp_global['token_reduction_pct']:.2f}% < "
            f"{THRESHOLDS['token_reduction_pct_min']}%"
        )
    if mcp_global["p95_latency_ms"] >= THRESHOLDS["p95_latency_ms_max"]:
        failures.append(
            f"P95 Latency {mcp_global['p95_latency_ms']:.3f} ms >= "
            f"{THRESHOLDS['p95_latency_ms_max']} ms"
        )
    if report["total_runtime_s"] >= THRESHOLDS["total_runtime_s_max"]:
        failures.append(
            f"Total runtime {report['total_runtime_s']:.3f}s >= "
            f"{THRESHOLDS['total_runtime_s_max']}s"
        )
    return failures


def format_markdown_report(report: dict[str, Any]) -> str:
    """Format benchmark metrics into clean Markdown tables."""
    lines: list[str] = []
    lines.append("## Global Comparison")
    lines.append("")
    lines.append(
        "| Method | Recall@3 | MRR | Stale-Leak Rate (%) | Token Reduction (%) | P95 Latency (ms) |"
    )
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
    for method_name in (
        "Full-Context Dump",
        "Naive Grep",
        "Grep (active only)",
        "Vault Memory MCP",
    ):
        m = report["methods"][method_name]
        lines.append(
            f"| {method_name} | {m['recall_at_3']:.3f} | {m['mrr']:.3f} | "
            f"{m['stale_leak_rate_pct']:.1f}% | {m['token_reduction_pct']:.1f}% | "
            f"{m['p95_latency_ms']:.2f} |"
        )

    lines.append("")
    lines.append("## Vault Memory MCP — Per-Bucket Breakdown")
    lines.append("")
    lines.append(
        "| Bucket | Queries | Recall@3 | MRR | Stale-Leak Rate (%) | "
        "Token Reduction (%) | P95 Latency (ms) |"
    )
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for bucket in BUCKETS:
        b = report["vault_memory_mcp_by_bucket"][bucket]
        lines.append(
            f"| {bucket} | {b['count']} | {b['recall_at_3']:.3f} | {b['mrr']:.3f} | "
            f"{b['stale_leak_rate_pct']:.1f}% | {b['token_reduction_pct']:.1f}% | "
            f"{b['p95_latency_ms']:.2f} |"
        )

    lines.append("")
    lines.append("## Grep (active only) — Per-Bucket Breakdown")
    lines.append("")
    lines.append(
        "| Bucket | Queries | Recall@3 | MRR | Stale-Leak Rate (%) | "
        "Token Reduction (%) | P95 Latency (ms) |"
    )
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for bucket in BUCKETS:
        b = report["grep_active_by_bucket"][bucket]
        lines.append(
            f"| {bucket} | {b['count']} | {b['recall_at_3']:.3f} | {b['mrr']:.3f} | "
            f"{b['stale_leak_rate_pct']:.1f}% | {b['token_reduction_pct']:.1f}% | "
            f"{b['p95_latency_ms']:.2f} |"
        )

    lines.append("")
    lines.append(
        f"Queries: {report['queries_count']} | "
        f"Baseline full-dump tokens/query: {report['baseline_tokens']:.1f} | "
        f"Total runtime: {report['total_runtime_s']:.3f}s"
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for the evaluation runner."""
    parser = argparse.ArgumentParser(
        description="Run deterministic retrieval benchmark for vault-memory-mcp."
    )
    parser.add_argument(
        "--vault",
        type=Path,
        default=DEFAULT_VAULT_DIR,
        help="Path to the evaluation Markdown vault.",
    )
    parser.add_argument(
        "--queries",
        type=Path,
        default=DEFAULT_QUERIES_PATH,
        help="Path to the evaluation queries JSONL file.",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write full JSON benchmark results.",
    )
    parser.add_argument(
        "--assert-thresholds",
        action="store_true",
        help="Exit non-zero if any release threshold is not met.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run benchmark, print Markdown tables, and optionally assert thresholds."""
    args = build_parser().parse_args(argv)
    report = run_benchmark(args.vault.resolve(), args.queries.resolve())
    print(format_markdown_report(report))

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.assert_thresholds:
        failures = check_thresholds(report)
        if failures:
            print("\nThreshold assertion failed:", file=sys.stderr)
            for item in failures:
                print(f"- {item}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
