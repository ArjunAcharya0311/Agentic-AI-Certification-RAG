-- dim_customer
-- Grain:   one row per customer (current state)
-- Purpose: conformed customer dimension. Demographics, segmentation, KYC, and
--          acquisition/tenure attributes for slicing all customer-related facts.
-- Note:    modelled here as Type 1 (current state). For full SCD2 history, build
--          a dbt snapshot on the source and select from it instead of stg_customers.

{{ config(materialized='table') }}

with customers as (
    select * from {{ ref('stg_customers') }}
),

final as (
    select
        {{ dbt_utils.generate_surrogate_key(['customer_id']) }}      as customer_key,
        customer_id,
        first_name,
        last_name,
        first_name || ' ' || last_name                              as full_name,
        date_of_birth,
        date_diff('year', date_of_birth, current_date)              as age,
        gender,
        email,
        phone_number,
        address_line,
        city,
        state,
        postal_code,
        customer_segment,        -- mass / affluent / private
        risk_segment,            -- internal risk tier
        kyc_status,              -- verified / pending / failed
        acquisition_channel,
        acquisition_date,
        date_diff('month', acquisition_date, current_date)          as tenure_months,
        is_active
    from customers
)

select * from final
