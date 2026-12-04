-- Every escalation states why.
select session_id, run_id
from {{ ref('fact_pipeline_run') }}
where final_action = 'escalate' and escalation_reason is null
