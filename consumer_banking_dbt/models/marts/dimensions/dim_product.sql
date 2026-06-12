-- dim_product
-- Grain:   one row per banking product
-- Purpose: product catalog with family, terms, and pricing references used to
--          classify accounts and drive product-level reporting.

{{ config(materialized='table') }}

with products as (
    select * from {{ ref('stg_products') }}
),

final as (
    select
        {{ dbt_utils.generate_surrogate_key(['product_id']) }} as product_key,
        product_id,
        product_name,
        product_family,        -- deposit / lending / card
        product_category,      -- checking / savings / cd / mortgage / personal_loan / credit_card
        base_interest_rate,
        rate_type,             -- fixed / variable
        fee_schedule_code,
        is_active
    from products
)

select * from final
