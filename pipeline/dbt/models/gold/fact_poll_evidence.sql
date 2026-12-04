-- One row per option of one poll (traces.jsonl, record_type = poll_evidence)
select
    raw:run_id::varchar               as run_id,
    session_id,
    raw:poll_id::varchar              as poll_id,
    raw:option::varchar               as option,
    raw:response_count::number        as response_count,
    raw:is_correct::boolean           as is_correct,
    raw:connected_students::number    as connected_students
from {{ source('bronze', 'raw_session_files') }}
where file_name = 'sessions/' || session_id || '/traces.jsonl'
  and raw:record_type::varchar = 'poll_evidence'
