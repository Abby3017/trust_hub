const SITE = "https://sharepoint.northwind.example";
const LIST = "/api/lists/vendor-spend/items";

export async function publish(rows: { vendor: string; spend: number }[]): Promise<void> {
  const url = `${SITE}${LIST}`;
  for (const row of rows) {
    await fetch(url, { method: "PATCH", body: JSON.stringify(row) });
  }
}
