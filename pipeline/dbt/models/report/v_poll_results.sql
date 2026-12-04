-- v1: one row per option of each poll decision. Column list is the interface: do not change without notice.
select
    p.session_id,
    p.run_id                                                  as decision_id,
    r.lesson_id,
    r.segment_id,
    p.poll_id,
    p.option,
    p.response_count,
    (p.response_count / nullif(d.answers_received, 0))::float as response_pct,
    p.is_correct,
    p.connected_students,
    d.answers_received,
    r.final_action,
    r.misconception_id,
    r.remediation_id,
    d.remediation_text
from {{ ref('fact_poll_evidence') }} p
join {{ ref('fact_pipeline_run') }} r
  on r.run_id = p.run_id and r.session_id = p.session_id
left join {{ ref('dim_decision') }} d
  on d.decision_id = p.run_id and d.session_id = p.session_id
