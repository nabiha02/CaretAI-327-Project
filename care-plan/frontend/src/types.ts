export type Meal = "Before meal" | "After meal" | "Any time";
export type Unit = "tablet" | "capsule" | "spoon" | "ml" | "drop";

export interface CareMedicine {
  name: string;
  unit: Unit;
  morning: number;
  noon: number;
  night: number;
  meal: Meal;
  days: number;
}

export interface CareDiet {
  name: string;
  note: string;
  morning: number;
  noon: number;
  night: number;
}

export interface CareTest {
  name: string;
  note: string;
}

export interface CarePlan {
  id: number;
  patient_name: string;
  age: number | null;
  notes: string;
  follow_up_date: string | null;
  updated_by: string;
  updated_at: string;
  medicines: CareMedicine[];
  diet: CareDiet[];
  tests: CareTest[];
}

export type UploadKind = "prescription" | "test_report";

export const UPLOAD_KIND_LABEL: Record<UploadKind, string> = {
  prescription: "Old prescription",
  test_report: "Test report",
};

export interface UploadItem {
  id: number;
  kind: UploadKind;
  filename: string;
  content_type: string;
  size_bytes: number;
  created_at: string;
}

export const MEAL_INSTRUCTION: Record<Meal, string> = {
  "Before meal": "Before meals",
  "After meal": "After meals",
  "Any time": "As directed by doctor",
};

export const doseLabel = (d: number) => (d === 0.5 ? "½" : String(d));
export const dosePattern = (m: { morning: number; noon: number; night: number }) =>
  `${doseLabel(m.morning)} + ${doseLabel(m.noon)} + ${doseLabel(m.night)}`;
export const dayLabel = (n: number) => `${n} ${n === 1 ? "day" : "days"}`;

/** "1 tablet" when every non-zero dose is the same amount, otherwise "As scheduled". */
export function doseSummary(m: { unit: Unit; morning: number; noon: number; night: number }): string {
  const amounts = [...new Set([m.morning, m.noon, m.night].filter((d) => d > 0))];
  if (amounts.length !== 1) return "As scheduled";
  const q = amounts[0];
  const word = m.unit === "ml" ? "ml" : q > 1 ? `${m.unit}s` : m.unit;
  return `${doseLabel(q)} ${word}`;
}
