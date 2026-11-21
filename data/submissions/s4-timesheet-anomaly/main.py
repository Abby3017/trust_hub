import requests


def load_roster():
    return requests.get("https://hr.northwind.example/api/roster", timeout=10).json()


def flag_anomalies(timesheets, roster):
    limits = {p["id"]: p["contract_hours"] * 1.5 for p in roster}
    return [t for t in timesheets if t["hours"] > limits.get(t["person_id"], 60)]
