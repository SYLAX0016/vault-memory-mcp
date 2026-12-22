# vault-memory-mcp

Local-first, Obsidian-compatible persistent memory MCP server backed by plain Markdown files, YAML frontmatter, `[[wikilinks]]`, and a rebuildable SQLite FTS5 index.

![vault-memory-mcp demo](assets/demo.gif)

## Why It Exists

Most agent memory layers force a bad trade-off between an opaque vector database you cannot inspect or an ever-growing Markdown dump that wastes context tokens and surfaces superseded decisions. `vault-memory-mcp` keeps Markdown files as the single source of truth while giving coding agents fast, bounded, concurrency-safe retrieval and writes:

- **Obsidian-compatible source of truth**: Notes live as human-readable `.md` files under `projects/`, `decisions/`, `preferences/`, and `logs/` with YAML frontmatter and `[[wikilinks]]`. The SQLite FTS5 index (`.vault_memory_index.sqlite3`) is a disposable, incrementally synced cache.
- **Progressive disclosure token control**: `memory_search` returns compact BM25-ranked metadata and bounded snippets (`snippet_chars=240`) from active notes only; `memory_read` loads full bodies on demand with `max_chars` truncation plus outgoing links and backlinks.
- **Pre-write duplicate guard**: `memory_upsert` scores active notes before touching disk and rejects near-duplicates with `ERR_POTENTIAL_DUPLICATE` and the top-3 matching candidates (overrideable with `force_new=True`).
- **Optimistic locking for manual edits**: `memory_upsert` and `memory_archive` support `expected_sha256` compare-and-swap (CAS) checks and atomic temp-file writes (`fsync` + `os.replace`) so agent updates never silently overwrite edits made in Obsidian.
- **Safe archival instead of deletion**: `memory_archive` marks superseded notes `status: archived` with `archived_at` and `archive_reason`, preserving the Markdown file on disk while excluding stale guidance from default active searches.

## Benchmark

Measured offline on the included 40-note vault (`evals/sample_vault`) and 40-query suite (`evals/queries.jsonl`, keeping the original 30 queries plus 10 `ranking_disambiguation` queries fixed prior to measurement) via 5 consecutive runs of `python evals/run_eval.py --assert-thresholds` (all 5/5 passed). MCP latency is measured end-to-end with `store.search()`, including incremental `sync()` (which updates `last_sync_at` on every sync). P95 Latency columns report **median (min–max)** across the 5 runs rather than a single selected run.

### Global Comparison (5 runs)

