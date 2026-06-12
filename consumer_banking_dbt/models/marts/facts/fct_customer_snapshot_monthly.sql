-- fct_customer_snapshot_monthly
-- Grain:   one row per customer per month (periodic snapshot fact)
-- Purpose: monthly relationship-level summary -- total balances, product holdings,
--          and attrition flag. Powers customer KPIs (cross-sell, attrition, value).
-- Note:    typically built from an intermediate model aggregating balances; the
--          stg_customer_monthly ref is a placeholder for that upstream rollup.

{{ config(materialized='table') }}

with customer_month as (
    select * from {{ ref('stg_customer_monthly') }}
)

select
    {{ dbt_utils.generate_surrogate_key(['customer_id', 'snapshot_month']) }} as customer_snapshot_key,
    {{ dbt_utils.generate_surrogate_key(['customer_id']) }}                   as customer_key,
    cast(strftime(snapshot_month, '%Y%m%d') as integer)                       as date_key,
    snapshot_month,
    total_deposit_balance,
    total_loan_balance,
    total_relationship_balance,
    deposit_account_count,
    loan_account_count,
    product_holding_count,
    is_active,
    is_attrited
from customer_month
