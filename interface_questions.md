# Interface questions for the team

Open questions about what one part reads from or sends to another (manifest, HTTP API,
decision and trace records, Snowflake object names). Add a new item at the bottom, or
write under an item to answer it or reopen it.

What is already decided lives in the handoff notes, with the exact shapes:
- Front end / live backend (Sai): `docs/agent/handoff/FRONTEND_HANDOFF.md`
- Data pipeline (Yaksha): `docs/agent/handoff/PIPELINE_HANDOFF.md`

Decided items Q-13 to Q-22 (manifest, poll and question endpoints, decision values,
escalation, prep API, trace records, session export) were removed from this file on
2026-11-29 because the handoff notes cover them; code comments that cite a Q number refer
to that history (`git log -p interface_questions.md`).

Status: `open` (needs another part's input) · `decided` (agent side; reopen by writing
under it) · `deferred`.

---

## Q-18 Front-end origin and bundle contents
**open** · Sai
- What origin will the front end run on? It goes into `service.cors_origins` (now
  `http://localhost:3000`, `http://localhost:5173`).
- Is anything missing from the lesson bundle (`manifest.json` + `slides/*.png`)?

## Q-20 Post-class report
**deferred** · Sai, Yaksha
- Not built for now. Who builds it, and from which tables, is decided later. The agent
  data it can use is already in the session export (decision log with question and
  answer text, traces, manifest statuses).

## Q-22 Loading the session export
**open** · Yaksha, Sai
- Trigger: Sai calls the ingest API when class ends (`POST /ingest` with `session_id`).
  API shape: `pipeline/README.md`. Sai, please confirm.