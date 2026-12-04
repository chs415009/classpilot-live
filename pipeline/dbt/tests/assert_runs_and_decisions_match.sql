-- Every run has its decision text and every decision text has its run (run_id = decision_id).
select r.session_id, r.run_id as id, 'run without decision text' as problem
from {{ ref('fact_pipeline_run') }} r
left join {{ ref('dim_decision') }} d
  on d.decision_id = r.run_id and d.session_id = r.session_id
where d.decision_id is null
union all
select d.session_id, d.decision_id, 'decision text without run'
from {{ ref('dim_decision') }} d
left join {{ ref('fact_pipeline_run') }} r
  on r.run_id = d.decision_id and r.session_id = d.session_id
where r.run_id is null
