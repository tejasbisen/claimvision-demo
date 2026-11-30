#!/usr/bin/env python3
"""Run the pipeline over a labelled set and write a report.

    python eval/run_eval.py --golden eval/golden_set.jsonl --label "qwen3.8-27b baseline"

Each line of the golden set is one photo with whatever labels you have; any
label may be missing and the matching metric is simply skipped:

    {"id": "c-001", "image": "images/c-001.jpg", "make": "Toyota", "model": "Camry",
     "colour": "silver", "panels": ["rear_bumper"], "actions": {"rear_bumper": "repair_refinish"},
     "final_repair_cost": 1180, "expected_lane": "FAST_TRACK_CANDIDATE", "tags": ["daylight", "sedan"]}

To compare models, run it once per model with VISION_MODEL set and a different --label.
The newest report is what the Evaluation tab in the app shows.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import pipeline  # noqa: E402
from app.config import settings  # noqa: E402
from app.evalmetrics import score_item, summarise  # noqa: E402
from app.fetch import fetch_image  # noqa: E402
from app.images import prepare  # noqa: E402
from app.prompt import PROMPT_VERSION  # noqa: E402

MAX_BYTES = int(settings.max_upload_mb * 1024 * 1024)


async def run_one(record: dict, base: Path, sem: asyncio.Semaphore) -> dict:
    async with sem:
        try:
            ref = record["image"]
            raw = await fetch_image(ref, MAX_BYTES) if ref.startswith("http") else (base / ref).read_bytes()
            image = prepare(raw, MAX_BYTES)
            result = await pipeline.analyze(settings, image, "eval", use_cache=False)
            row = score_item(result, record)
            row["damage_summary"] = result["damage"]["summary"]
            row["predicted"] = {"make": result["vehicle"].get("make"), "model": result["vehicle"].get("model"),
                                "panels": [c["panel"] for c in result["damage"]["components"]]}
        except Exception as exc:  # a failed item is a result, not a crash
            row = {"error": f"{exc.__class__.__name__}: {str(exc)[:200]}"}
        row["id"], row["tags"] = record.get("id", record.get("image")), record.get("tags", [])
        return row


def fmt(value, pct=False) -> str:
    if value is None:
        return "n/a"
    return f"{value:.0%}" if pct else (f"{value:,.0f}" if isinstance(value, (int, float)) else str(value))


def to_markdown(report: dict) -> str:
    s = report["summary"]
    lines = [
        f"# Evaluation report: {report['label']}",
        f"{report['created_at']} | model `{report['model']}` | prompt {report['prompt_version']} | "
        f"rate card {report['rate_card_version']} | {s['n']} scored, {report['errors']} failed",
        "",
        "| Dimension | Metric | Value |", "|---|---|---|",
        f"| Vehicle | Make accuracy | {fmt(s['vehicle']['make_accuracy'], True)} |",
        f"| Vehicle | Model accuracy | {fmt(s['vehicle']['model_accuracy'], True)} |",
        f"| Vehicle | Colour accuracy | {fmt(s['vehicle']['colour_accuracy'], True)} |",
        f"| Vehicle | Declined to identify | {fmt(s['vehicle']['abstention_rate'], True)} |",
        f"| Damage | Panel precision / recall | {fmt(s['damage']['panel_precision'], True)} / {fmt(s['damage']['panel_recall'], True)} |",
        f"| Damage | Panel F1 (ignoring side) | {fmt(s['damage']['panel_f1'], True)} ({fmt(s['damage']['panel_f1_ignoring_side'], True)}) |",
        f"| Damage | Left/right swap rate | {fmt(s['damage']['side_swap_rate'], True)} |",
        f"| Damage | Repair-vs-replace agreement | {fmt(s['damage']['action_agreement'], True)} |",
        f"| Cost | Median abs % error (n={s['cost']['n']}) | {fmt(s['cost']['median_abs_pct_error'], True)} |",
        f"| Cost | Within 20% of final invoice | {fmt(s['cost']['within_20pct'], True)} |",
        f"| Cost | Under-estimate rate | {fmt(s['cost']['under_estimate_rate'], True)} |",
        f"| Cost | Invoice inside scenario range | {fmt(s['cost']['actual_inside_range'], True)} |",
        f"| Routing | Lane agreement with expert (n={s['routing']['n']}) | {fmt(s['routing']['lane_agreement'], True)} |",
        f"| Routing | Unsafe fast-track rate | {fmt(s['routing']['unsafe_fast_track_rate'], True)} |",
        f"| Routing | Share offered fast track | {fmt(s['routing']['fast_track_share'], True)} |",
        f"| Speed | Latency p50 / p95 (ms) | {fmt(s['latency_ms']['p50'])} / {fmt(s['latency_ms']['p95'])} |",
    ]
    if report["slices"]:
        lines += ["", "## By tag", "", "| Tag | n | Make acc. | Panel F1 | Median cost error | Unsafe fast-track |", "|---|---|---|---|---|---|"]
        for tag, t in report["slices"].items():
            lines.append(f"| {tag} | {t['n']} | {fmt(t['vehicle']['make_accuracy'], True)} | {fmt(t['damage']['panel_f1'], True)} | "
                         f"{fmt(t['cost']['median_abs_pct_error'], True)} | {fmt(t['routing']['unsafe_fast_track_rate'], True)} |")
    return "\n".join(lines) + "\n"


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--golden", default=str(ROOT / "eval" / "golden_set.jsonl"))
    ap.add_argument("--label", default="unlabelled run")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--out", default=str(ROOT / "eval" / "reports"))
    args = ap.parse_args()

    golden = Path(args.golden)
    if not golden.exists():
        print(f"No golden set at {golden}. Copy eval/golden_set.example.jsonl and label your own photos.", file=sys.stderr)
        return 2
    records = [json.loads(l) for l in golden.read_text().splitlines() if l.strip() and not l.startswith("#")]
    if args.limit:
        records = records[: args.limit]

    sem = asyncio.Semaphore(args.concurrency)
    rows = await asyncio.gather(*[run_one(r, golden.parent, sem) for r in records])
    scored = [r for r in rows if "error" not in r]
    tags = sorted({t for r in scored for t in r["tags"]})
    report = {
        "label": args.label,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": settings.vision_model,
        "prompt_version": PROMPT_VERSION,
        "rate_card_version": pipeline.pricing().version,
        "golden_set": golden.name,
        "errors": len(rows) - len(scored),
        "summary": summarise(scored),
        "slices": {t: summarise([r for r in scored if t in r["tags"]]) for t in tags},
        "items": rows,
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = report["created_at"].replace(":", "").replace("+0000", "Z")
    for name in (f"{stamp}.json", "latest.json"):
        (out / name).write_text(json.dumps(report, indent=2, default=str))
    md = to_markdown(report)
    (out / "latest.md").write_text(md)
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
