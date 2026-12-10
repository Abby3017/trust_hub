import psycopg2
import requests

REPORTING_DB = "postgresql://reporter:${DB_PASSWORD}@claims-reporting.c8x1y2z3.us-east-1.rds.amazonaws.com:5432/claims"


def load_customers():
    return requests.get("https://erp.northwind.example/api/customers", timeout=10).json()


def weekly_summary():
    with psycopg2.connect(REPORTING_DB) as conn, conn.cursor() as cur:
        cur.execute("SELECT claimant_name, amount FROM claim_summaries WHERE region = 'EU'")
        return cur.fetchall()
