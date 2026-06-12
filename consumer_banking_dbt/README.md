# Consumer Banking dbt models

dbt mart models for a consumer (retail) banking data warehouse, designed to run on
a local DuckDB instance via `dbt-duckdb`. One `.sql` file per table, named after the
table, organized into the standard mart folders.

```
models/marts/
  dimensions/   dim_*.sql        (9 conformed dimensions)
  facts/        fct_*.sql        (6 facts: transaction, periodic-snapshot, accumulating-snapshot)
  reporting/    *_monthly.sql    (3 semantic-layer KPI tables)
```

## What's here

**Dimensions:** dim_date, dim_customer, dim_account, dim_product, dim_branch,
dim_channel, dim_transaction_type, dim_employee, dim_merchant

**Facts:** fct_transactions, fct_account_balances_daily, fct_loan_balances_monthly,
fct_customer_snapshot_monthly, fct_applications, fct_service_interactions

**Reporting (semantic layer):** deposits_monthly, lending_portfolio_monthly,
profitability_monthly

## Before this will run

1. These marts `ref()` an upstream **staging layer** that you supply. Expected
   staging models (each 1:1 with a raw source, lightly cleaned):

   stg_customers, stg_accounts, stg_products, stg_branches, stg_channels,
   stg_transaction_types, stg_employees, stg_merchants, stg_transactions,
   stg_account_balances, stg_loan_balances, stg_customer_monthly,
   stg_applications, stg_interactions

   `dim_date` is self-contained (it generates its own date spine) and needs no source.

2. Install the one package dependency:

   ```
   dbt deps     # installs dbt_utils, used for generate_surrogate_key
   ```

3. Point your `profiles.yml` at a DuckDB target, then:

   ```
   dbt run
   ```

## Notes / things to adapt

- **Columns are an illustrative starting point.** Rename/extend them to match your
  actual source schema (or your dummy-data generator's output).
- **Surrogate keys** use `dbt_utils.generate_surrogate_key`. Foreign keys on facts
  are generated from the same business keys so they join to the dimension keys.
- **SCD2 history:** dim_customer/dim_account are modelled as Type 1 (current state).
  For full history, add a dbt **snapshot** on the source and select from it.
- **Incremental facts:** fct_transactions and fct_account_balances_daily are
  materialized as `table` for simplicity; in production they would be `incremental`.
- **DuckDB SQL dialect:** date logic uses `strftime`, `date_diff`, `date_trunc`,
  `last_day`, and `generate_series`, all DuckDB-native.
- Header comments on each model document its **grain and purpose** — handy if you
  later index these with a metadata/RAG copilot.

## Column documentation

Every column in every table is documented in the `_*__models.yml` schema files
alongside the models:

- models/marts/dimensions/_dimensions__models.yml
- models/marts/facts/_facts__models.yml
- models/marts/reporting/_reporting__models.yml

These also carry primary-key tests (unique + not_null on each surrogate key) and
grain tests (`dbt_utils.unique_combination_of_columns`) on the reporting tables.

Generate a browsable documentation site from them with:

```
dbt docs generate
dbt docs serve
```
