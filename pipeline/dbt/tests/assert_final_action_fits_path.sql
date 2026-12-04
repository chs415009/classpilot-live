-- A question ends in answer/escalate; a poll in explain/reveal.
select session_id, run_id, path, final_action
from {{ ref('fact_pipeline_run') }}
where (path = 'question' and final_action not in ('answer', 'escalate'))
   or (path = 'poll'     and final_action not in ('explain', 'reveal'))
