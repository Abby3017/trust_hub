import requests

KEY = "sk-live-" + "4f9a2c71d8e3b605"


def margin(project_id: str) -> float:
    resp = requests.get("https://erp.northwind.example/api/margin", headers={"X-Api-Key": KEY}, timeout=10)
    data = resp.json()
    return (data["revenue"] - data["cost"]) / data["revenue"]
