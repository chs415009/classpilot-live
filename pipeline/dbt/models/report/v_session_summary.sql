-- v1: one row per session and lesson. Column list is the interface: do not change without notice.
select
    r.session_id,
    r.lesson_id,
    s.exported_at,
    count_if(r.path = 'question')                                   as question_count,
    count_if(r.path = 'question' and r.final_action = 'answer')     as answered_count,
    count_if(r.path = 'question' and r.final_action = 'escalate')   as escalated_count,
    count_if(r.path = 'poll')                                       as poll_count,
    count_if(r.path = 'poll' and r.final_action = 'explain')        as explain_count,
    count_if(r.path = 'poll' and r.final_action = 'reveal')         as reveal_count,
    round(avg(iff(r.path = 'question', r.latency_ms, null)))::number as avg_question_latency_ms,
    avg(iff(r.path = 'question', r.confidence, null))::float        as avg_confidence,
    sum(r.llm_call_count)                                           as llm_call_count,
    iff(count(distinct r.backend) > 1, 'mixed', max(r.backend))     as backend
from {{ ref('fact_pipeline_run') }} r
left join {{ ref('dim_session') }} s on s.session_id = r.session_id
group by r.session_id, r.lesson_id, s.exported_at
