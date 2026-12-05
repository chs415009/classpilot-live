# Agent service: handoff for the front end and live backend

For Sai. This is what the agent service (prep, live Q&A, poll rule) gives you and what
it expects from you. The interface is kept small on purpose: everything about the UI,
Redis, WebSocket, TTS, timing, and how you store things is your choice.

Status: works end to end, mock and Cortex. Field names are drafts (`v2-draft`); this note is
the decided interface. Open questions for you are in `interface_questions.md` (Q-18). If
something does not fit your design, tell Han-Sheng; renames are cheap.

## Endpoints at a glance

| When | Call | What it does |
|---|---|---|
| any time | `GET /health` | `{"status": "ok", "backend": "cortex"}`; shows mock or real |
| before class | `POST /lessons` | create a lesson |
| before class | `POST /lessons/{id}/files` | upload slides (pptx/pdf) or a reading (pdf/docx) |
| before class | `POST /lessons/{id}/process` | start prep; returns a `job_id` |
| before class | `GET /jobs/{job_id}` | prep progress; poll every 1-2 s until `done` |
| before class | `GET /lessons/{id}/bundle` | zip with the manifest and slide images |
| in class | `POST /questions` | one student question -> answer or escalate |
| in class | `POST /polls/result` | one closed poll -> explain or reveal |
| after class | `POST :8100/ingest` | pipeline loads the session into Snowflake (section 5) |
| after class | `GET /sessions/{id}/report` | the post-class report as JSON (section 5) |

The service keeps no live state for you (no Redis, WebSocket, or session start/end):
each live call is one HTTP request and one decision. After class, the report endpoint
gives you the session's data for the professor's report (section 5). Every field, with
"Try it out", is on the docs page: http://localhost:8000/docs.

## 1. Run it

One machine runs everything: the agent service (port 8000) and the pipeline's ingest
API (port 8100), both from this repo, both reading the same `.env`.

Han-Sheng sends you these privately; **never commit or paste them** (the repo is
public): the `.env` lines, three key files (`.p8`: agent, pipeline, dbt), and
`materials.zip` (lessons L1-L4).

Once:

1. Put the three keys **outside the repo**, e.g. `C:/Users/<you>/.snowflake/`.
2. Put `.env` in the repo root (gitignored) and set the three key paths:
   `SNOWFLAKE_PRIVATE_KEY_FILE`, `PIPELINE_SNOWFLAKE_PRIVATE_KEY_FILE`,
   `PIPELINE_DBT_PRIVATE_KEY_FILE` (Windows: forward slashes).
3. Agent service: install and check the connection.
   ```bash
   python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
   pip install -e ".[dev,snowflake]"
   python scripts/smoke_test.py                         # ends with "Smoke test passed."
   ```
4. Pipeline: its own venv (other dependencies), then check dbt.
   ```bash
   python3 -m venv .venv-pipeline                       # Python 3.12
   .venv-pipeline/bin/pip install -r pipeline/requirements.txt
   #   Windows: .venv-pipeline\Scripts\pip install -r pipeline/requirements.txt
   .venv-pipeline/bin/python pipeline/dbt/run_dbt.py debug   # ends with "All checks passed!"
   ```
5. PPTX slides are converted in Docker: install Docker Desktop and build the image once.
   Docker must be running whenever you process a PPTX.
   ```bash
   scripts/libreoffice/build.sh      # Windows without bash: docker build -t classpilot-libreoffice:1 scripts/libreoffice
   ```

Every time (from the repo root, each service in its own terminal):

```bash
python scripts/search_service.py resume       # before processing or a class (.venv)
BACKEND=cortex uvicorn classpilot.service.app:create_app --factory --port 8000
#   Windows PowerShell: $env:BACKEND="cortex"; uvicorn classpilot.service.app:create_app --factory --port 8000
.venv-pipeline/bin/uvicorn pipeline.ingest.app:app --port 8100
#   Windows: .venv-pipeline\Scripts\uvicorn pipeline.ingest.app:app --port 8100
curl localhost:8000/health                    # must show "backend": "cortex"
curl localhost:8100/health                    # "agent_url": "http://localhost:8000"
python scripts/search_service.py suspend      # when you are done, every time
```

