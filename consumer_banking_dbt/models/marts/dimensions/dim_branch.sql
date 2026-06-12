-- dim_branch
-- Grain:   one row per branch / banking location
-- Purpose: geographic and organizational dimension for branch- and region-level
--          performance reporting.

{{ config(materialized='table') }}

with branches as (
    select * from {{ ref('stg_branches') }}
),

final as (
    select
        {{ dbt_utils.generate_surrogate_key(['branch_id']) }} as branch_key,
        branch_id,
        branch_name,
        branch_type,           -- full_service / express / atm_only
        address_line,
        city,
        state,
        postal_code,
        region,
        market,
        opened_date,
        is_active
    from branches
)

select * from final
