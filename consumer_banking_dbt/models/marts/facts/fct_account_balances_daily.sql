-- fct_account_balances_daily
-- Grain:   one row per account per day (periodic snapshot fact)
-- Purpose: end-of-day balance snapshot. Backbone for average-daily-balance,
--          total-deposit, and balance-trend KPIs.
-- Note:    high-volume in production; this would typically be an incremental model.

{{ config(materialized='table') }}

with balances as (
    select * from {{ ref('stg_account_balances') }}
)

select
    {{ dbt_utils.generate_surrogate_key(['account_id', 'balance_date']) }} as account_balance_key,
    {{ dbt_utils.generate_surrogate_key(['account_id']) }}                 as account_key,
    {{ dbt_utils.generate_surrogate_key(['customer_id']) }}                as customer_key,
    {{ dbt_utils.generate_surrogate_key(['product_id']) }}                 as product_key,
    cast(strftime(balance_date, '%Y%m%d') as integer)                      as date_key,
    balance_date,
    ledger_balance,
    available_balance,
    accrued_interest,
    currency_code
from balances
