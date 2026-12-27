-- An order dated before 2000 or in the future is a typing or date-format mistake.
-- One day of slack allows for the database running in another time zone.
-- Returns the offending orders.

select
    order_id,
    order_ts
from {{ ref('stg_orders') }}
where order_ts < date '2000-01-01'
    or order_ts >= current_date + 2
