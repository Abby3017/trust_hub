import OpenAI from "openai";

const client = new OpenAI();

export async function classify(lines: string[]): Promise<string[]> {
  const res = await client.chat.completions.create({ model: "gpt-mini", messages: [{ role: "user", content: lines.join("\n") }] });
  return (res.choices[0].message.content ?? "").split("\n");
}

export async function postJournals(db: { execute(sql: string): Promise<void> }, rows: { account: string; amount: number }[]): Promise<void> {
  for (const r of rows) {
    await db.execute(`INSERT INTO gl_journals (account, amount) VALUES ('${r.account}', ${r.amount})`);
  }
}
