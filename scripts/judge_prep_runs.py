"""Teaching-quality judge for prep content in dev runs (Stage 13, measurement only).

The prep Guardian answers "is every claim supported?"; this asks "is it good teaching?".
A model of another family than the writers (default openai-gpt-5) scores each kept
script, poll, and explanation from 1 to 5 on a short rubric and names the main issue.
The scores never reach the product: they compare configs and point at weak items.
BACKEND=cortex; one LLM call per item.

    BACKEND=cortex python scripts/judge_prep_runs.py --runs <run folder> ... [--model M]
    BACKEND=cortex python scripts/judge_prep_runs.py --since 20261117 --tags s13b
"""

import argparse
import json
import re
import statistics
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import dspy

from classpilot.adapters.cortex_engine import make_prep_lm
from classpilot.agents.program import RulesFirstChatAdapter
from classpilot.settings import load_settings

ROOT = Path(__file__).resolve().parent.parent
DEV_DIR = ROOT / "outputs" / "dev"

COMMON = """You review material for a class session that runs while the professor is away:
a text-to-speech voice reads scripts aloud while a slide is shown, students answer polls
on their phones, and after a poll the voice explains a popular wrong option. Judge it as
an experienced teacher would. Use the slide and reading text given as the lesson; do not
reward length. Give each score from 1 (poor) to 5 (excellent) and name the single most
important issue in one sentence, or "none"."""


class ScriptJudge(dspy.Signature):
    __doc__ = (
        COMMON
        + """
Scores for a script read aloud while one slide is shown:
- teaches: it makes the slide's main point understandable (5), or only reads the slide
  out or misses its point (1).
- spoken: natural to hear (short sentences, no symbols read out, no list dumped).
- accurate: says nothing wrong or misleading about the lesson."""
    )

    lesson: str = dspy.InputField(desc="the slide's text, then related reading text")
    script: str = dspy.InputField()
    teaches: int = dspy.OutputField(desc="1-5")
    spoken: int = dspy.OutputField(desc="1-5")
    accurate: int = dspy.OutputField(desc="1-5")
    issue: str = dspy.OutputField(desc="one sentence or 'none'")


class PollJudge(dspy.Signature):
    __doc__ = (
        COMMON
        + """
Scores for a multiple-choice poll at the end of a lesson segment:
- concept: it checks understanding of a concept the segment teaches (5); asking about
  logistics, titles, the outline, or wording recall scores low (1-2).
- design: exactly one clearly correct option; the wrong options are plausible
  misconceptions, not silly or arguable.
- accurate: the marked answer is right according to the lesson."""
    )

    lesson: str = dspy.InputField(desc="segment objective, then the segment's slide text")
    poll: str = dspy.InputField(desc="question, options, and the correct option")
    concept: int = dspy.OutputField(desc="1-5")
    design: int = dspy.OutputField(desc="1-5")
    accurate: int = dspy.OutputField(desc="1-5")
    issue: str = dspy.OutputField(desc="one sentence or 'none'")


class ExplanationJudge(dspy.Signature):
    __doc__ = (
        COMMON
        + """
Scores for the explanation read aloud after many students chose one wrong option (the
correct option is revealed right after it):
- targeted: it addresses the misconception behind that option and why it is wrong.
- clear: easy to follow when heard once.
- accurate: says nothing wrong or misleading, including about the chosen option."""
    )

    lesson: str = dspy.InputField(desc="the slide and reading text the explanation cites")
    poll: str = dspy.InputField(desc="question, options, correct option, and the chosen option")
    explanation: str = dspy.InputField()
    targeted: int = dspy.OutputField(desc="1-5")
    clear: int = dspy.OutputField(desc="1-5")
    accurate: int = dspy.OutputField(desc="1-5")
    issue: str = dspy.OutputField(desc="one sentence or 'none'")


JUDGES = {"script": ScriptJudge, "poll": PollJudge, "explanation": ExplanationJudge}
SCORES = {
    "script": ("teaches", "spoken", "accurate"),
    "poll": ("concept", "design", "accurate"),
    "explanation": ("targeted", "clear", "accurate"),
}


def tag_of(run: str) -> str:
    parts = run.split("-", 2)
    return re.sub(r"_r\d+$", "", parts[2]) if len(parts) == 3 else "stage12"


def poll_text(q: dict, chosen: str | None = None) -> str:
    lines = [q["text"], *(f"{k}: {v}" for k, v in sorted(q["options"].items()))]
    lines.append(f"Correct: {q['correct_option']}")
    if chosen:
        lines.append(f"Chosen by many students: {chosen}")
    return "\n".join(lines)