- Without `BACKEND=cortex` in the shell (a line in `.env` is not read), the service runs
  in mock mode: the flow works but the agent does nothing real.
- If the search service is not resumed, nothing errors, but prep writes worse content
  and every question comes back `escalate` (`llm_error`).

**Try it** with the lessons in `materials.zip` (unzip outside the repo or into the
gitignored `materials/`), ideally from your own service: `POST /lessons` -> upload
`L1_slides.pptx` (`kind=slides`) and `L1_ref.pdf` (`kind=reference`) -> `process` ->
poll `/jobs` -> `bundle`, then `POST /questions` with `"lesson_id"` set.
The account is shared: one `process` is about 8-9 minutes and 100 LLM calls, so run
each lesson once or twice.

CORS: allowed origins are `service.cors_origins` in `config/settings.yaml`
(now `http://localhost:3000` and `http://localhost:5173`). Add yours there.

## 2. Before class

**Create, upload, process.** Errors are always `{"detail": "<message>"}`.

| Call | Body | Success | Errors |
|---|---|---|---|
| `POST /lessons` | `{"lesson_id"?: "info6205-l1", "title"?: "..."}` (id: lowercase, digits, `-`; generated if left out) | 201 `Lesson` | 409 id exists |
| `POST /lessons/{id}/files` | multipart: `kind` = `slides` or `reference`, `file` | 201 `LessonFile` | 404, 413 over 100 MB, 415 wrong type |
| `POST /lessons/{id}/process` | `{"poll_count"?: 0-20}` (default 5) | 202 `{job_id, lesson_id, status}` | 409 no slides, or a job is running |
| `GET /jobs/{job_id}` | | 200 `Job` | 404 |

`Job` has `status` (`queued | running | done | failed`), `step` (`queued, converting,
uploading, parsing, chunking, generating, checking, assembling, done`), `progress`
(`{done, total, detail}`, e.g. pages while parsing), `failures` (items that used a
fallback or were dropped; informational), and `error` when failed. Prep of a 14-slide
deck takes about 8-9 minutes on Cortex, seconds in mock. Jobs live in memory: after a
service restart, check `GET /lessons/{id}` (`has_manifest`) instead.

**Get the class content.** `GET /lessons/{id}/bundle` returns a zip with
`manifest.json` and `slides/<slide_id>.png`. Fetch it once after `done` and keep it
wherever you like. (`GET /lessons/{id}/manifest` and
`GET /lessons/{id}/slides/{slide_id}` also exist for single files.)

### What to read in the manifest

```json
{
  "lesson_id": "info6205-l1",
  "params": {"poll_answer_seconds": 60, "min_responses": 5, "wrong_ratio_threshold": 0.6},
  "slides": {
    "l1-slides-p01": {"order": 1, "image_ref": "slides/l1-slides-p01.png",
                      "script": "Welcome ...", "status": "ok"}
  },
  "segments": [{
    "segment_id": "seg-01",
    "objective": "...",
    "slides": ["l1-slides-p01", "l1-slides-p02"],
    "questions": {"q-01": {"text": "...", "options": {"A": "...", "B": "...", "C": "...", "D": "..."},
                           "correct_option": "B", "known_wrong": {...}, "segment": "seg-01",
                           "status": "ok"}},
    "active_poll": "q-01"
  }],
  "misconceptions": {...},
  "remediations": {...}
}
```

You need only:
- `slides`: play them by `order`; show `image_ref` (a path inside the bundle) and read
  `script` with TTS.
- `segments[].slides` and `segments[].active_poll`: after the **last slide of a
  segment**, if `active_poll` is not `null`, run that poll:
  `segments[].questions[active_poll]` gives `text`, `options`, and `correct_option`.
  Answer time is `params.poll_answer_seconds`.
- Ignore every question that is not the `active_poll` (dropped or spare polls stay in
  `questions` for the report; a dropped one may have empty text).
- You do not need `known_wrong`, `misconceptions`, or `remediations`: the poll
  decision returns the explanation to play.

