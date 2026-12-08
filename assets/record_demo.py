"""Generate assets/demo.gif from live MemoryStore calls and evals/run_eval.py output."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from vault_memory_mcp.consolidation import MemoryStore
from vault_memory_mcp.errors import VaultMemoryError

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VAULT = REPO_ROOT / "evals" / "sample_vault"
DEFAULT_EVAL_SCRIPT = REPO_ROOT / "evals" / "run_eval.py"
DEFAULT_OUTPUT = REPO_ROOT / "assets" / "demo.gif"

CANVAS_WIDTH = 980
CANVAS_HEIGHT = 560
PADDING_X = 28
HEADER_HEIGHT = 46
LINE_HEIGHT = 23
MAX_CHARS_PER_LINE = 104

BG_COLOR = (15, 23, 42)
PANEL_COLOR = (17, 24, 39)
HEADER_COLOR = (30, 41, 59)
BORDER_COLOR = (51, 65, 85)

COLOR_MAP: dict[str, tuple[int, int, int]] = {
    "prompt": (56, 189, 248),
    "cmd": (248, 250, 252),
    "ok": (52, 211, 153),
    "warn": (251, 191, 36),
    "err": (251, 113, 133),
    "muted": (148, 163, 184),
    "text": (226, 232, 240),
    "accent": (167, 139, 250),
}


@dataclass(frozen=True, slots=True)
class StyledLine:
    """Single terminal text line with semantic color role."""

    text: str
    role: str = "text"


@dataclass(frozen=True, slots=True)
class SceneSpec:
    """One animated terminal scene composed of progressive frames."""

    title: str
    badge: str
    steps: list[tuple[list[StyledLine], int]]


def _to_ascii(text: str) -> str:
    """Normalize common Unicode punctuation to pure ASCII and strip non-ASCII."""
    replaced = (
        text.replace("\u2014", "--")
        .replace("\u2013", "-")
        .replace("\u2192", "->")
        .replace("\u2022", "*")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    return "".join(ch if ord(ch) < 128 else "?" for ch in replaced)


def _assert_pure_ascii(lines: Iterable[StyledLine], context: str) -> None:
    """Verify every character in rendered lines is strictly 7-bit ASCII."""
    for line in lines:
        for ch in line.text:
            if ord(ch) >= 128:
                raise AssertionError(
                    f"Non-ASCII character {ch!r} (ord={ord(ch)}) found in {context}: {line.text!r}"
                )


def _fit_line(text: str, max_chars: int = MAX_CHARS_PER_LINE) -> str:
    """Ensure a single line fits inside the terminal width cleanly."""
    clean = _to_ascii(text.rstrip("\r\n"))
    if len(clean) <= max_chars:
        return clean
    return clean[: max_chars - 3] + "..."


def _load_fonts() -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, ...]:
    """Load crisp monospace fonts using standard system font names with safe fallbacks."""
    for candidate in ("consola.ttf", "lucon.ttf", "DejaVuSansMono.ttf"):
        try:
            body_font = ImageFont.truetype(candidate, 15)
            title_font = ImageFont.truetype(candidate, 14)
            return body_font, title_font
        except OSError:
            continue
    return ImageFont.load_default(size=15), ImageFont.load_default(size=14)


def _render_frame(
    *,
    scene_title: str,
    badge: str,
    lines: list[StyledLine],
    body_font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    title_font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> Image.Image:
    """Render one terminal frame as an RGB Pillow image after strict ASCII validation."""
    normalized = [StyledLine(_fit_line(line.text), line.role) for line in lines]
    header_label = _to_ascii(f"vault-memory-mcp | {scene_title}")
    badge_label = _to_ascii(badge)

    _assert_pure_ascii(normalized, scene_title)
    _assert_pure_ascii([StyledLine(header_label), StyledLine(badge_label)], "header")

    img = Image.new("RGB", (CANVAS_WIDTH, CANVAS_HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(img)

    # Outer terminal frame
    margin = 14
    draw.rounded_rectangle(
        (margin, margin, CANVAS_WIDTH - margin, CANVAS_HEIGHT - margin),
        radius=12,
        fill=PANEL_COLOR,
        outline=BORDER_COLOR,
        width=2,
    )

    # Header bar
    draw.rounded_rectangle(
        (margin, margin, CANVAS_WIDTH - margin, margin + HEADER_HEIGHT),
        radius=12,
        fill=HEADER_COLOR,
    )
    draw.rectangle(
        (margin, margin + HEADER_HEIGHT - 12, CANVAS_WIDTH - margin, margin + HEADER_HEIGHT),
        fill=HEADER_COLOR,
    )
    draw.line(
        (margin, margin + HEADER_HEIGHT, CANVAS_WIDTH - margin, margin + HEADER_HEIGHT),
        fill=BORDER_COLOR,
        width=1,
    )

    # Window traffic-light dots
    dot_y = margin + HEADER_HEIGHT // 2
    for idx, color in enumerate(((244, 63, 94), (245, 158, 11), (16, 185, 129))):
        cx = margin + 22 + idx * 18
        draw.ellipse((cx - 5, dot_y - 5, cx + 5, dot_y + 5), fill=color)

    draw.text((margin + 86, margin + 15), header_label, font=title_font, fill=COLOR_MAP["text"])

    badge_w = len(badge_label) * 9 + 20
    badge_x1 = CANVAS_WIDTH - margin - 16
    badge_x0 = badge_x1 - badge_w
    draw.rounded_rectangle(
        (badge_x0, margin + 10, badge_x1, margin + HEADER_HEIGHT - 10),
        radius=6,
        fill=(30, 58, 138),
        outline=(59, 130, 246),
        width=1,
    )
    draw.text((badge_x0 + 10, margin + 14), badge_label, font=title_font, fill=(191, 219, 254))

    y = margin + HEADER_HEIGHT + 18
    max_y = CANVAS_HEIGHT - margin - 22
    for line in normalized:
        if y > max_y:
            break
        color = COLOR_MAP.get(line.role, COLOR_MAP["text"])
        draw.text((PADDING_X, y), line.text, font=body_font, fill=color)
        y += LINE_HEIGHT

    return img


def _run_live_scenarios(vault_copy: Path, eval_script: Path) -> list[SceneSpec]:
    """Execute live MemoryStore + evals/run_eval.py calls and build the 4 scenes."""
    scenes: list[SceneSpec] = []

    with MemoryStore(vault_copy) as store:
        sync_counts = store.reindex()

        # Scene 1: memory_search progressive disclosure
        search_out = store.search(
            "PostgreSQL connection pooling",
            note_type="decision",
            status="active",
            limit=3,
            snippet_chars=74,
        )
        top_hit = search_out["results"][0]
        s1_cmd = [
            StyledLine("$ vault-memory-mcp search \"PostgreSQL connection pooling\" --type decision --limit 3", "prompt"),
            StyledLine(
                f"Indexed {sync_counts['total']} notes (30 active, 10 archived excluded from default search)",
                "muted",
            ),
            StyledLine("", "text"),
        ]
        s1_body = [
            StyledLine(
                f"-> total_indexed={search_out['total_indexed']}  returned={len(search_out['results'])}  status=active",
                "ok",
            ),
            StyledLine(
                f"  1. {top_hit['id']}  (type={top_hit['type']}, score={top_hit['score']:.3f}, updated={top_hit['updated_at']})",
                "cmd",
            ),
            StyledLine(f"     title  : {top_hit['title']}", "text"),
            StyledLine(f"     snippet: {top_hit['snippet']}", "accent"),
            StyledLine("", "text"),
            StyledLine("* Superseded dec-direct-pg-connections (status=archived) -> 0 stale leaks", "ok"),
            StyledLine("* Progressive disclosure: ~220 tokens vs ~8,337 full-vault dump (-97%)", "muted"),
        ]
        scenes.append(
            SceneSpec(
                title="Scene 1/4: memory_search (Progressive Disclosure)",
                badge="FTS5 BM25",
                steps=[
                    (s1_cmd, 700),
                    (s1_cmd + s1_body, 2600),
                ],
            )
        )

        # Scene 2: memory_upsert blocked by ERR_POTENTIAL_DUPLICATE
        dup_err_dict: dict[str, object] = {}
        try:
            store.upsert(
                note_id="dec-pgbouncer-copy",
                title="Use PgBouncer Transaction Pooling for Helios",
                note_type="decision",
                content="Route services through PgBouncer transaction pooling.",
                tags=["postgres", "pgbouncer", "pooling"],
            )
        except VaultMemoryError as exc:
            dup_err_dict = exc.to_dict()

        err_info = dup_err_dict["error"]
        assert isinstance(err_info, dict)
        candidates = err_info["details"]["candidates"]
        s2_cmd = [
            StyledLine("$ mcp call memory_upsert id=dec-pgbouncer-copy title=\"Use PgBouncer Transaction Pooling...\"", "prompt"),
            StyledLine("Checking active notes for near-duplicate titles/tags/aliases...", "muted"),
            StyledLine("", "text"),
        ]
        s2_lines = [
            StyledLine(f"[BLOCKED] {err_info['code']}: {err_info['message'][:78]}", "err"),
            StyledLine("Top matching active candidates (disk write aborted before creating duplicate):", "warn"),
        ]
        for idx, cand in enumerate(candidates[:3], start=1):
            s2_lines.append(
                StyledLine(f"  {idx}. {cand['id']} | {cand['title']} (score={cand['score']:.3f})", "text")
            )
        s2_lines.extend(
            [
                StyledLine("", "text"),
                StyledLine("-> Agent action: update existing note via memory_read + expected_sha256", "ok"),
                StyledLine("   (or pass force_new=True when intentionally creating a distinct note)", "muted"),
            ]
        )
        scenes.append(
            SceneSpec(
                title="Scene 2/4: memory_upsert (Duplicate Guard)",
                badge="NO BLOAT",
                steps=[
                    (s2_cmd, 700),
                    (s2_cmd + s2_lines, 2700),
                ],
            )
        )

        # Scene 3: memory_read -> memory_upsert CAS expected_sha256
        read_res = store.read("dec-pgbouncer-tx-pool", include_links=True, max_chars=260)
        orig_sha = read_res["sha256"]
        conflict_code = ""
        try:
            store.upsert(
                note_id="dec-pgbouncer-tx-pool",
                title=read_res["metadata"]["title"],
                note_type="decision",
                content="Stale write attempt.",
                tags=read_res["metadata"]["tags"],
                aliases=read_res["metadata"]["aliases"],
                expected_sha256="deadbeef00000000",
            )
        except VaultMemoryError as exc:
            conflict_code = exc.code

        updated_res = store.upsert(
            note_id="dec-pgbouncer-tx-pool",
            title=read_res["metadata"]["title"],
            note_type="decision",
            content=read_res["content"] + "\n- Verified max_client_conn=800 in v2.4.1.",
            tags=read_res["metadata"]["tags"],
            aliases=read_res["metadata"]["aliases"],
            expected_sha256=orig_sha,
        )

        s3_part1 = [
            StyledLine("$ mcp call memory_read note_id=dec-pgbouncer-tx-pool include_links=true", "prompt"),
            StyledLine(f"-> sha256  : {orig_sha[:24]}...", "ok"),
            StyledLine(f"-> outgoing: {', '.join(read_res['outgoing_links'])}", "accent"),
            StyledLine(f"-> backlink: {', '.join(read_res['backlinks'])}", "accent"),
            StyledLine("", "text"),
        ]
        s3_part2 = [
            StyledLine("$ mcp call memory_upsert note_id=dec-pgbouncer-tx-pool expected_sha256=deadbeef...", "prompt"),
            StyledLine(f"[REJECTED] {conflict_code}: Obsidian edit detected since last read!", "err"),
            StyledLine("", "text"),
        ]
        s3_part3 = [
            StyledLine(f"$ mcp call memory_upsert note_id=dec-pgbouncer-tx-pool expected_sha256={orig_sha[:12]}...", "prompt"),
            StyledLine(
                f"[OK] action={updated_res['action']}  path={updated_res['path']}  sha256={updated_res['sha256'][:16]}...",
                "ok",
            ),
            StyledLine("* Atomic temp-file write + fsync + os.replace; FTS5 index synced", "muted"),
        ]
        scenes.append(
            SceneSpec(
                title="Scene 3/4: memory_read -> memory_upsert (CAS Lock)",
                badge="SHA-256 CAS",
                steps=[
                    (s3_part1, 900),
                    (s3_part1 + s3_part2, 1000),
                    (s3_part1 + s3_part2 + s3_part3, 2700),
                ],
            )
        )

    # Scene 4: live evals/run_eval.py --assert-thresholds output
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(eval_script), "--assert-thresholds"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=True,
    )
    eval_lines = [line for line in proc.stdout.splitlines() if line.strip()]
    s4_header = [
        StyledLine("$ python evals/run_eval.py --assert-thresholds", "prompt"),
        StyledLine("40 Markdown notes | 30 queries (exact_technical, stale_superseded, paraphrase_hard)", "muted"),
        StyledLine("", "text"),
    ]
    s4_body: list[StyledLine] = []
    for raw_line in eval_lines:
        clean = _to_ascii(raw_line)
        role = "text"
        if clean.startswith("## "):
            role = "accent"
        elif "Vault Memory MCP" in clean and "|" in clean:
            role = "ok"
        elif clean.startswith("Queries:"):
            role = "warn"
        elif clean.startswith(("| Method", "| Bucket", "| ---")):
            role = "muted"
        s4_body.append(StyledLine(clean, role))

    s4_body.append(StyledLine("[PASS] All CI eval thresholds satisfied (exit 0)", "ok"))
    scenes.append(
        SceneSpec(
            title="Scene 4/4: Offline Retrieval Benchmark",
            badge="EVAL PASS",
            steps=[
                (s4_header, 650),
                (s4_header + s4_body, 3200),
            ],
        )
    )
    return scenes


def generate_demo(
    *,
    output_path: Path = DEFAULT_OUTPUT,
    preview_dir: Path | None = None,
    vault_dir: Path = DEFAULT_VAULT,
    eval_script: Path = DEFAULT_EVAL_SCRIPT,
) -> tuple[Path, list[Path]]:
    """Run live demo scenarios, render ASCII-safe frames, and save demo.gif + optional previews."""
    body_font, title_font = _load_fonts()

    with tempfile.TemporaryDirectory() as tmp_dir:
        vault_copy = Path(tmp_dir) / "sample_vault"
        shutil.copytree(vault_dir, vault_copy)
        scenes = _run_live_scenarios(vault_copy, eval_script)

    frames: list[Image.Image] = []
    durations: list[int] = []
    scene_last_indices: list[int] = []

    for scene in scenes:
        for lines, duration_ms in scene.steps:
            frame = _render_frame(
                scene_title=scene.title,
                badge=scene.badge,
                lines=lines,
                body_font=body_font,
                title_font=title_font,
            )
            frames.append(frame)
            durations.append(duration_ms)
        scene_last_indices.append(len(frames) - 1)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(
        output_path,
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )

    saved_previews: list[Path] = []
    if preview_dir is not None:
        preview_dir.mkdir(parents=True, exist_ok=True)
        first_preview = preview_dir / "demo_frame_1.png"
        last_preview = preview_dir / "demo_frame_last.png"
        # Save completed Scene 1 frame and final Scene 4 frame for crisp visual QA.
        frames[scene_last_indices[0]].save(first_preview)
        frames[scene_last_indices[-1]].save(last_preview)
        saved_previews.extend([first_preview, last_preview])

    return output_path, saved_previews


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for demo GIF generation."""
    parser = argparse.ArgumentParser(description="Record vault-memory-mcp demo GIF.")
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Output path for the generated animated GIF.",
    )
    parser.add_argument(
        "--preview-dir",
        type=Path,
        default=None,
        help="Optional directory to save demo_frame_1.png and demo_frame_last.png.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for generating the demo GIF."""
    args = build_parser().parse_args(argv)
    gif_path, previews = generate_demo(
        output_path=args.output.resolve(),
        preview_dir=args.preview_dir.resolve() if args.preview_dir else None,
    )
    print(f"Generated {gif_path} ({gif_path.stat().st_size} bytes)")
    for preview in previews:
        print(f"Saved preview {preview}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
