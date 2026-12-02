"""Second-opinion audit of kept prep content in dev runs (Stage 13).

Every kept script and explanation of the given runs is checked again by the prep Guardian
on another model (default claude-sonnet-4-5, uncompiled) that sees only the chunks the
writer cited, then by the same code rule as prep (`check_prep_guardian`). The audit is
stricter than prep (prep's Guardian also sees the other chunks the writer was given),
so its use is the comparison between configs, not an absolute rate. Nothing in the runs
changes. BACKEND=cortex; it calls the LLM (about one call per item).

    BACKEND=cortex python scripts/audit_prep_runs.py --since 20261116 [--model M] [--tags s13b base]
"""

import argparse
import json
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from classpilot.adapters.cortex_engine import make_prep_lm
from classpilot.adapters.llm import LLMError, call_llm
from classpilot.agents.prep_program import DSPyPrepAgents
from classpilot.rules.prep import check_prep_guardian, prep_rule_options
from classpilot.settings import load_settings

ROOT = Path(__file__).resolve().parent.parent
DEV_DIR = ROOT / "outputs" / "dev"


def tag_of(run: str) -> str:
    import re

    parts = run.split("-", 2)
    return re.sub(r"_r\d+$", "", parts[2]) if len(parts) == 3 else "base"


def items_of(results: dict) -> list[dict]:
    m, gen = results["prep"]["manifest"], results["prep"]["generation_report"] or {}
    chunks = results["chunks"]
    out = []
    cites = {i["item"]: i["citations"] for i in gen.get("items", [])}
    for sid, slide in m["slides"].items():
        if slide["status"] == "fallback":
            continue
        ids = [c for c in cites.get(f"script {sid}", []) if c in chunks]
        out.append(
            {
                "kind": "script",
                "id": sid,
                "task": "script_guardian",
                "ids": ids,
                "inputs": {"script": slide["script"]},
                "require": False,
            }
        )
    for seg in m["segments"]:
        for q in seg["questions"].values():
            if q["status"] == "dropped":
                continue
            for option, mid in q["known_wrong"].items():
                rem = m["remediations"][m["misconceptions"][mid]["remediation"]]
                ids = [c for c in rem["citations"] if c in chunks]
                out.append(
                    {
                        "kind": "explanation",
                        "id": f"{mid} {option}",
                        "task": "explanation_guardian",
                        "ids": ids,
                        "require": True,
                        "inputs": {
                            "question": q["text"],
                            "options": q["options"],
                            "wrong_option": option,
                            "explanation": rem["text"],
                        },
                    }
                )
    for it in out:
        it["shown"] = [{"chunk_id": c, "slide_id": None, "text": chunks[c]} for c in it["ids"]]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="20261116")
    ap.add_argument("--tags", nargs="*")
    ap.add_argument("--model", default="claude-sonnet-4-5")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", type=Path, default=ROOT / "outputs" / "stage13" / "audit.json")
    args = ap.parse_args()

    settings = load_settings()
    if settings.backend != "cortex":
        raise SystemExit("the audit calls the LLM: run it with BACKEND=cortex")
    local = threading.local()  # one Snowflake connection per worker thread

    def agents() -> DSPyPrepAgents:
        if not hasattr(local, "agents"):
            local.agents = DSPyPrepAgents(make_prep_lm(settings, model=args.model))
        return local.agents

    rules = prep_rule_options(settings.prep)

    jobs = []
    for path in sorted(DEV_DIR.glob("*/*/results.json")):
        run = path.parent.name
        if run < args.since or (args.tags and tag_of(run) not in args.tags):
            continue
        results = json.loads(path.read_text(encoding="utf-8"))
        for it in items_of(results):
            jobs.append((path.parent.parent.name, run, it))

    def check(job):
        lesson, run, it = job
        try:
            raw = call_llm(agents(), it["task"], {**it["inputs"], "cited_chunks": it["shown"]}, 90)
        except LLMError as exc:
            return lesson, run, it, None, [f"audit error: {exc}"]
        texts = {c["chunk_id"]: c["text"] for c in it["shown"]}
        res = check_prep_guardian(
            raw, it["ids"], chunk_texts=texts, require_claims=it["require"], **rules
        )
        return lesson, run, it, res.passed, res.problems

    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(check, jobs))

    table = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))  # tag -> kind -> pass, fail, err
    detail = []
    for lesson, run, it, passed, problems in rows:
        cell = table[tag_of(run)][it["kind"]]
        cell[0 if passed else 2 if passed is None else 1] += 1
        detail.append(
            {
                "lesson": lesson,
                "run": run,
                "kind": it["kind"],
                "id": it["id"],
                "passed": passed,
                "problems": problems,
                **it["inputs"],
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"audit model {args.model}; {len(rows)} items; detail in {args.out}")
    for tag, kinds in sorted(table.items()):
        line = ", ".join(
            f"{k}: {p}/{p + f} pass ({100 * p / max(1, p + f):.0f}%), {e} errors"
            for k, (p, f, e) in sorted(kinds.items())
        )
        print(f"  {tag:10} {line}")


if __name__ == "__main__":
    main()
