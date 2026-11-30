# ClassPilot Live

ClassPilot Live runs a class session when the professor is unavailable. Before class it
turns uploaded slides and readings into a spoken script per slide, polls, and an
explanation for every wrong poll option, all checked against the materials. In class it
answers students' private questions from the materials (or passes them to the
professor) and plays the explanation when many students pick the same wrong option.

This repo holds the agent part: the prep service, parse layer, generators, live Q&A and
poll endpoints, and trace records (FastAPI + LangGraph + DSPy + Snowflake Cortex). The
front end, live backend, and data pipeline live elsewhere.

## Quick start

Python 3.12. Everything runs offline in mock mode (the default); no Snowflake account is
needed.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Run the service

```bash
uvicorn classpilot.service.app:create_app --factory --port 8000   # BACKEND=mock by default
```

API docs and a try-it page: http://localhost:8000/docs. A full prep from upload to
bundle:

```bash
L=lesson-demo
curl -X POST localhost:8000/lessons -H 'content-type: application/json' -d "{\"lesson_id\":\"$L\"}"
curl -X POST localhost:8000/lessons/$L/files -F kind=slides -F file=@deck.pptx
curl -X POST localhost:8000/lessons/$L/files -F kind=reference -F file=@reading.pdf
curl -X POST localhost:8000/lessons/$L/process -H 'content-type: application/json' -d '{"poll_count":5}'
curl localhost:8000/jobs/<job_id>                 # step and progress
curl -o $L.zip localhost:8000/lessons/$L/bundle   # manifest + slide images
```

Field shapes, live calls (`POST /questions`, `POST /polls/result`), and the session
export are in the handoff notes (see Docs). Service data goes to `outputs/service/`.

## Tests and checks

```bash
pytest                                   # always mock, never calls Snowflake
ruff check . && ruff format --check .
scripts/check_secrets.sh --history       # required before every push
```

## Prep from the command line

PPTX to PDF runs in a LibreOffice Docker image; without it, PDF slides and references
still work and the LibreOffice tests are skipped.

```bash
scripts/libreoffice/build.sh             # once

# whole pipeline: convert -> parse -> chunk -> generate -> check -> manifest
python -m classpilot.cli prep run --lesson l1 deck.pptx --ref reading.pdf

# or step by step
python -m classpilot.cli prep convert deck.pptx --ref reading.pdf
python -m classpilot.cli prep parse --lesson l1 deck.pptx --ref reading.pdf
python -m classpilot.cli prep generate --lesson l1 --poll-count 3
python -m classpilot.cli prep check --lesson l1
```

Output goes to `outputs/cli/` (gitignored); `prep/<lesson>/review.md` is the sheet to
read.

## Dev runs on real lessons

Each lesson is a local folder (gitignored, real course content):

```
materials/lessons/<lesson_id>/
  slides/               *.pptx | *.pdf
  refs/                 *.pdf | *.docx
  test_questions.json   fixed test questions
  lesson.yaml           optional: title, poll_count
```

```bash
python -m classpilot.cli dev --list                  # lesson folders, last run
python -m classpilot.cli dev l1                      # prep + test questions, mock
python -m classpilot.cli dev l1 --skip-prep          # test questions only
open outputs/dev/index.html                          # every run, newest first
```

Each run writes a `report.html` with the scripts, polls, explanations, and test question
results. The test question format, eval, and DSPy commands are in
`docs/agent/DEVELOPMENT.md`.

## Cortex backend (optional)

Account-specific values go only into `.env` (copy `.env.example`); never commit them.
Every SQL file is a template: `scripts/run_sql.py` fills in the names from `.env` and
`config/settings.yaml` and prints the SQL, so a new account needs only a new `.env`.
Data does not move between accounts: parse each lesson again on the new one.

1. Create a key pair in a folder outside the repo:
   ```bash
   mkdir -p <KEY_DIR> && cd <KEY_DIR>
   openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -out rsa_key.p8 -nocrypt
   chmod 600 rsa_key.p8
   ```
2. `cp .env.example .env` and fill in the account identifier (step 3 shows it), your
   Snowsight login (`SNOWFLAKE_LOGIN_USER`), and the key path; keep or change the
   object names. Then `pip install -e ".[dev,snowflake]"`.
3. `python scripts/run_sql.py sql/00_check_account.sql`, paste the output into
   Snowsight (ACCOUNTADMIN), and run it one statement at a time. Trial accounts need a
   credit card added before AI features work. LLM calls may need cross-region inference
   (see the file).
4. `python scripts/run_sql.py sql/01_setup_objects.sql` (the public key comes from the
   key file), paste the output into Snowsight (ACCOUNTADMIN), run it, then
   `python scripts/smoke_test.py`.
5. Create the parse objects and, after the first lesson is parsed, the search service.
   These run from Python with `--execute`, after you review the printed SQL:
   ```bash
   python scripts/run_sql.py sql/04_parse_objects.sql              # review, then --execute
   python -m classpilot.cli prep parse --backend cortex --lesson l1 deck.pptx --ref reading.pdf
   python scripts/run_sql.py sql/05_search_service_v2.sql          # once, after the first chunks
   python scripts/smoke_test.py --search l1 "what is a stack"
   ```

Then run anything above with `BACKEND=cortex` (or `--backend cortex`). The search
service costs credits while it runs:

```bash
python scripts/search_service.py status|resume|suspend   # suspend after every live run
```

This is a shared account: ask before any Cortex run. Cost readings:
`sql/probes/cost_reading.sql` (Snowsight, ACCOUNTADMIN).

## Configuration

All settings (models, compiled programs, thresholds, retries, timeouts, object names,
CORS origins) are in `config/settings.yaml`, each with a comment. A YAML file named in
`CLASSPILOT_SETTINGS_OVERRIDE` overrides some of them for one run.

## Docs

| File | What |
|---|---|
| `docs/agent/handoff/FRONTEND_HANDOFF.md` | For the front end and live backend: API, manifest, bundle |
| `docs/agent/handoff/PIPELINE_HANDOFF.md` | For the data pipeline: trace records, decision log, session export |
| `interface_questions.md` | Open questions between parts |
| `docs/v2/CLASSPILOT_BEHAVIOR.md` | What the system must do |
| `docs/v2/IMPLEMENTATION_NOTES.md` | How it is built: components, manifest, records, decisions |
| `docs/v2/STAGES.md` | Stage plan and status |
| `docs/agent/DEVELOPMENT.md` | Agent part: outputs, test questions, eval, DSPy experiments |
| `docs/agent/note.md` | Agent part dev log: changes, findings, results per stage |