def items_of(results: dict) -> list[dict]:
    m, chunks = results["prep"]["manifest"], results["chunks"]

    def slide_text(sid: str) -> str:
        return "\n".join(t for cid, t in chunks.items() if cid.startswith(f"{sid}-c"))

    gen = results["prep"].get("generation_report") or {}
    cites = {i["item"]: i["citations"] for i in gen.get("items", [])}

    def poll_refs(qid: str, seg: dict) -> list[str]:
        # The poll's own cited chunks: readings often state what the slide only shows.
        ids = cites.get(f"poll {qid} {seg['segment_id']}", [])
        return [chunks[c] for c in ids if c in chunks]

    out = []
    for sid, slide in m["slides"].items():
        refs = [chunks[c] for c in cites.get(f"script {sid}", []) if c in chunks]
        lesson = "\n\n".join([slide_text(sid), *refs])[:6000]
        out.append(
            {
                "kind": "script",
                "id": sid,
                "status": slide["status"],
                "inputs": {"lesson": lesson, "script": slide["script"]},
            }
        )
    for seg in m["segments"]:
        seg_text = "\n".join(slide_text(s) for s in seg["slides"])
        for qid, q in seg["questions"].items():
            if q["status"] == "dropped":
                continue
            out.append(
                {
                    "kind": "poll",
                    "id": qid,
                    "status": q["status"],
                    "inputs": {
                        "lesson": "\n\n".join(
                            [f"Objective: {seg['objective']}", seg_text, *poll_refs(qid, seg)]
                        )[:8000],
                        "poll": poll_text(q),
                    },
                }
            )
            for option, mid in q["known_wrong"].items():
                rem = m["remediations"][m["misconceptions"][mid]["remediation"]]
                lesson = "\n\n".join(chunks[c] for c in rem["citations"] if c in chunks)
                out.append(
                    {
                        "kind": "explanation",
                        "id": f"{qid} {option}",
                        "status": rem["status"],
                        "inputs": {
                            "lesson": lesson[:6000],
                            "poll": poll_text(q, option),
                            "explanation": rem["text"],
                        },
                    }
                )
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="*", type=Path, help="run folders")
    ap.add_argument("--since", default="")
    ap.add_argument("--tags", nargs="*")
    ap.add_argument("--model", default="openai-gpt-5")
    ap.add_argument("--kinds", nargs="*", help="script, poll, explanation (default: all)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", type=Path, default=ROOT / "outputs" / "stage13" / "judge.json")
    args = ap.parse_args()

    settings = load_settings(overrides={"prep": {"max_tokens": 4000, "llm_timeout_seconds": 120}})
    if settings.backend != "cortex":
        raise SystemExit("the judge calls the LLM: run it with BACKEND=cortex")
    paths = [p / "results.json" for p in args.runs or []]
    if not paths:
        for path in sorted(DEV_DIR.glob("*/*/results.json")):
            run = path.parent.name
            if run >= args.since and (not args.tags or tag_of(run) in args.tags):
                paths.append(path)
    jobs = []
    for path in paths:
        results = json.loads(path.read_text(encoding="utf-8"))
        for it in items_of(results):
            if args.kinds and it["kind"] not in args.kinds:
                continue
            jobs.append((path.parent.parent.name, path.parent.name, it))

    local = threading.local()
    adapter = RulesFirstChatAdapter(use_json_adapter_fallback=False)

    def judge(job):
        lesson, run, it = job
        if not hasattr(local, "lm"):
            local.lm = make_prep_lm(settings, model=args.model)
        try:
            with dspy.context(lm=local.lm, adapter=adapter):
                pred = dspy.Predict(JUDGES[it["kind"]])(**it["inputs"])
            scores = {k: int(getattr(pred, k)) for k in SCORES[it["kind"]]}
            return lesson, run, it, scores, str(pred.issue)
        except Exception as exc:  # a judge failure is skipped, not scored
            return lesson, run, it, None, f"judge error: {str(exc)[:150]}"

    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(judge, jobs))

    table: dict = defaultdict(lambda: defaultdict(list))
    detail, errors = [], 0
    for lesson, run, it, scores, issue in rows:
        detail.append(
            {
                "lesson": lesson,
                "run": run,
                "tag": tag_of(run),
                "kind": it["kind"],
                "id": it["id"],
                "status": it["status"],
                "scores": scores,
                "issue": issue,
                **it["inputs"],
            }
        )
        if scores is None:
            errors += 1
            continue
        for k, v in scores.items():
            table[(tag_of(run), it["kind"])][k].append(v)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"judge {args.model}; {len(rows)} items, {errors} errors; detail in {args.out}")
    for (tag, kind), cols in sorted(table.items()):
        parts = ", ".join(f"{k} {statistics.mean(v):.2f}" for k, v in cols.items())
        low = sum(min(t) <= 2 for t in zip(*cols.values(), strict=True))
        n = len(next(iter(cols.values())))
        print(f"  {tag:10} {kind:12} n={n:3}  {parts}  (items with a score <= 2: {low})")


if __name__ == "__main__":
    main()
