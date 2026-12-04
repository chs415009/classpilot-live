-- One row per decision (traces.jsonl, record_type = run)
select
    raw:run_id::varchar                               as run_id,
    session_id,
    raw:lesson_id::varchar                            as lesson_id,
    raw:path::varchar                                 as path,
    raw:input_ref::varchar                            as input_ref,
    raw:segment_id::varchar                           as segment_id,
    raw:misconception_id::varchar                     as misconception_id,
    raw:remediation_id::varchar                       as remediation_id,
    raw:final_action::varchar                         as final_action,
    raw:escalation_reason::varchar                    as escalation_reason,
    raw:deciding_node::varchar                        as deciding_node,
    try_to_timestamp_ntz(raw:started_at::varchar)     as started_at,
    try_to_timestamp_ntz(raw:ended_at::varchar)       as ended_at,
    raw:latency_ms::number                            as latency_ms,
    raw:llm_call_count::number                        as llm_call_count,
    raw:confidence::float                             as confidence,
    raw:backend::varchar                              as backend
from {{ source('bronze', 'raw_session_files') }}
where file_name = 'sessions/' || session_id || '/traces.jsonl'
  and raw:record_type::varchar = 'run'
