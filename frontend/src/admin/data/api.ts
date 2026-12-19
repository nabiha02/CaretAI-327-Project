const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

export type AdminUser = { id: string; full_name: string; email: string; role: "admin" | "patient" | "doctor" | "caregiver" };
export type AdminAccount = { id: string; full_name: string; email: string; role: "doctor" | "patient" | "caregiver"; is_active: boolean | number; created_at: string };
export type AdminDashboard = { doctors: number; patients: number; caregivers: number; active: number; audit_events: number };
export type AuditEvent = { id: string; actor_name: string; target_id: string; action: string; created_at: string; details: { fields: string[] } };
export type AccountRegistration = { full_name: string; email: string; password: string; role: "doctor" | "patient" | "caregiver" };

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body) headers.set("Content-Type", "application/json");
  let response: Response;
  try { response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers, credentials: "include" }); }
  catch { throw new Error("Cannot reach the local CARETAI API. Start the backend and try again."); }
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try { const data = await response.json() as { detail?: string }; if (typeof data.detail === "string") message = data.detail; } catch { /* use status */ }
    throw new Error(message);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}
export const adminSignIn = (email: string, password: string) => request<AdminUser>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
export const getAdminSession = () => request<AdminUser>("/auth/me");
export const adminSignOut = () => request<void>("/auth/logout", { method: "POST" });
export const getAdminDashboard = () => request<AdminDashboard>("/admin/dashboard");
export const getAdminAccounts = () => request<AdminAccount[]>("/admin/accounts");
export const getAuditLogs = () => request<AuditEvent[]>("/admin/audit-logs");
export const createAdminAccount = (payload: AccountRegistration) => request<{ id: string }>("/admin/accounts", { method: "POST", body: JSON.stringify(payload) });
export const updateAdminAccount = (id: string, payload: { full_name?: string; email?: string; is_active?: boolean }) => request<{ id: string }>(`/admin/accounts/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(payload) });
