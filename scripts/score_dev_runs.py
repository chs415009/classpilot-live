"""Score dev runs (outputs/dev/<lesson>/<run>[-<tag>]/results.json) per tag (Stage 13).

No LLM calls. A run's tag is the part after the timestamp (`20261116-101500-v7_r2` -> `v7`;
repeats end in `_r<N>`); the Stage 12 default runs count as `base`;
untagged runs are grouped by their prep program id (for example `prep-v6`). Per tag and
lesson: polls kept, wrong options explained (writer text vs quote fallback), script
fallbacks, questions as expected, answers let through (expected escalate, got answer),
LLM calls, and question latency. Totals are averaged over the repeats of a tag. Matches
are recomputed from the lesson's current test_questions.json.

    python scripts/score_dev_runs.py [--lessons l1 l2 l3 l4] [--tags base v7] [--since 20261116]
"""

import argparse
import json
import re
import statistics
from collections import defaultdict
from pathlib import Path

DEV_DIR = Path(__file__).resolve().parent.parent / "outputs" / "dev"


def run_tag(run_dir: Path, results: dict) -> str:
    parts = run_dir.name.split("-", 2)
    if len(parts) == 3:
        return re.sub(r"_r\d+$", "", parts[2])  # repeats: <tag>_r2, <tag>_r3
    gen = results["prep"].get("generation_report") or {}
    tag = f"{gen.get('prompt_version')}+{'/'.join(results['live']['prompt_versions'])}"
    return "base" if tag == "prep-v6+live-qa-v5" else tag  # the Stage 12 runs


LABELS: dict[str, dict] = {}


def current_labels(lesson_id: str) -> dict:
    """The lesson's test questions as they are now (labels can change after a run)."""
    if lesson_id not in LABELS:
        from classpilot.dev.lessons import LESSONS_DIR, load_questions

        path = LESSONS_DIR / lesson_id / "test_questions.json"
        qs = load_questions(path).questions if path.is_file() else []
        LABELS[lesson_id] = {q.question_id: q for q in qs}
    return LABELS[lesson_id]


def relabel(results: dict) -> list[dict]:
    """Rows with `match` and `answer_accepted` recomputed from the current labels."""
    from classpilot.dev.live_run import is_match

    labels = current_labels(results["lesson_id"])
    rows = []
    for r in results["live"]["rows"]:
        q = labels.get(r["question_id"])
        if q is not None:
            r = {
                **r,
                "match": is_match(q, r["action"], r["escalation_reason"]),
                "answer_accepted": q.answer_accepted,
            }
        rows.append(r)
    return rows


def score(results: dict) -> dict:
    m = results["prep"]["manifest"]
    gen = results["prep"].get("generation_report") or {}
    active = [s["questions"][s["active_poll"]] for s in m["segments"] if s.get("active_poll")]
    wrong = sum(len(q["options"]) - 1 for q in active)
    known = [mid for q in active for mid in q["known_wrong"].values()]
    rems = [m["remediations"][m["misconceptions"][mid]["remediation"]] for mid in known]
    quoted = sum(r["status"] == "fallback" for r in rems)
    slides = m["slides"].values()
    rows = relabel(results)
    lat = [r["latency_ms"] for r in rows if r.get("latency_ms") is not None]
    return {
        "polls": len(active),
        "wrong": wrong,
        "explained": len(known) - quoted,
        "quoted": quoted,
        "slides": len(slides),
        "fallbacks": sum(s["status"] == "fallback" for s in slides),
        "q_match": sum(r["match"] for r in rows),
        "q_total": len(rows),
        "let_through": sum(
            r["expected_action"] == "escalate"
            and r["action"] == "answer"
            and not r.get("answer_accepted")
            for r in rows
        ),
        "prep_calls": gen.get("llm_calls", 0),
        "live_calls": sum(r.get("llm_call_count") or r.get("llm_calls") or 0 for r in rows),
        "repaired": sum(bool(r.get("repairs")) for r in rows),
        "lat_avg": statistics.mean(lat) / 1000 if lat else 0,
        "lat_max": max(lat) / 1000 if lat else 0,
        "misses": [r["question_id"] for r in rows if not r["match"]],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lessons", nargs="*", default=None)
    ap.add_argument("--tags", nargs="*", default=None)
    ap.add_argument("--since", default="", help="only runs whose folder name is >= this")
    ap.add_argument("--runs", action="store_true", help="print every run, not only totals")
    ap.add_argument("--dir", type=Path, default=DEV_DIR, help="runs folder (default outputs/dev)")
    args = ap.parse_args()

    by_tag: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for path in sorted(args.dir.glob("*/*/results.json")):
        lesson, run = path.parent.parent.name, path.parent.name
        if args.lessons and lesson not in args.lessons or run < args.since:
            continue
        try:
            results = json.loads(path.read_text(encoding="utf-8"))
            s = score(results)
        except (ValueError, KeyError) as exc:
            print(f"skip {lesson}/{run}: {exc}")
            continue
        tag = run_tag(path.parent, results)
        if args.tags and tag not in args.tags:
            continue
        by_tag[tag][lesson].append(s)
        if args.runs:
            print(
                f"{tag:28} {lesson} {run[:15]} expl {s['explained']}+{s['quoted']}q/{s['wrong']} "
                f"fb {s['fallbacks']}/{s['slides']} q {s['q_match']}/{s['q_total']} "
                f"let {s['let_through']} rep {s['repaired']} "
                f"calls {s['prep_calls']}+{s['live_calls']} "
                f"lat {s['lat_avg']:.1f}/{s['lat_max']:.1f}s miss {','.join(s['misses'])}"
            )

    keys = [
        "explained",
        "quoted",
        "wrong",
        "fallbacks",
        "slides",
        "q_match",
        "q_total",
        "let_through",
        "prep_calls",
        "live_calls",
    ]
    print(
        f"\n{'tag':28} {'lessons':12} reps  explained(+quote)/wrong  fallbacks/slides  "
        "questions  let  calls(prep+live)  lat avg/max s"
    )
    for tag, lessons in sorted(by_tag.items()):
        tot = dict.fromkeys(keys, 0.0)
        lat_avg, lat_max, reps = [], [], []
        for runs in lessons.values():
            reps.append(len(runs))
            for k in keys:
                tot[k] += statistics.mean(r[k] for r in runs)
            lat_avg += [r["lat_avg"] for r in runs]
            lat_max += [r["lat_max"] for r in runs]
        print(
            f"{tag:28} {','.join(sorted(lessons)):12} {min(reps)}-{max(reps):<3} "
            f"{tot['explained']:5.1f} (+{tot['quoted']:.1f}) / {tot['wrong']:4.1f}        "
            f"{tot['fallbacks']:4.1f} / {tot['slides']:4.1f}       "
            f"{tot['q_match']:4.1f}/{tot['q_total']:.0f}  {tot['let_through']:.1f}  "
            f"{tot['prep_calls']:.0f}+{tot['live_calls']:.0f}  "
            f"{statistics.mean(lat_avg):.1f}/{max(lat_max):.1f}"
        )


if __name__ == "__main__":
    main()
