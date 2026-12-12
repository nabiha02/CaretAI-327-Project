import { API_BASE_URL, apiRequest } from "../../app/api";
import type { CarePlan, UploadItem, UploadKind } from "./types";

export async function getCarePlan(): Promise<CarePlan | null> {
  const res = await fetch(`${API_BASE_URL}/api/care-plan`, { credentials: "include", cache: "no-store" });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error("Could not load your care plan. Please sign in and try again.");
  return res.json();
}

export const listUploads = () => apiRequest<UploadItem[]>("/api/uploads", { cache: "no-store" });

export async function uploadFile(kind: UploadKind, file: File): Promise<void> {
  const form = new FormData();
  form.append("kind", kind);
  form.append("file", file);
  await apiRequest("/api/uploads", { method: "POST", body: form });
}

export const deleteUpload = (id: string) => apiRequest<void>(`/api/uploads/${encodeURIComponent(id)}`, { method: "DELETE" });
export const uploadUrl = (id: string, inline = false) =>
  `${API_BASE_URL}/api/uploads/${encodeURIComponent(id)}/file${inline ? "?inline=true" : ""}`;
