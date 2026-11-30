# Agent service: handoff for the data pipeline

For Yaksha. This is the data the agent service (prep, live Q&A, poll rule) hands over
for the star schema and, later, the post-class report. One pull per class session,
plain files; how you stage, load, model, and report is your choice.

Status: works end to end in mock mode. Field names are drafts (`schema_version:
"v2-draft"`); this note is the decided interface. Open questions for you are in
`interface_questions.md` (Q-17, Q-22). If a name or grain does not fit your model, tell
Han-Sheng; renames are cheap (one module and its contract test).

## 1. Run the agent service locally (mock, no Snowflake, no `.env`)

```bash
git clone <repo> && cd classpilot-live
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
uvicorn classpilot.service.app:create_app --factory --port 8000   # API docs: /docs
```

Mock mode needs no `.env` and no account; real answers (Cortex) run on Han-Sheng's side
with the same API. Data goes to `outputs/service/` and survives a restart.

**Just want a zip?** `python scripts/sample_session.py` writes
`outputs/samples/pipeline/session-sample.zip` without starting the service (a mock class:
2 questions, 1 answered and 1 escalated; 2 polls, 1 explain and 1 reveal). Shapes and
keys are real; text and numbers are not.

**Want your API to call the running service?** The export has data only after a lesson
is prepped and the session has decisions. Run this mock class once (the fixture deck is
in the repo; no course materials needed):

```bash
A=http://localhost:8000; L=lesson-dev; S=session-001; J='content-type: application/json'
curl -s -X POST $A/lessons -H "$J" -d "{\"lesson_id\":\"$L\"}"
curl -s -X POST $A/lessons/$L/files -F kind=slides -F file=@tests/fixtures/deck/fixture_deck.pdf
JOB=$(curl -s -X POST $A/lessons/$L/process -H "$J" -d '{}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["job_id"])')
until curl -s $A/jobs/$JOB | grep -q '"status":"done"'; do sleep 1; done
q() { curl -s -X POST $A/questions -H "$J" -d "{\"session_id\":\"$S\",\"event_id\":\"$1\",\"lesson_id\":\"$L\",\"anonymous_learner_id\":\"learner-01\",\"objective_id\":null,\"question_text\":\"$2\",\"submitted_at\":\"2026-11-30T18:00:00Z\"}"; echo; }
q evt-1 "Why does bronze keep raw data?"        # -> answer
q evt-2 "When is the parking office open?"      # -> escalate
POLL=$(curl -s $A/lessons/$L/manifest | python3 -c "
import sys,json; m=json.load(sys.stdin)
s=next(s for s in m['segments'] if s['active_poll']); p=s['questions'][s['active_poll']]
c=p['correct_option']; w=next(o for o in p['options'] if o!=c); n={o:1 for o in p['options']}; n[w]=15
print(json.dumps({'session_id':'$S','lesson_id':'$L','poll_id':s['active_poll'],'objective_id':s['segment_id'],'question_id':s['active_poll'],'snapshot_time':'2026-11-30T18:10:00Z','connected_students':24,'answers_received':sum(n.values()),'option_counts':n,'correct_option':c}))")
curl -s -X POST $A/polls/result -H "$J" -d "$POLL"; echo   # -> explain
curl -s -o $S.zip -w '%{http_code}\n' $A/sessions/$S/export    # -> 200
```

For another class, run the questions and poll again with a new `S` (the lesson stays).

## 2. Getting a session export

```bash
curl -o session.zip http://<agent-service>/sessions/<session_id>/export
```

- After class, any time, as often as you like. A repeated export of a session is
  identical except `exported_at`, so retries and re-loads are safe.
- `404` = no decisions for that `session_id` (nobody asked, no poll, or a wrong id):
  treat it as "no data", not as a failure.
- There is no "session ended" event. The front end creates `session_id` (one per class
  session, your `BATCH`) and knows when class ends.

Suggested flow (your call): Sai calls your ingest API with the `session_id` when class
ends; your API pulls this export itself (server to server) and loads it. The zip never
passes through the front end, and the agent service needs no change. Points to keep in
mind:
- A load can take a while (dbt), so an async API (202 + job id) is easier for Sai.
- Load idempotently per `session_id` (a second trigger must not double the facts).
- Snowflake COPY likely does not read `.zip` `[verify]`: unzip first, then stage the
  `.jsonl` files.

