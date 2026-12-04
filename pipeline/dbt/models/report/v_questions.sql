-- v1: one row per question decision. Column list is the interface: do not change without notice.
select
    r.session_id,
    r.run_id                            as decision_id,
    r.lesson_id,
    r.segment_id,
    d.objective_id,
    coalesce(d.event_id, r.input_ref)   as event_id,
    d.anonymous_learner_id,
    d.question_text,
    d.submitted_at,
    r.final_action,
    d.answer_text,
    d.citations,
    r.escalation_reason,
    r.deciding_node,
    r.confidence,
    r.latency_ms,
    r.llm_call_count,
    r.backend
from {{ ref('fact_pipeline_run') }} r
left join {{ ref('dim_decision') }} d
  on d.decision_id = r.run_id and d.session_id = r.session_id
where r.path = 'question'
