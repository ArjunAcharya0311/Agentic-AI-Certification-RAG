-- fct_service_interactions
-- Grain:   one row per customer service interaction (atomic event fact)
-- Purpose: records customer contacts (call, complaint, branch visit, chat) for
--          service-quality and complaint KPIs.

{{ config(materialized='table') }}

with interactions as (
    select * from {{ ref('stg_interactions') }}
)

select
    {{ dbt_utils.generate_surrogate_key(['interaction_id']) }} as interaction_key,
    interaction_id,
    {{ dbt_utils.generate_surrogate_key(['customer_id']) }}   as customer_key,
    {{ dbt_utils.generate_surrogate_key(['channel_id']) }}    as channel_key,
    {{ dbt_utils.generate_surrogate_key(['employee_id']) }}   as employee_key,
    cast(strftime(interaction_ts, '%Y%m%d') as integer)       as date_key,
    interaction_ts,
    interaction_type,          -- inquiry / complaint / service_request / dispute
    interaction_reason,
    is_complaint,
    is_resolved,
    resolution_time_minutes,
    satisfaction_score
from interactions
