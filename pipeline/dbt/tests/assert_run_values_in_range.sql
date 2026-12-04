-- Confidence is between 0 and 1; latencies are not negative.
select session_id, run_id, confidence, latency_ms
from {{ ref('fact_pipeline_run') }}
where confidence < 0 or confidence > 1 or latency_ms < 0
