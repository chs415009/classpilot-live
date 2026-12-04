-- Loaded counts match the top-level counts in export.json (skipped where a count is missing).
with exported as (
    select session_id,
           raw:decisions::number      as decisions,
           raw:questions::number      as questions,
           raw:polls::number          as polls,
           raw:trace_records::number  as trace_records
    from {{ source('bronze', 'raw_session_files') }}
    where file_name = 'sessions/' || session_id || '/export.json'
),
loaded as (
    select session_id,
           count(*)                      as decisions,
           count_if(path = 'question')   as questions,
           count_if(path = 'poll')       as polls
    from {{ ref('fact_pipeline_run') }}
    group by session_id
),
trace_lines as (
    select session_id, count(*) as trace_records
    from {{ source('bronze', 'raw_session_files') }}
    where file_name = 'sessions/' || session_id || '/traces.jsonl'
    group by session_id
)
select e.session_id,
       e.decisions, coalesce(l.decisions, 0) as loaded_decisions,
       e.questions, coalesce(l.questions, 0) as loaded_questions,
       e.polls,     coalesce(l.polls, 0)     as loaded_polls,
       e.trace_records, coalesce(t.trace_records, 0) as bronze_trace_records
from exported e
left join loaded l      on l.session_id = e.session_id
left join trace_lines t on t.session_id = e.session_id
where (e.decisions     is not null and e.decisions     <> coalesce(l.decisions, 0))
   or (e.questions     is not null and e.questions     <> coalesce(l.questions, 0))
   or (e.polls         is not null and e.polls         <> coalesce(l.polls, 0))
   or (e.trace_records is not null and e.trace_records <> coalesce(t.trace_records, 0))
