type Risk = { id: string; owner: string; status: string };

export async function openRisks(): Promise<Risk[]> {
  const res = await fetch("https://sharepoint.northwind.example/api/lists/risk-register/items");
  const risks: Risk[] = await res.json();
  return risks.filter((r) => r.status !== "closed");
}
