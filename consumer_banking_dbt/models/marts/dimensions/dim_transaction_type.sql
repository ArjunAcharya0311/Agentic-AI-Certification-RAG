-- dim_transaction_type
-- Grain:   one row per transaction type
-- Purpose: reference dimension categorizing transactions (deposit, withdrawal,
--          transfer, fee, interest, purchase) and their accounting direction.

{{ config(materialized='table') }}

with transaction_types as (
    select * from {{ ref('stg_transaction_types') }}
),

final as (
    select
        {{ dbt_utils.generate_surrogate_key(['transaction_type_id']) }} as transaction_type_key,
        transaction_type_id,
        transaction_type_name,
        transaction_category,    -- deposit / withdrawal / transfer / fee / interest / purchase
        direction,               -- credit / debit
        is_fee,
        is_interest
    from transaction_types
)

select * from final
