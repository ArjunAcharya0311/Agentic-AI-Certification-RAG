-- fct_loan_balances_monthly
-- Grain:   one row per loan account per month (periodic snapshot fact)
-- Purpose: month-end loan position -- principal, interest, remaining balance, and
--          delinquency status. Drives the credit-risk and lending-portfolio KPIs.

{{ config(materialized='table') }}

with loan_balances as (
    select * from {{ ref('stg_loan_balances') }}
)

select
    {{ dbt_utils.generate_surrogate_key(['account_id', 'snapshot_month']) }} as loan_balance_key,
    {{ dbt_utils.generate_surrogate_key(['account_id']) }}                   as account_key,
    {{ dbt_utils.generate_surrogate_key(['customer_id']) }}                  as customer_key,
    {{ dbt_utils.generate_surrogate_key(['product_id']) }}                   as product_key,
    cast(strftime(snapshot_month, '%Y%m%d') as integer)                      as date_key,
    snapshot_month,
    original_principal,
    outstanding_principal,
    interest_accrued,
    scheduled_payment_amount,
    days_past_due,
    case
        when days_past_due = 0               then 'current'
        when days_past_due between 1 and 29  then '1-29'
        when days_past_due between 30 and 59 then '30-59'
        when days_past_due between 60 and 89 then '60-89'
        else '90+'
    end                                                  as delinquency_bucket,
    case when days_past_due >= 90 then true else false end as is_non_performing,
    interest_rate
from loan_balances
