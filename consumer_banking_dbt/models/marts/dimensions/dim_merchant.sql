-- dim_merchant
-- Grain:   one row per merchant
-- Purpose: merchant dimension for card-spend analytics, including MCC category
--          used to classify consumer spending.

{{ config(materialized='table') }}

with merchants as (
    select * from {{ ref('stg_merchants') }}
),

final as (
    select
        {{ dbt_utils.generate_surrogate_key(['merchant_id']) }} as merchant_key,
        merchant_id,
        merchant_name,
        mcc_code,              -- merchant category code
        mcc_description,       -- grocery / travel / dining / ...
        merchant_city,
        merchant_state,
        merchant_country
    from merchants
)

select * from final
