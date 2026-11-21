import requests


def recent_documents():
    return requests.get("https://sharepoint.northwind.example/api/documents/recent", timeout=10).json()
