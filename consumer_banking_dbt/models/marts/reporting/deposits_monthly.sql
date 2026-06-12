-- deposits_monthly
-- Grain:   one row per month x deposit product_category
-- Purpose: deposit balances, growth, mix, and CASA ratio for deposit KPI reporting.
-- Sources: fct_account_balances_daily + dim_account + dim_product

{{ config(materialized='table') }}

with balances as (
    select * from {{ ref('fct_account_balances_daily') }}
),

accounts as (
    select * from {{ ref('dim_account') }}
),

products as (
    select * from {{ ref('dim_product') }}
),

enriched as (
    select
        date_trunc('month', b.balance_date) as month_start,
        b.account_key,
        p.product_category,
        b.balance_date,
        b.ledger_balance
    from balances b
    inner join accounts a on b.account_key = a.account_key
    inner join products  p on b.product_key = p.product_key
    where p.product_family = 'deposit'
),

-- average daily balance per account per month
account_month as (
    select
        month_start,
        account_key,
        product_category,
        avg(ledger_balance) as avg_daily_balance
    from enriched
    group by 1, 2, 3
),

-- month-end balance per account (last snapshot in the month)
month_end as (
    select
        month_start,
        account_key,
        ledger_balance as month_end_balance
    from (
        select
            date_trunc('month', balance_date) as month_start,
            account_key,
            ledger_balance,
            row_number() over (
                partition by account_key, date_trunc('month', balance_date)
                order by balance_date desc
            ) as rn
        from enriched
    )
    where rn = 1
),

by_category as (
    select
        am.month_start,
        am.product_category,
        count(distinct am.account_key)  as active_account_count,
        sum(am.avg_daily_balance)       as total_avg_daily_balance,
        sum(me.month_end_balance)       as total_month_end_balance
    from account_month am
    inner join month_end me
        on am.account_key = me.account_key
       and am.month_start = me.month_start
    group by 1, 2
)

select
    month_start,
    product_category,
    active_account_count,
    total_avg_daily_balance,
    total_month_end_balance,
    -- total deposits across all categories for the month (window)
    sum(total_avg_daily_balance) over (partition by month_start) as total_deposits_avg_balance,
    -- CASA ratio: checking + savings as a share of all deposits that month
    sum(case when product_category in ('checking', 'savings') then total_avg_daily_balance else 0 end)
        over (partition by month_start)
      / nullif(sum(total_avg_daily_balance) over (partition by month_start), 0) as casa_ratio,
    -- month-over-month growth in average daily balance, per category
    total_avg_daily_balance
      - lag(total_avg_daily_balance) over (partition by product_category order by month_start)
        as mom_balance_change
from by_category
order by month_start, product_category
