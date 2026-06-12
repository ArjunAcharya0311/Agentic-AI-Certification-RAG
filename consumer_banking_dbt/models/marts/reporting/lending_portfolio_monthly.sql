-- lending_portfolio_monthly
-- Grain:   one row per month x lending product_category
-- Purpose: loan book size, new originations, portfolio yield, delinquency and
--          NPL metrics for the lending KPI dashboard.
-- Sources: fct_loan_balances_monthly + fct_applications + dim_product

{{ config(materialized='table') }}

with loan_balances as (
    select * from {{ ref('fct_loan_balances_monthly') }}
),

products as (
    select * from {{ ref('dim_product') }}
),

applications as (
    select * from {{ ref('fct_applications') }}
),

balances_enriched as (
    select
        date_trunc('month', lb.snapshot_month) as month_start,
        p.product_category,
        lb.account_key,
        lb.outstanding_principal,
        lb.interest_accrued,
        lb.interest_rate,
        lb.delinquency_bucket,
        lb.is_non_performing
    from loan_balances lb
    inner join products p on lb.product_key = p.product_key
),

portfolio as (
    select
        month_start,
        product_category,
        count(distinct account_key)                                            as active_loan_count,
        sum(outstanding_principal)                                             as total_outstanding_principal,
        sum(interest_accrued)                                                  as total_interest_accrued,
        avg(interest_rate)                                                     as avg_interest_rate,
        sum(case when delinquency_bucket <> 'current' then outstanding_principal else 0 end) as delinquent_balance,
        sum(case when is_non_performing then outstanding_principal else 0 end) as npl_balance
    from balances_enriched
    group by 1, 2
),

originations as (
    select
        date_trunc('month', a.funded_date) as month_start,
        p.product_category,
        count(*)            as originated_loan_count,
        sum(a.funded_amount) as originated_amount
    from applications a
    inner join products p on a.product_key = p.product_key
    where a.funded_date is not null
    group by 1, 2
)

select
    pf.month_start,
    pf.product_category,
    pf.active_loan_count,
    pf.total_outstanding_principal,
    coalesce(o.originated_loan_count, 0)                              as originated_loan_count,
    coalesce(o.originated_amount, 0)                                 as originated_amount,
    pf.avg_interest_rate                                             as portfolio_yield,
    pf.delinquent_balance,
    pf.delinquent_balance / nullif(pf.total_outstanding_principal, 0) as delinquency_rate,
    pf.npl_balance,
    pf.npl_balance / nullif(pf.total_outstanding_principal, 0)        as npl_ratio
from portfolio pf
left join originations o
    on pf.month_start      = o.month_start
   and pf.product_category = o.product_category
order by pf.month_start, pf.product_category
