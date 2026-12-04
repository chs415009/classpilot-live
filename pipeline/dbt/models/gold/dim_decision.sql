-- One row per decision: the text from decision_log.jsonl
select
    raw:decision.decision_id::varchar                         as decision_id,
    session_id,
    raw:lesson_id::varchar                                    as lesson_id,
    raw:decision.path::varchar                                as path,
    raw:question.event_id::varchar                            as event_id,
    raw:question.anonymous_learner_id::varchar                as anonymous_learner_id,
    raw:question.objective_id::varchar                        as objective_id,
    raw:question.question_text::varchar                       as question_text,
    try_to_timestamp_ntz(raw:question.submitted_at::varchar)  as submitted_at,
    raw:decision.answer_text::varchar                         as answer_text,
    raw:decision.citations::array                             as citations,
    raw:decision.remediation_text::varchar                    as remediation_text,
    raw:poll_evidence.answers_received::number                as answers_received
from {{ source('bronze', 'raw_session_files') }}
where file_name = 'sessions/' || session_id || '/decision_log.jsonl'
