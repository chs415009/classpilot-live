# Agent part: development reference

Details behind the README for working on the agent part: what the prep commands write,
the test question format, eval and DSPy commands, and experiment helpers. Results per
stage are in `docs/agent/note.md`. Every command marked `BACKEND=cortex` uses Snowflake
credits: ask first, and resume the search service before / suspend it after.

## Scenarios and fixture lesson (mock)

```bash
python -m classpilot.cli run-all                       # all scenarios
python -m classpilot.cli run scenarios/02_question_in_scope.json
python -m classpilot.cli eval                          # labeled questions, fixture lesson
python -m classpilot.cli guardian-eval                 # labeled Guardian cases, fixture lesson
python scripts/sample_session.py                       # sample handoff data -> outputs/samples/
python -m classpilot.cli export <session_id>           # session export zip -> outputs/exports/
```

With `BACKEND=cortex`, the fixture lesson in `content/` uses the Cortex LLM but reads its
chunks locally; only prepped lessons use Cortex Search.

## Prep outputs

`--backend mock|cortex` overrides `BACKEND` (default mock). A file hash that was parsed
before is never parsed again, also for another lesson, and `prep generate` reads only the
stored parse, so changing `--poll-count` costs no parse calls. `prep search --lesson l1
"<query>"` queries the lesson's chunks.

`prep generate` and `prep run` end with the same checks as `prep check`: the manifest
validates, every item has a status, every citation is a chunk of the lesson, every
`show_slide` is a slide of a cited chunk, scripts and explanations pass the TTS lint, and
no `active_poll` points to a dropped poll.

Hand-run commands write under `outputs/cli/`; the service keeps its own tree under
`outputs/service/` (`service.data_dir`), and dev runs go to `outputs/dev/`.

| Output (under `outputs/cli/`) | What |
|---|---|
| `convert/<file_id[:16]>/` | `convert.json` (page ids, text, notes, image-page flag), one PNG per page |
| `prep_tables/` | mock-mode tables (RAW_FILES, PARSED_PAGES, LESSON_CHUNKS_V2 as JSON) |
| `parse/<lesson>.json` | parse report and chunks |
| `prep/<lesson>/manifest.json` | the team manifest (`docs/v2/IMPLEMENTATION_NOTES.md` section 5) |
| `prep/<lesson>/generation_report.json` | every attempt of every item (problems, Guardian reply, calls, latency) |
| `prep/<lesson>/review.md` | review sheet: scripts, polls, explanations, Guardian decisions, cited chunks |
| `prep/<lesson>/slides/` | slide PNGs named by slide id |

An example manifest from the mock: `tests/fixtures/deck/manifest_mock.json`.

## Dev runs

One run writes `outputs/dev/<lesson_id>/<run_id>/`: `report.html`, `results.json` (all
data behind the page), the slide images, and the `traces.jsonl` / `decision_log.jsonl`
of the test questions. Code computes every number in the report; no LLM writes any of
it. `--skip-prep` reuses the lesson's last prep and must use the same backend. On Cortex,
a full run is about 100-170 LLM calls, `--skip-prep` about 30; `dev` stops before any LLM
call if the search service is suspended.

### Test questions

`test_questions.json` has 3 questions per category: `direct`, `reworded` (rewording or a
direct inference), `partial` (a full answer needs facts the materials never state, so
escalate), `out_of_scope`. A question matches when the action equals `expected_action`
and, on escalate, the reason is in `accepted_reasons`. With `"answer_accepted": true`
(escalate questions only) an answer also matches, for a partial question whose honest
answer states the covered part and names what the materials lack.

```json
{"lesson_id": "l1", "questions": [
  {"question_id": "tq-07", "category": "partial",
   "question_text": "What is the difference between private, protected, and public in Java?",
   "expected_action": "escalate", "accepted_reasons": ["unsupported", "low_confidence"],
   "sources": ["l1-pdf-p03-c2"], "why": "The reading never mentions protected."}]}
```

A synthetic example for the fixture deck: `tests/fixtures/deck/test_questions.json`.

## Experiments

`CLASSPILOT_SETTINGS_OVERRIDE=<yaml>` overrides settings for one run;
`CLASSPILOT_RUN_TAG=<tag>` keeps its output apart (`outputs/cli/prep/<lesson>.<tag>/`,
`outputs/dev/<lesson>/<run>-<tag>/`; repeats end in `_r<N>`); `dev --reuse-parse`
generates from the stored parse without table writes.

```bash
python scripts/search_service.py resume
CLASSPILOT_SETTINGS_OVERRIDE=my.yaml CLASSPILOT_RUN_TAG=try_r1 BACKEND=cortex \
    python -m classpilot.cli dev l1 --reuse-parse
python scripts/score_dev_runs.py --since 20261116 [--runs]   # per tag, no LLM calls
python scripts/search_service.py suspend
```

| Script | What |
|---|---|
| `scripts/score_dev_runs.py` | scores dev runs per tag; matches recomputed from the current labels; `--dir` for another runs folder |
| `scripts/judge_prep_runs.py` | teaching quality of kept content, scored 1-5 by another model family (`--runs <folder>`) |
| `scripts/audit_prep_runs.py` | re-checks kept content with another model |
| `scripts/eval_lesson_snapshot.py` | dev question set from a parsed lesson |
| `scripts/draft_prep_guardian_cases.py`, `scripts/draft_live_guardian_cases.py` | unlabeled Guardian cases from stored runs |

Cost per model: `sql/probes/stage13_cost_by_model.sql` (Snowsight, ACCOUNTADMIN). Data
from earlier experiments, kept for DSPy work: `outputs/archive/dspy-data/` (see
`docs/agent/note.md`, 2026-11-29).

## Eval, compile, and Guardian optimization

```bash
# labeled question sets (train is synthetic and committed; dev is under materials/)
python -m classpilot.cli eval --set eval/questions_train.json
BACKEND=cortex python -m classpilot.cli eval --set materials/eval/questions_dev.json \
    [--compiled-program live-qa-v5]

# Guardian cases: write a labeling sheet, then evaluate labeled cases
python -m classpilot.cli guardian-sheet eval/guardian_cases_train.json   # -> outputs/labeling/
python -m classpilot.cli guardian-eval --cases eval/guardian_cases_train.json [--prep-model M]

# compile with BootstrapFewShot on the synthetic trainsets
BACKEND=cortex python -m classpilot.cli compile --side prep --program-id <id> [--teacher-model claude-sonnet-4-5]
BACKEND=cortex python -m classpilot.cli compile --side live --program-id <id> [--task analyst|responder|guardian]

# Guardian optimization: train = labeled synthetic cases, val = labeled dev cases
BACKEND=cortex python -m classpilot.cli optimize-guardian --method eval --program uncompiled \
    --program live-qa-v5 --runs 2
BACKEND=cortex python -m classpilot.cli optimize-guardian --method rs --program-id <id>
BACKEND=cortex python -m classpilot.cli optimize-guardian --method rs --kind script \
    --base prep-v6 --program-id <id>                     # prep Guardians: script|poll|explanation
BACKEND=cortex python -m classpilot.cli optimize-guardian --method gepa --program-id <id>
```

The service and the CLI use the programs named in `config/settings.yaml`
(`llm.compiled_program`, `prep.compiled_program`; `null` runs the uncompiled prompts); a
program id becomes `prompt_version` in the trace. Results go to `outputs/optimize/`; a
saved program is checked for course content (`leak_problems`). Cases and question sets
built from real course material (`materials/`) are never committed.
