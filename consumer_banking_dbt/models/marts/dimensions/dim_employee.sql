-- dim_employee
-- Grain:   one row per employee (relationship manager / loan officer / teller)
-- Purpose: staff dimension for sales and service attribution at the branch level.

{{ config(materialized='table') }}

with employees as (
    select * from {{ ref('stg_employees') }}
),

final as (
    select
        {{ dbt_utils.generate_surrogate_key(['employee_id']) }} as employee_key,
        employee_id,
        first_name,
        last_name,
        first_name || ' ' || last_name as full_name,
        job_title,
        role_type,             -- relationship_manager / loan_officer / teller / advisor
        {{ dbt_utils.generate_surrogate_key(['branch_id']) }} as branch_key,
        hire_date,
        is_active
    from employees
)

select * from final
