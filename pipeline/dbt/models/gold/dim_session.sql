-- One row per session export (export.json)
select
    session_id,
    raw:schema_version::varchar                       as schema_version,
    try_to_timestamp_ntz(raw:exported_at::varchar)    as exported_at,
    loaded_at
from {{ source('bronze', 'raw_session_files') }}
where file_name = 'sessions/' || session_id || '/export.json'
