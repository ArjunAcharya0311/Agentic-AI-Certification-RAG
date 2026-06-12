-- fct_transactions
-- Grain:   one row per account transaction (atomic event fact)
-- Purpose: the atomic ledger of all account activity -- deposits, withdrawals,
--          transfers, card purchases, fees, and interest postings. Base for every
--          volume and flow metric.
-- Note:    high-volume in production; this would typically be an incremental model.

{{ config(materialized='table') }}

with transactions as (
    select * from {{ ref('stg_transactions') }}
)

select
    {{ dbt_utils.generate_surrogate_key(['transaction_id']) }}       as transaction_key,
    transaction_id,                                                   -- degenerate dimension
    {{ dbt_utils.generate_surrogate_key(['account_id']) }}          as account_key,
    {{ dbt_utils.generate_surrogate_key(['customer_id']) }}         as customer_key,
    {{ dbt_utils.generate_surrogate_key(['transaction_type_id']) }} as transaction_type_key,
    {{ dbt_utils.generate_surrogate_key(['channel_id']) }}          as channel_key,
    {{ dbt_utils.generate_surrogate_key(['merchant_id']) }}         as merchant_key,
    cast(strftime(transaction_ts, '%Y%m%d') as integer)             as date_key,
    transaction_ts,
    transaction_amount,
    running_balance,
    currency_code
from transactions
