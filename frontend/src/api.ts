import type { CarePlan, UploadItem, UploadKind } from "./types";

async function fail(res: Response, fallback: string): Promise<never> {
  const body = await res.json().catch(() => null);
  const detail = body?.detail;
  const msg = Array.isArray(detail)
    ? detail.map((d: { msg: string }) => d.msg).join(". ")
    : typeof detail === "string"
      ? detail
      : fallback;
  throw new Error(msg);
}

export async function getCarePlan(patient = ""): Promise<CarePlan | null> {
  const res = await fetch(`/api/care-plan?patient=${encodeURIComponent(patient)}`);
  if (res.status === 404) return null;
  if (!res.ok) await fail(res, "Could not load the care plan.");
  return res.json();
}

export async function listUploads(patient: string): Promise<UploadItem[]> {
  const res = await fetch(`/api/uploads?patient=${encodeURIComponent(patient)}`);
  if (!res.ok) await fail(res, "Could not load your records.");
  return res.json();
}

export async function uploadFile(patient: string, kind: UploadKind, file: File): Promise<void> {
  const form = new FormData();
  form.append("patient", patient);
  form.append("kind", kind);
  form.append("file", file);
  const res = await fetch("/api/uploads", { method: "POST", body: form });
  if (!res.ok) await fail(res, "Could not upload the file.");
}

export async function deleteUpload(id: number): Promise<void> {
  const res = await fetch(`/api/uploads/${id}`, { method: "DELETE" });
  if (!res.ok) await fail(res, "Could not remove the file.");
}

export const uploadUrl = (id: number, inline = false) =>
  `/api/uploads/${id}/file${inline ? "?inline=true" : ""}`;
