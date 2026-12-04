-- Each poll decision has exactly one correct option.
select session_id, run_id, poll_id, count_if(is_correct) as correct_options
from {{ ref('fact_poll_evidence') }}
group by session_id, run_id, poll_id
having count_if(is_correct) <> 1
