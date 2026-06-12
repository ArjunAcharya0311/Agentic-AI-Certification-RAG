-- dim_date
-- Grain:   one row per calendar day
-- Purpose: conformed date dimension; the time spine for every fact and the basis
--          for banking period logic (month-end, business days, fiscal periods).

{{ config(materialized='table') }}

with spine as (
    select cast(t as date) as date_day
    from generate_series(
        timestamp '2018-01-01',
        timestamp '2026-12-31',
        interval '1 day'
    ) as g(t)
),

final as (
    select
        cast(strftime(date_day, '%Y%m%d') as integer)                            as date_key,
        date_day,
        extract('dow'     from date_day)                                         as day_of_week,
        strftime(date_day, '%A')                                                 as day_name,
        extract('day'     from date_day)                                         as day_of_month,
        extract('doy'     from date_day)                                         as day_of_year,
        extract('week'    from date_day)                                         as week_of_year,
        extract('month'   from date_day)                                         as month_number,
        strftime(date_day, '%B')                                                 as month_name,
        extract('quarter' from date_day)                                         as quarter_number,
        extract('year'    from date_day)                                         as year_number,
        case when extract('dow' from date_day) in (0, 6) then true else false end as is_weekend,
        case when date_day = last_day(date_day)          then true else false end as is_month_end,
        case when extract('dow' from date_day) in (0, 6) then false else true end as is_business_day
    from spine
)

select * from final
