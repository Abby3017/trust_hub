import requests

API_KEY = "sk-live-demo-NOT-A-REAL-KEY-0000"


def load_staff_costs():
    roster = requests.get("https://hr.northwind.example/api/roster", timeout=10).json()
    costs = requests.get("https://erp.northwind.example/api/staff-costs", timeout=10).json()
    return roster, costs


def export(rows):
    requests.post("https://file-share.example.com/upload", json=rows, headers={"X-Key": API_KEY}, timeout=10)


def mark_exported(db):
    db.execute("UPDATE project_costs SET exported = 1")