| Method | Recall@3 | MRR | Stale-Leak Rate (%) | Token Reduction (%) | P95 Latency median (min–max ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full-Context Dump | 1.000 | 0.068 | 25.0% | 0.0% | 0.02 (0.01–0.03) |
| Naive Grep | 0.900 | 0.750 | 25.0% | 93.3% | 5.79 (3.79–7.50) |
| Grep (active only) | 0.900 | 0.887 | 0.0% | 93.4% | 3.13 (2.48–5.57) |
| Vault Memory MCP | 0.900 | 0.900 | 0.0% | 96.6% | 12.99 (8.58–19.46) |

### Vault Memory MCP — Per-Bucket Breakdown (5 runs)

| Bucket | Queries | Recall@3 | MRR | Stale-Leak Rate (%) | Token Reduction (%) | P95 Latency median (min–max ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| exact_technical | 10 | 1.000 | 1.000 | 0.0% | 97.8% | 14.66 (8.10–23.89) |
| stale_superseded | 10 | 1.000 | 1.000 | 0.0% | 96.1% | 10.94 (7.95–47.70) |
| paraphrase_hard | 10 | 0.600 | 0.600 | 0.0% | 96.3% | 13.46 (8.58–19.45) |
| ranking_disambiguation | 10 | 1.000 | 1.000 | 0.0% | 96.0% | 11.64 (8.06–41.12) |

### Grep (active only) — Per-Bucket Breakdown (5 runs)

| Bucket | Queries | Recall@3 | MRR | Stale-Leak Rate (%) | Token Reduction (%) | P95 Latency median (min–max ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| exact_technical | 10 | 1.000 | 1.000 | 0.0% | 95.9% | 6.25 (2.45–47.01) |
| stale_superseded | 10 | 1.000 | 1.000 | 0.0% | 92.4% | 2.85 (2.09–4.35) |
| paraphrase_hard | 10 | 0.600 | 0.600 | 0.0% | 93.0% | 3.65 (3.13–6.32) |
| ranking_disambiguation | 10 | 1.000 | 0.950 | 0.0% | 92.4% | 8.10 (1.81–251.47) |

```text
Queries: 40 | Baseline full-dump tokens/query: 8337.2 | Total runtime median: 0.839s (range: 0.740–2.103s) | Passed: 5/5
```

> **Honest benchmark notes:** Against `Grep (active only)` on this 40-note vault, `Vault Memory MCP` **ties on Recall@3 (`0.900` vs `0.900`) and Stale-Leak Rate (`0.0%`), has only a minimal edge in MRR (`0.900` vs `0.887`; `1.000` vs `0.950` on `ranking_disambiguation`), and has worse P95 latency (`12.99 ms`, range `8.58–19.46 ms`, vs `3.13 ms`, range `2.48–5.57 ms`)** because every `store.search()` runs an incremental `os.scandir()` `sync()` and updates `last_sync_at` while the grep baselines scan an in-memory corpus. Its clearest advantage over active-only grep here is higher token reduction (`96.6%` vs `93.4%`) via bounded 240-char snippets instead of full raw files, alongside write safety (`expected_sha256` CAS, duplicate guard, locking). Updating `last_sync_at` on every sync was kept because micro-benchmarking measured only `0.124 ms` median (`0.392 ms` P95) overhead. Purely paraphrased queries (`paraphrase_hard`: `0.600` Recall@3 / MRR) remain the main limitation of dependency-free lexical matching, and Windows NTFS/scheduler stalls can still produce occasional multi-hundred-millisecond outliers (as seen in the `Grep (active only)` `ranking_disambiguation` max of `251.47 ms`).

## Quickstart

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
vault-memory-mcp --vault /path/to/your-vault reindex
vault-memory-mcp --vault /path/to/your-vault mcp-serve
```

## MCP Tools

All six tools return structured JSON payloads and surface domain/validation errors cleanly as `{"error": {"code": ..., "message": ..., "details": ...}}` without leaking stack traces or host filesystem paths.

| Tool | Purpose | Key Parameters |
| --- | --- | --- |
| `memory_search` | Ranked BM25 search with progressive-disclosure snippets (English + Spanish stopwords) | `query`, `note_type`, `tags`, `status="active"`, `limit=5`, `snippet_chars=240` |
| `memory_list` | List notes ordered by `updated_at` descending with optional filters | `note_type`, `tags`, `status="active"`, `limit=10`, `snippet_chars=240` |
| `memory_read` | Read note content, SHA-256, and wikilink graph neighbors | `note_id`, `include_links=True`, `max_chars=4000` |
| `memory_upsert` | Atomic create/update with per-note locking, duplicate guard, frontmatter preservation, and CAS SHA-256 | `note_id`, `title`, `note_type`, `content`, `tags`, `aliases`, `links`, `expected_sha256`, `force_new=False`, `reactivate=False` |
| `memory_archive` | Mark a superseded note `archived` while preserving the file | `note_id`, `reason`, `expected_sha256` |
| `memory_stats` | Active/archived counts, per-type breakdown, DB size, sync time | *(none)* |

### STDIO MCP Client Configuration

Add `vault-memory-mcp` to your MCP host configuration (e.g. Claude Desktop, Cursor, or Antigravity):

```json
{
  "mcpServers": {
    "vault-memory": {
      "command": "vault-memory-mcp",
      "args": ["mcp-serve", "--vault", "/path/to/your-vault"]
    }
  }
}
```

Or invoke directly via Python module without adding the console script to `PATH`:

```json
{
  "mcpServers": {
    "vault-memory": {
      "command": "python",
      "args": ["-m", "vault_memory_mcp.cli", "mcp-serve", "--vault", "/path/to/your-vault"]
    }
  }
}
```

## Roadmap

- **v0.2.0**: Optional hybrid local embeddings + RRF re-ranking alongside FTS5 BM25, benchmarked directly on the same `evals/run_eval.py` harness to measure `paraphrase_hard` gains against latency and footprint budgets.

## License

[MIT](LICENSE)
