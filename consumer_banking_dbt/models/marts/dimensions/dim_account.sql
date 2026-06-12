-- dim_account
-- Grain:   one row per account (current state)
-- Purpose: conformed account dimension. Account type, product linkage, status, and
--          open/close lifecycle dates for all account- and balance-level facts.

{{ config(materialized='table') }}

with accounts as (
    select * from {{ ref('stg_accounts') }}
),

final as (
    select
        {{ dbt_utils.generate_surrogate_key(['account_id']) }}                       as account_key,
        account_id,
        {{ dbt_utils.generate_surrogate_key(['customer_id']) }}                      as customer_key,
        {{ dbt_utils.generate_surrogate_key(['product_id']) }}                       as product_key,
        account_type,            -- checking / savings / cd / credit_card / loan / mortgage
        account_subtype,
        account_status,          -- open / dormant / closed / charged_off
        currency_code,
        open_date,
        close_date,
        date_diff('month', open_date, coalesce(close_date, current_date))            as account_age_months,
        is_active
    from accounts
)

select * from final
