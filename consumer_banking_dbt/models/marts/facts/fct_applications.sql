-- fct_applications
-- Grain:   one row per product/loan application (accumulating snapshot fact)
-- Purpose: tracks each application across its lifecycle milestones
--          (submitted -> reviewed -> decisioned -> funded). Source for the
--          acquisition-funnel and approval-rate KPIs.

{{ config(materialized='table') }}

with applications as (
    select * from {{ ref('stg_applications') }}
)

select
    {{ dbt_utils.generate_surrogate_key(['application_id']) }} as application_key,
    application_id,
    {{ dbt_utils.generate_surrogate_key(['customer_id']) }}   as customer_key,
    {{ dbt_utils.generate_surrogate_key(['product_id']) }}    as product_key,
    {{ dbt_utils.generate_surrogate_key(['channel_id']) }}    as channel_key,
    {{ dbt_utils.generate_surrogate_key(['branch_id']) }}     as branch_key,
    -- milestone dates (accumulating snapshot)
    submitted_date,
    reviewed_date,
    decision_date,
    funded_date,
    -- lag measures between milestones
    date_diff('day', submitted_date, decision_date)          as days_to_decision,
    date_diff('day', decision_date, funded_date)             as days_to_funding,
    application_status,        -- submitted / in_review / approved / declined / funded / withdrawn
    requested_amount,
    approved_amount,
    funded_amount,
    decline_reason
from applications
