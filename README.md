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

Measured offline on the included 40-note vault (`evals/sample_vault`) and 30-query suite (`evals/queries.jsonl`) via `python evals/run_eval.py --assert-thresholds`:

### Global Comparison

| Method | Recall@3 | MRR | Stale-Leak Rate (%) | Token Reduction (%) | P95 Latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full-Context Dump | 1.000 | 0.078 | 33.3% | 0.0% | 0.02 |
| Naive Grep | 0.867 | 0.700 | 33.3% | 93.6% | 86.59 |
| Vault Memory MCP | 0.867 | 0.867 | 0.0% | 96.8% | 6.81 |

### Vault Memory MCP — Per-Bucket Breakdown

| Bucket | Queries | Recall@3 | MRR | Stale-Leak Rate (%) | Token Reduction (%) | P95 Latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| exact_technical | 10 | 1.000 | 1.000 | 0.0% | 97.9% | 6.59 |
| stale_superseded | 10 | 1.000 | 1.000 | 0.0% | 96.2% | 28.77 |
| paraphrase_hard | 10 | 0.600 | 0.600 | 0.0% | 96.3% | 6.81 |

```text
Queries: 30 | Baseline full-dump tokens/query: 8337.2 | Total runtime: 1.449s
```

> **Engineering note on `paraphrase_hard` (`0.600` Recall@3 / MRR):** `vault-memory-mcp` intentionally uses pure SQLite FTS5 (Porter stemming + weighted BM25 across `title`, `tags`, `aliases`, and `body`) with zero external model or daemon dependencies. On exact technical identifiers and superseded-decision filtering it achieves `1.000` Recall@3 and `0.0%` stale leaks at `96.8%` token reduction and sub-10ms P95 latency, while purely paraphrased queries that share few lexical stems with target notes (e.g., `"servers disagreeing about the current wall time"` -> `NTP` / `clock_skew`) trade semantic recall for zero-setup determinism.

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
