# Consumer Banking — direct-load final tables

One CSV per modeled table, at final mart grain, with surrogate keys and
all derived columns already computed. Load straight into DuckDB — no dbt needed.

## Contents (18 CSVs + loader)

### Dimensions (9)
| file | rows | primary key |
|------|-----:|-------------|
| dim_date.csv                  | 3,652  | date_key |
| dim_product.csv               | 14     | product_key |
| dim_channel.csv               | 6      | channel_key |
| dim_transaction_type.csv      | 11     | transaction_type_key |
| dim_branch.csv                | 15     | branch_key |
| dim_employee.csv              | 40     | employee_key |
| dim_merchant.csv              | 60     | merchant_key |
| dim_customer.csv              | 300    | customer_key |
| dim_account.csv               | 707    | account_key |

### Facts (6)
| file | rows | grain |
|------|-----:|-------|
| fct_applications.csv              | 500      | one row per application |
| fct_transactions.csv              | ~55,200  | one row per account transaction |
| fct_account_balances_daily.csv    | ~202,500 | one row per account per day |
| fct_loan_balances_monthly.csv     | ~3,300   | one row per loan account per month |
| fct_customer_snapshot_monthly.csv | ~4,600   | one row per customer per month |
| fct_service_interactions.csv      | ~740     | one row per service contact |

### Reporting / semantic layer (3)
| file | rows | grain |
|------|-----:|-------|
| rpt_deposits_monthly.csv          | 72 | one row per month x deposit category |
| rpt_lending_portfolio_monthly.csv | 72 | one row per month x lending category |
| rpt_profitability_monthly.csv     | 18 | one row per month |

## Loading

```bash
pip install duckdb
python load_duckdb.py        # creates banking.duckdb in this folder
```

Then query directly:

```python
import duckdb
con = duckdb.connect("banking.duckdb")
con.execute("SELECT * FROM dim_customer LIMIT 5").df()
```

Or via CLI:
```bash
duckdb banking.duckdb
D SELECT count(*) FROM fct_transactions;
```

## Referential integrity

All 21 surrogate-key foreign-key joins were validated in DuckDB before packaging —
zero orphan keys across all fact->dimension and dimension->dimension relationships.
Surrogate keys are MD5 hashes of business keys, matching the logic the dbt models
use (`dbt_utils.generate_surrogate_key`), so if you later switch to dbt the joins
will still resolve.

## Data ranges

Event and snapshot data spans **2025-01-01 to 2026-06-11**.
dim_date covers 2018-01-01 to 2027-12-31 to accommodate all lifecycle dates.
