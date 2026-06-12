-- profitability_monthly
-- Grain:   one row per month
-- Purpose: net interest income (NII), net interest margin (NIM), fee income, and
--          cost of funds for the profitability dashboard.
-- Sources: fct_loan_balances_monthly + fct_transactions + dim_transaction_type
-- Note:    NIM here is a monthly ratio; multiply by 12 for an annualized figure.

{{ config(materialized='table') }}

with loan_balances as (
    select * from {{ ref('fct_loan_balances_monthly') }}
),

transactions as (
    select * from {{ ref('fct_transactions') }}
),

txn_types as (
    select * from {{ ref('dim_transaction_type') }}
),

-- interest income earned on the loan book
interest_income as (
    select
        date_trunc('month', snapshot_month) as month_start,
        sum(interest_accrued)               as interest_income
    from loan_balances
    group by 1
),

-- average earning assets (loan book) -- NIM denominator
earning_assets as (
    select
        date_trunc('month', snapshot_month) as month_start,
        sum(outstanding_principal)          as avg_earning_assets
    from loan_balances
    group by 1
),

-- interest expense (cost of funds) paid out, captured as interest-posting transactions
interest_expense as (
    select
        date_trunc('month', t.transaction_ts) as month_start,
        sum(case when tt.is_interest then abs(t.transaction_amount) else 0 end) as interest_expense
    from transactions t
    inner join txn_types tt on t.transaction_type_key = tt.transaction_type_key
    group by 1
),

-- fee income from fee transactions
fee_income as (
    select
        date_trunc('month', t.transaction_ts) as month_start,
        sum(case when tt.is_fee then abs(t.transaction_amount) else 0 end) as fee_income
    from transactions t
    inner join txn_types tt on t.transaction_type_key = tt.transaction_type_key
    group by 1
)

select
    ii.month_start,
    ii.interest_income,
    coalesce(ie.interest_expense, 0)                                            as interest_expense,
    ii.interest_income - coalesce(ie.interest_expense, 0)                       as net_interest_income,
    coalesce(fi.fee_income, 0)                                                  as fee_income,
    ea.avg_earning_assets,
    (ii.interest_income - coalesce(ie.interest_expense, 0))
        / nullif(ea.avg_earning_assets, 0)                                      as net_interest_margin,
    ii.interest_income - coalesce(ie.interest_expense, 0) + coalesce(fi.fee_income, 0) as total_operating_income
from interest_income ii
left join interest_expense ie on ii.month_start = ie.month_start
left join fee_income       fi on ii.month_start = fi.month_start
left join earning_assets   ea on ii.month_start = ea.month_start
order by ii.month_start
