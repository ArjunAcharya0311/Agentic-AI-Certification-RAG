-- dim_channel
-- Grain:   one row per interaction channel
-- Purpose: channel dimension (branch, ATM, online, mobile, call center, POS) that
--          enables channel-mix and digital-adoption analysis.

{{ config(materialized='table') }}

with channels as (
    select * from {{ ref('stg_channels') }}
),

final as (
    select
        {{ dbt_utils.generate_surrogate_key(['channel_id']) }} as channel_key,
        channel_id,
        channel_name,          -- branch / atm / online / mobile / call_center / pos
        channel_group,         -- physical / digital / assisted
        is_digital
    from channels
)

select * from final
