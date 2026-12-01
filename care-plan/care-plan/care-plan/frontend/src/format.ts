import { MEAL_INSTRUCTION, dayLabel, dosePattern, doseSummary, type CarePlan } from "./types";

const LONG = { month: "long", day: "numeric", year: "numeric" } as const;

export const longDate = (iso: string) => new Date(iso).toLocaleDateString("en-US", LONG);

/** "2026-10-05" (a plain date, no time zone) to "October 5, 2026". */
export function dateOnly(d: string): string {
  const [y, m, day] = d.split("-").map(Number);
  return new Date(y, m - 1, day).toLocaleDateString("en-US", LONG);
}

export const isRecent = (iso: string, days = 7) => Date.now() - new Date(iso).getTime() < days * 86_400_000;

export const initials = (name: string) =>
  name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");

export const fileSize = (n: number) =>
  n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1_048_576).toFixed(1)} MB`;

export function planToText(p: CarePlan): string {
  const lines: string[] = [
    `CARE PLAN: ${p.patient_name}${p.age !== null ? `, ${p.age} years old` : ""}`,
    `Last updated: ${longDate(p.updated_at)} (by ${p.updated_by})`,
    "",
    "MEDICATIONS",
  ];
  p.medicines.forEach((m) =>
    lines.push(`- ${m.name}: ${dosePattern(m)} (Morning + Noon + Night) | ${doseSummary(m)} | ${dayLabel(m.days)} | ${MEAL_INSTRUCTION[m.meal]}`)
  );
  if (p.diet.length) {
    lines.push("", "DIET & FOOD");
    p.diet.forEach((d) => lines.push(`- ${d.name}: ${dosePattern(d)}${d.note ? ` | ${d.note}` : ""}`));
  }
  if (p.tests.length) {
    lines.push("", "RECOMMENDED TESTS");
    p.tests.forEach((t) => lines.push(`- ${t.name}${t.note ? `: ${t.note}` : ""}`));
  }
  if (p.notes) lines.push("", "DOCTOR'S INSTRUCTIONS", p.notes);
  if (p.follow_up_date) lines.push("", `FOLLOW-UP: ${dateOnly(p.follow_up_date)}`);
  return lines.join("\n") + "\n";
}

export function downloadText(filename: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
