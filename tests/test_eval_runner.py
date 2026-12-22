"""Tests for the sample vault dataset, evaluation runner, and threshold checks."""

from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from evals.run_eval import (
    BUCKETS,
    DEFAULT_QUERIES_PATH,
    DEFAULT_VAULT_DIR,
    check_thresholds,
    load_queries,
    main,
    run_benchmark,
)
from vault_memory_mcp.vault import iter_vault_note_files, load_note_file

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_sample_vault_dataset_integrity() -> None:
    """Verify exact note counts, status distribution, and frontmatter validity."""
    note_files = iter_vault_note_files(DEFAULT_VAULT_DIR)
    assert len(note_files) == 40

    type_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    note_ids: set[str] = set()

    for path in note_files:
        record = load_note_file(DEFAULT_VAULT_DIR, path)
        assert path.stem == record.id
        assert record.id not in note_ids
        note_ids.add(record.id)
        type_counts[record.note_type] += 1
        status_counts[record.status] += 1
        if record.status == "archived":
            assert record.archived_at is not None
            assert record.archive_reason

    assert type_counts == {
        "decision": 20,
        "project": 8,
        "preference": 6,
        "log": 6,
    }
    assert status_counts == {"active": 30, "archived": 10}


def test_queries_jsonl_integrity() -> None:
    """Verify 40 queries across 4 buckets with valid note ID references."""
    note_ids = {
        load_note_file(DEFAULT_VAULT_DIR, path).id
        for path in iter_vault_note_files(DEFAULT_VAULT_DIR)
    }
    queries = load_queries(DEFAULT_QUERIES_PATH)
    assert len(queries) == 40

    bucket_counts = Counter(q["bucket"] for q in queries)
    assert dict(bucket_counts) == {bucket: 10 for bucket in BUCKETS}

    seen_qids: set[str] = set()
    for q in queries:
        assert q["id"] not in seen_qids
        seen_qids.add(q["id"])
        assert isinstance(q["query"], str) and q["query"].strip()
        assert q["expected_ids"]
        for nid in q["expected_ids"] + q["stale_ids"]:
            assert nid in note_ids


def test_run_benchmark_and_thresholds_pass(tmp_path: Path) -> None:
    """Verify benchmark metrics pass all thresholds and leave no stray SQLite files."""
    json_out = tmp_path / "eval_report.json"
    exit_code = main(["--assert-thresholds", "--json-out", str(json_out)])
    assert exit_code == 0
    assert json_out.is_file()

    report = json.loads(json_out.read_text(encoding="utf-8"))
    assert report["queries_count"] == 40
    assert check_thresholds(report) == []

    mcp = report["methods"]["Vault Memory MCP"]
    assert mcp["stale_leak_rate_pct"] == 0.0
    assert mcp["recall_at_3"] >= 0.65
    assert mcp["token_reduction_pct"] >= 85.0
    assert mcp["p95_latency_ms"] < 50.0
    assert report["total_runtime_s"] < 5.0

    naive = report["methods"]["Naive Grep"]
    assert naive["stale_leak_rate_pct"] > 0.0

    grep_active = report["methods"]["Grep (active only)"]
    assert grep_active["stale_leak_rate_pct"] == 0.0
    assert set(report["grep_active_by_bucket"].keys()) == set(BUCKETS)
    assert set(report["vault_memory_mcp_by_bucket"].keys()) == set(BUCKETS)

    stray_dbs = list((REPO_ROOT / "evals").rglob("*.sqlite3")) + list(
        (REPO_ROOT / "evals").rglob("*.db")
    )
    assert stray_dbs == []


def test_check_thresholds_detects_violations() -> None:
    """Verify check_thresholds reports failures when metrics regress."""
    report = run_benchmark(DEFAULT_VAULT_DIR, DEFAULT_QUERIES_PATH)
    report["methods"]["Vault Memory MCP"]["stale_leak_rate_pct"] = 5.0
    failures = check_thresholds(report)
    assert any("Stale-Leak Rate" in msg for msg in failures)


def test_run_eval_script_cli_subprocess() -> None:
    """Verify running evals/run_eval.py directly as a script succeeds."""
    script_path = REPO_ROOT / "evals" / "run_eval.py"
    proc = subprocess.run(
        [sys.executable, str(script_path), "--assert-thresholds"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "## Global Comparison" in proc.stdout
    assert "Vault Memory MCP" in proc.stdout
