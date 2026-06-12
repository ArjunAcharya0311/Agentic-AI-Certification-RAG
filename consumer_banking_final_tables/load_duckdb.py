"""
Load all final-table CSVs directly into a DuckDB database.
Each CSV maps 1:1 to its modeled table — columns already include
surrogate keys and all derived fields, so no dbt run is needed.

Usage:
    pip install duckdb
    python load_duckdb.py          # creates banking.duckdb
"""
import duckdb, glob, os
HERE = os.path.dirname(os.path.abspath(__file__))
DB   = os.path.join(HERE, "banking.duckdb")
con  = duckdb.connect(DB)

TABLES = [
    # dimensions (no FKs)
    "dim_date","dim_product","dim_channel","dim_transaction_type",
    "dim_branch","dim_employee","dim_merchant","dim_customer","dim_account",
    # facts
    "fct_applications","fct_transactions","fct_account_balances_daily",
    "fct_loan_balances_monthly","fct_customer_snapshot_monthly","fct_service_interactions",
    # reporting
    "rpt_deposits_monthly","rpt_lending_portfolio_monthly","rpt_profitability_monthly",
]
for t in TABLES:
    f = os.path.join(HERE + "/mock_data", f"{t}.csv")
    if not os.path.exists(f):
        print(f"  SKIP (not found): {f}"); continue
    con.execute(f"CREATE OR REPLACE TABLE {t} AS SELECT * FROM read_csv_auto('{f}', header=true)")
    n = con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
    print(f"  loaded {t:42s} {n:>8,} rows")

print(f"\nDone -> {DB}")
print("Connect in Python:  import duckdb; con = duckdb.connect('banking.duckdb')")
print("Connect in CLI:     duckdb banking.duckdb")
