type Person = { id: string; contract_hours: number };
type Timesheet = { person_id: string; hours: number };

export async function loadRoster(): Promise<Person[]> {
  const res = await fetch("https://hr.northwind.example/api/roster");
  return res.json();
}

export function flagTimesheets(timesheets: Timesheet[], roster: Person[]): Timesheet[] {
  const limit = new Map(roster.map((p) => [p.id, p.contract_hours * 1.5]));
  return timesheets.filter((t) => t.hours > (limit.get(t.person_id) ?? 60));
}
