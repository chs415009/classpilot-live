-- Poll evidence always belongs to a poll run.
select p.session_id, p.run_id
from {{ ref('fact_poll_evidence') }} p
left join {{ ref('fact_pipeline_run') }} r
  on r.run_id = p.run_id and r.session_id = p.session_id
where r.run_id is null or r.path <> 'poll'