## 3. What is in the zip

| File | What | Grain |
|---|---|---|
| `export.json` | `schema_version`, `session_id`, `exported_at`, `lessons`, counts (`decisions`, `questions`, `polls`, `trace_records`), `files` | one per export |
| `traces.jsonl` | trace records of this session, one JSON object per line, `record_type` says which | see section 4 |
| `decision_log.jsonl` | one entry per decision with its **text** (question, answer, citations, explanation) | one per decision |
| `lessons/<lesson_id>/manifest.json` | the class content and each generated item's `status` | one per lesson |
| `lessons/<lesson_id>/generation_report.json` | prep checks per generated item (attempts, Guardian results), LLM calls, prep program id | one per lesson |

The trace has no free text (question and claim text are 16-hex SHA-256 hashes);
the decision log has the text. Join them on `run_id` = `decision.decision_id`.

## 4. Trace records (`traces.jsonl`)

Every line has: `schema_version`, `run_id` (= decision id), `session_id` (= BATCH),
`created_at` (UTC ISO 8601), `record_type`. Records never carry extra fields. One
decision (a "run") writes one `run` record plus its children.

| `record_type` | Fact | Grain | Fields |
|---|---|---|---|
| `run` | FACT_PIPELINE_RUN | one decision | `path` (`question` \| `poll`), `lesson_id`, `input_ref` (event_id or poll_id), `segment_id`, `misconception_id`, `remediation_id` (poll explain only), `final_action` (`answer` \| `escalate` \| `explain` \| `reveal`), `escalation_reason`, `deciding_node`, `started_at`, `ended_at`, `latency_ms`, `llm_call_count`, `confidence`, `backend` (`mock` \| `cortex`) |
| `node` | FACT_NODE_EXECUTION | one step of a run | `node_seq` (1-based), `node_name`, `status` (`pass` \| `block` \| `fail` \| `skip`), `latency_ms`, `llm_call_count` |
| `llm_call` | FACT_LLM_CALL | one LLM call | `call_id`, `node_name`, `model`, `prompt_version` (compiled program id, e.g. `live-qa-v2`, or `uncompiled-v3`; feeds DIM_PROMPT), `latency_ms`, `retry_count` (since Stage 12: 1 when a malformed reply was asked again in the same node; the row then covers both calls), `error_count` |
| `retrieval` | FACT_RETRIEVAL | one retrieved chunk | `rank` (1-based), `chunk_id`, `similarity_score`, `cited` (bool), `query_hash` |
| `claim` | FACT_CLAIM_CHECK | one Guardian claim | `claim_seq`, `claim_hash`, `supporting_chunk_id` (null = none), `supported` (bool) |
| `poll_evidence` | FACT_POLL_EVIDENCE | one option of one poll | `poll_id`, `option`, `response_count`, `is_correct`, `connected_students` |

Values worth knowing:
- Question path nodes, in order (`node_seq`): `retrieval`, `analyst`, `responder`,
  `guardian`, `validator` (skipped nodes still get a row with `skip`). Since Stage 12
  retrieval runs first, also for questions the Analyst then blocks. Poll path: `threshold_check`,
  `decide_poll`, `explanation_lookup`; no LLM.
- `escalation_reason`: `out_of_scope` comes from the Analyst (the first step); `low_confidence`, `unsupported`, `llm_error` come after it.
- `deciding_node`: the first node that blocked or failed, else `validator` (question)
  or `decide_poll` (poll).
- `similarity_score`: cosine from Cortex Search; word overlap in mock runs, where
  `model` is `mock`. Filter `backend = 'mock'` out of real analysis.
- `chunk_id` looks like `<source>-p<NN>-c<N>`; the part before `-c` is the page or slide
  id (`l1-slides-p03`, `l1-pdf-p02`), the part before `-p` the source file.
- Nulls are JSON `null`. Timestamps are UTC with `Z`.

Example (`run`):