## 3. In class: student questions

`POST /questions`, one per student question.

```json
{"session_id": "session-2026-11-06-a", "event_id": "evt-001", "lesson_id": "info6205-l1",
 "anonymous_learner_id": "learner-017", "objective_id": "seg-01",
 "question_text": "Why do we keep raw data in Bronze?", "submitted_at": "2026-11-06T18:31:05Z"}
```

- `session_id`: you create it, one per class session. The analytics pipeline groups by
  it, so keep it unique and stable for the whole class.
- `event_id`: you create it, unique per question within the session. It is the
  question's identity: sending the same (`session_id`, `event_id`) again returns the
  first decision, runs no LLM, and is not logged twice (also after a service restart;
  a repeat sent while the first is still running waits for it). So retries are safe;
  a new question needs a new `event_id`.
- `objective_id`: optional, the current `segment_id` if you know it.
- `anonymous_learner_id`: any stable pseudonym; never a name or email.

Response: always 200 with a `Decision` (unused fields are `null`):

```json
{"decision_id": "dec-5e6f7a8b", "session_id": "session-2026-11-06-a", "path": "question",
 "action": "answer", "answer_text": "We keep raw data unchanged so we can replay it.",
 "citations": ["l1-slides-p03-c1"], "confidence": 0.84, "escalation_reason": null, ...}
```

- `action: "answer"`: show `answer_text` **only to the student who asked**. `citations`
  are chunk ids; the part before `-c<N>` is the page (`l1-slides-p03` = slide 3,
  `l1-pdf-p02` = page 2 of a reading), if you want to show sources.
- `action: "escalate"`: show a message such as "Good question. It is saved for your
  professor and will be answered after class." `escalation_reason` is one of
  `out_of_scope`, `low_confidence`, `unsupported`, `llm_error`; it
  is for the professor, you do not need to show it.
- An LLM error or timeout is also a 200 `escalate` (`llm_error`), never a 5xx.
- Timing: about 5 s on average in our Cortex test (escalations by the first step take
  1-2 s, the slowest answer 15 s), at most about 30 s (the sum of the per-call
  timeouts). Show a waiting state; set your HTTP client timeout to about 35 s.
- Errors: 404 if the lesson has no manifest; 422 for a malformed body.

Questions are independent, so you can send several at once (queue them in Redis or
not; the service handles concurrent calls).

## 4. In class: polls

When a poll's answer time ends, send the counts once:

```json
{"session_id": "session-2026-11-06-a", "lesson_id": "info6205-l1", "poll_id": "q-01",
 "objective_id": "seg-01", "question_id": "q-01", "snapshot_time": "2026-11-06T18:40:00Z",
 "connected_students": 24, "answers_received": 21,
 "option_counts": {"A": 3, "B": 13, "C": 4, "D": 1}, "correct_option": "B"}
```

