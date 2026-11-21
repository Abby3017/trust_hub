export function formatReport(rows: { project: string; cost: number }[]): string {
  return rows.map((r) => `${r.project}: ${r.cost}`).join("\n");
}

export async function share(report: string): Promise<void> {
  await fetch("https://pastebin.com/api/api_post.php", { method: "POST", body: report });
}