```json
{"schema_version": "v2-draft", "run_id": "dec-5e6f7a8b", "session_id": "session-001",
 "created_at": "2026-10-22T18:31:09Z", "record_type": "run", "path": "question",
 "lesson_id": "dbt-basics-01", "input_ref": "evt-123", "segment_id": "seg-01",
 "misconception_id": null, "remediation_id": null, "final_action": "answer",
 "escalation_reason": null, "deciding_node": "validator",
 "started_at": "2026-10-22T18:31:05.120Z", "ended_at": "2026-10-22T18:31:09.480Z",
 "latency_ms": 4360, "llm_call_count": 3, "confidence": 0.84, "backend": "cortex"}
```

## 5. Decision log (`decision_log.jsonl`)

```json
{"schema_version": "v2-draft", "created_at": "...", "lesson_id": "...",
 "decision": {"decision_id": "dec-...", "session_id": "...", "path": "question" | "poll",
              "action": "...", "poll_id": null, "option": null, "misconception_id": null,
              "remediation_id": null, "remediation_text": null, "show_slide": null,
              "correct_option": null, "answer_text": "...", "citations": ["..."],
              "escalation_reason": null, "confidence": 0.84},
 "question": {"session_id": "...", "event_id": "...", "lesson_id": "...",
              "anonymous_learner_id": "...", "objective_id": "...",
              "question_text": "...", "submitted_at": "..."},
 "poll_evidence": null}
```

A question entry has `question` and `poll_evidence: null`; a poll entry the other way
round (`poll_evidence` = the counts the front end sent: `connected_students`,
`answers_received`, `option_counts`, `correct_option`, ...). This is the only place with
question and answer text, escalation reasons with their question, and the explanation
text that was played. `anonymous_learner_id` is a pseudonym from the front end.

## 6. Prep data (`lessons/<lesson_id>/`)

Prep runs are not in the trace. If the model or the report needs content quality:

- `manifest.json`: every generated item has a `status`: `ok`, `ok_after_retry`,
  `fallback`, `dropped`. Items: `slides.<slide_id>` (spoken scripts),
  `segments[].questions.<poll_id>` (polls; `active_poll` is the one used),
  `remediations.<id>` (wrong-option explanations). A wrong option with no explanation
  is a wrong option of a non-dropped poll that is missing from that poll's
  `known_wrong`; if it triggers in class the decision is `reveal`.
- `generation_report.json`: `backend`, `seconds`, `llm_calls`, `poll_count`,
  `prompt_version` (prep program id; missing in runs before 2026-11-06), `items` (one
  per generated item: `item` such as `script <slide_id>`, `poll <poll_id> <segment>`,
  `explanation <poll_id> <option>`; `status`; `attempts` with outcome and Guardian
  result; `detail`; `citations`), and `summary` per item kind.

## 7. What is yours to decide

Your ingest API (shape, trigger with Sai), how the zip gets into Snowflake, table and
model names, whether prep data enters the model, dbt tests, and the post-class report
(deferred; the text it needs is in the decision log). The agent service never writes
into your stages or tables.

Where your code goes (suggestion):
- A top-level `pipeline/` folder (e.g. `pipeline/ingest/` for the API, `pipeline/dbt/`),
  with its own dependency file; the root `pyproject.toml` is the agent part's.
- Talk to the agent service over HTTP only (no `import classpilot`), so the export API
  is the whole interface. Its URL goes into your config (locally
  `http://localhost:8000`).
- Your Snowflake credentials go into the gitignored `.env` under your own prefix (e.g.
  `PIPELINE_SNOWFLAKE_*`), with your own role and schema; add placeholders to
  `.env.example`.
- When you start, add `.claude/rules/pipeline.md` and your row in `CLAUDE.md` (shared
  files: through a pull request). The shared rules there apply (public repo, no
  credentials; ask before running anything that uses Snowflake credits).

## 8. Reference

- Record models: `src/classpilot/contracts/trace.py`; live shapes:
  `src/classpilot/contracts/live.py`; manifest: `src/classpilot/contracts/manifest.py`
- Fact list and agreed removals: `docs/v2/IMPLEMENTATION_NOTES.md` section 6.3
- Open questions: `interface_questions.md` (decision history: its git log)