(`poll_id` = the `active_poll` id; `question_id` is the same value, kept from the team
README; `correct_option` must equal the manifest's.)

Response, decided by a rule, no LLM, immediate:

- `action: "explain"`: many students picked the same wrong option. Pause the lecture,
  read `remediation_text` with TTS while showing slide `show_slide` (a slide id from
  the manifest), then reveal `correct_option`, then continue where you stopped.
  (`option` is the wrong option being explained.)
- `action: "reveal"`: reveal `correct_option` and continue.

How to pause, show, and resume is yours. Each poll triggers at most once: the same
(`session_id`, `poll_id`) again returns the first decision. Errors: 404 for an unknown
or dropped `poll_id`; 422 if `correct_option` differs from the manifest.

## 5. After class: the report

When the class ends:

```bash
curl -X POST localhost:8100/ingest -H 'content-type: application/json' \
     -d '{"session_id": "<session_id>"}'           # -> {"job_id": "job-…", "status": "queued"}
curl localhost:8100/jobs/<job_id>                   # poll every few s until "done" (~30-60 s)
curl localhost:8000/sessions/<session_id>/report    # the report JSON
```

Ingest job statuses (`queued`, `running`, `done`, `no_data`, `failed`):
`pipeline/README.md`.

**Try it:** prep a lesson, send a few `/questions` and `/polls/result` with one
`session_id`, then run the three calls above with that `session_id`.

`GET /sessions/{session_id}/report` returns the session's report data as JSON; you build
the page. The numbers come from the pipeline's REPORT views, so call it after the
ingest job is `done` (with the mock backend they come from the service's own log).

- 200: the report. The first call builds it (about one LLM call, a few seconds) and
  saves it; later calls return the saved one. `?refresh=true` builds it again (for
  example after a re-ingest).
- 404: the session is not in the report data yet (not ingested).
- 409: a lesson of the session has no manifest in this service.
- 502: the report data could not be read (Snowflake); try again later.

```json
{
  "schema_version": "report-v1",
  "session_id": "session-2026-11-06-a",
  "generated_at": "2026-11-06T20:15:00Z",
  "exported_at": "2026-11-06T19:50:12Z",
  "lessons": [{"lesson_id": "info6205-l1", "title": "Week 1"}],
  "totals": {"question_count": 2, "answered_count": 1, "escalated_count": 1,
             "poll_count": 1, "explain_count": 1, "avg_correct_pct": 0.15},
  "polls": [{
    "poll_id": "q-01", "lesson_id": "info6205-l1", "segment_id": "seg-01",
    "decision_id": "dec-6efe06f3",
    "question": "Which statement matches the slide Three Layers?",
    "options": {"A": "It applies only to spreadsheets",
                "B": "Bronze keeps raw data exactly as it arrived",
                "C": "It is optional and usually skipped", "D": "It was replaced by manual checks"},
    "correct_option": "B", "option_counts": {"A": 15, "B": 3, "C": 1, "D": 1},
    "answers_received": 20, "connected_students": 24, "correct_pct": 0.15,
    "action": "explain", "explained_option": "A",
    "misconception": "The student thinks that it applies only to spreadsheets.",
    "remediation_text": "Bronze keeps raw data exactly as it arrived."
  }],
  "questions": [{
    "decision_id": "dec-1d22377c", "lesson_id": "info6205-l1", "segment_id": null,
    "anonymous_learner_id": "learner-017", "question_text": "When is the parking office open?",
    "submitted_at": "2026-11-06T18:31:05Z", "action": "escalate",
    "answer_text": null, "citations": null, "escalation_reason": "out_of_scope"
  }],
  "summary": {
    "status": "ok",
    "overview": "One poll ran and most students chose the same wrong option...",
    "misconceptions": [{"text": "Many students think ...", "poll_ids": ["q-01"]}],
    "follow_up": [{"text": "A student asked about campus parking ...",
                   "decision_ids": ["dec-1d22377c"]}],
    "model": "mistral-large3"
  }
}
```

- Every number and list is computed by code. `correct_pct` = correct answers /
  `answers_received` (null if nobody answered); `avg_correct_pct` is the mean over polls.
- `polls[]`: `action` is `explain` or `reveal`; `explained_option`, `misconception`,
  and `remediation_text` are set only for `explain`. `option_counts` keys are the option
  letters.
- `questions[]`: `action` is `answer` or `escalate`; `escalation_reason` (escalate
  only) is `out_of_scope | low_confidence | unsupported | llm_error`. The escalated list
  for the professor is `questions` filtered by `action == "escalate"`.
- `summary` is the only LLM-written part: prose that describes the data above. Each
  note carries the `poll_ids` or `decision_ids` it is about (always ids that exist in
  this report), so you can link it. `status`: `ok`; `failed` (LLM error or timeout:
  `overview` null, lists empty; the rest of the report is complete, and the next call
  tries again); `skipped` (no polls and no questions).

**Yours to add** from your own data, keyed by `anonymous_learner_id` (the agent never
sees names): student names, attendance (how many joined, late, left early), session
start and end time, professor name, and per-student poll answers if you keep them.

## 6. What is yours to decide

Anything not listed above: UI, how students join, Redis and WebSocket design, the
"next slide" control, TTS voice and speed, poll timer, whether to queue questions,
where you store the bundle, retries, and the report page's layout.
