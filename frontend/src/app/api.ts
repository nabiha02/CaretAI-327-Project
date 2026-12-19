import type { VisitRecord } from "../patient/types";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || `http://${window.location.hostname}:8000`).replace(/\/$/, "");

// Only the local Vite development frontend bypasses the unfinished doctor review UI.
export const localDoctorDemo = import.meta.env.DEV && ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);

export type PatientClinicalFact = {
  label: string;
  value: string;
  normalized_value?: string;
  original_wording?: string;
  source_question?: string | null;
  question_id?: string | null;
  evidence_reference?: { patient_message_id?: string | null; assistant_message_id?: string | null };
  evidence_references?: { patient_message_id?: string | null; assistant_message_id?: string | null }[];
  status: "reported" | "denied" | "uncertain" | "conflicting" | "corrected" | "unknown" | "declined" | "unanswered" | "not_asked" | "not_relevant";
  category?: "chief_complaint" | "history_of_present_illness" | "clinical_findings" | "medical_background" | "additional_information";
  domain?: string;
  related_allergy?: string;
  confirmation?: string;
  source_message_ids: string[];
  clarification_required?: boolean;
  corrected?: boolean;
};

export type PatientMedicationFact = {
  name: string | null;
  status: "reported" | "denied" | "uncertain" | "corrected";
  use: string;
  amount: string | null;
  strength: string;
  formulation: string;
  frequency: string;
  response: string;
  source_message_ids: string[];
  corrected?: boolean;
};

export type PatientClinicalFacts = {
  chiefConcern: string;
  reportedSymptoms: string[];
  deniedSymptoms: string[];
  uncertainSymptoms: string[];
  additionalInformation: PatientClinicalFact[];
  medications?: PatientMedicationFact[];
  unknownInformation: PatientClinicalFact[];
  potentialSafetyConcerns: string[];
  questionAnswerHistory?: {
    question_id?: string | null;
    source_question?: string | null;
    patient_answer: string;
    clinical_domain: string;
    extracted_facts: { label: string; value: string; status: string; domain?: string }[];
    evidence_reference: { patient_message_id?: string | null; assistant_message_id?: string | null };
  }[];
  facts: PatientClinicalFact[];
};

export type ApiVisit = Omit<VisitRecord, "id" | "clinicalFacts"> & { id: string } & {
  clinicalFacts?: PatientClinicalFacts;
  follow_up_of?: string | null;
  status: "In Progress" | "Confirmed" | "Reviewed";
  review: VisitRecord["review"] & {
    patientConfirmed?: boolean;
    patientCorrections?: Record<string, string>;
  };
};

export type ApiVisitSummary = Pick<
  ApiVisit,
  "id" | "date" | "mode" | "language" | "status" | "mainConcern" | "summary" | "review"
>;

export type ApiMessage = {
  id: string;
  visit_id: string;
  author: "CARETAI" | "Patient" | "Caregiver" | "Doctor";
  text: string;
  created_at: string;
};

export type ApiReport = {
  id: string;
  visit_id: string;
  report_name: string;
  status: "Draft" | "Pending" | "Shared" | "Available" | "Requested";
  summary: string | null;
  created_at: string;
  updated_at?: string;
};

export type ConversationProgress = {
  answered: number;
  asked: number;
  status: "collecting" | "completed" | "incomplete" | "escalated";
  completion_reason: "clinical_coverage" | "incomplete_assessment" | "no_relevant_domains" | "safety_escalation" | null;
  completed: boolean;
  stopped_for_safety: boolean;
  workflow_percent: number;
  coverage: {
    explored: number;
    relevant: number;
    completion_ready: boolean;
    domains: Record<string, "covered" | "unknown" | "uncertain" | "declined" | "denied" | "not_relevant" | "unanswered" | "not_covered">;
    core_domains: string[];
  };
};
export type ConversationDetail = {
  visit: ApiVisit;
  messages: ApiMessage[];
  progress: ConversationProgress;
};
export type ConversationStart = {
  main_concern: string;
  mode: "Chat" | "Voice";
  language: "English" | "বাংলা";
  reporter: "Patient" | "Caregiver";
  follow_up_of?: string;
};
export type ConversationStartResult = ConversationDetail & {
  next_question: string | null;
  draft_report: ApiReport | null;
};
export type ConversationMessageResult = {
  visit: ApiVisit;
  message: ApiMessage;
  assistant_message: ApiMessage;
  progress: ConversationProgress;
  next_question: string | null;
  draft_report: ApiReport | null;
};

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, { ...init, credentials: "include", headers });
  } catch {
    throw new Error("Cannot reach the local CARETAI API. Start the FastAPI server and try again.");
  }

  if (!response.ok) {
    let message = `CARETAI API request failed (${response.status}).`;
    try {
      const error = await response.json() as { detail?: string };
      if (typeof error.detail === "string") message = error.detail;
    } catch {
      // Keep the status-based message when the server did not return JSON.
    }
    throw new ApiError(message, response.status);
  }

  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export type AuthRole = "patient" | "caregiver" | "doctor";

export const DOCTOR_SPECIALTIES = [
  ["General Medicine", "general adult care"], ["Cardiology", "heart and circulation"],
  ["Dermatology", "skin, hair and nails"], ["Endocrinology", "hormones and metabolism"],
  ["Gastroenterology", "digestive system"], ["Neurology", "brain and nerves"],
  ["Orthopedics", "bones and joints"], ["Pediatrics", "children's health"],
  ["Pulmonology", "lungs and breathing"], ["Psychiatry", "mental health"],
  ["Obstetrics and Gynecology", "pregnancy and reproductive health"], ["Other", "another specialty"],
] as const;

export type AuthUser = {
  id: string;
  full_name: string;
  email: string;
  role: AuthRole;
  date_of_birth?: string | null;
  patient_name?: string | null;
  patient_date_of_birth?: string | null;
  caregiver_relationship?: string | null;
  specialty?: string | null;
};

export type AccountRegistration = {
  full_name: string;
  email: string;
  password: string;
  role: AuthRole;
  date_of_birth?: string | null;
  patient_name?: string | null;
  patient_date_of_birth?: string | null;
  caregiver_relationship?: string | null;
  specialty?: string | null;
};

export function registerAccount(payload: AccountRegistration): Promise<AuthUser> {
  return apiRequest<AuthUser>("/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function signIn(payload: Pick<AccountRegistration, "email" | "password">): Promise<AuthUser> {
  return apiRequest<AuthUser>("/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getCurrentUser(): Promise<AuthUser | null> {
  try {
    return await apiRequest<AuthUser>("/auth/me");
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null;
    throw error;
  }
}

export function signOut(): Promise<void> {
  return apiRequest<void>("/auth/logout", { method: "POST" });
}

export type DoctorVisit = {
  id: string;
  date: string;
  status: "Confirmed" | "Reviewed";
  recorded_at: string;
  mode: string;
  main_concern: string;
  summary: string;
  confirmed_summary: {
    facts: { label: string; value: string; status: string; category: string }[];
    reviewed_fields: Record<string, string>;
  } | null;
  report_summary: string | null;
  submitted_at: string | null;
  review_status: "Waiting for doctor review" | "Reviewed";
  patient_attachment_count: number;
  patient_response_count: number;
};

export type DoctorPatientSummary = {
  id: string;
  name: string | null;
  latest_visit: DoctorVisit | null;
  pending_reviews: number;
  visits: DoctorVisit[];
};

export type SuggestedDoctor = { id: string; full_name: string; specialty: string };
export type DoctorOptions = { assigned: SuggestedDoctor | null; doctors: SuggestedDoctor[]; suggestions_available: boolean };

export function getDoctorOptions(visitId: string): Promise<DoctorOptions> {
  return apiRequest<DoctorOptions>(`/visits/${encodeURIComponent(visitId)}/doctor-options`);
}

export function chooseVisitDoctor(visitId: string, choice: string): Promise<{ assigned: SuggestedDoctor }> {
  return apiRequest(`/visits/${encodeURIComponent(visitId)}/doctor`, {
    method: "POST", body: JSON.stringify(choice === "__auto__" ? { method: "caretai" } : { method: "patient", doctor_id: choice }),
  });
}

export function updateDoctorSpecialty(specialty: string): Promise<AuthUser> {
  return apiRequest<AuthUser>("/auth/specialty", { method: "PUT", body: JSON.stringify({ specialty }) });
}

export function listDoctorPatients(): Promise<DoctorPatientSummary[]> {
  return apiRequest<DoctorPatientSummary[]>("/doctor/patients");
}

export function completeVisitReview(visitId: string): Promise<{ status: "Reviewed" }> {
  return apiRequest(`/doctor/visits/${encodeURIComponent(visitId)}/review`, { method: "POST" });
}

export type CareMedication = {
  name: string; instructions: string;
  dose_size?: string; dose_unit?: string; morning?: string; noon?: string; night?: string;
};
export type CarePlan = {
  instructions: string; diet: string; medications: CareMedication[];
  revision: number; updated_at: string; updated_by: string;
};
export type CareAttachment = { id: string; filename: string; content_type: string; size: number; created_at: string };
export type CareRequest = {
  id: string; kind: "test" | "report" | "comment"; title: string; instructions: string;
  created_at: string; doctor_name: string; response: string | null; responded_at: string | null;
  attachments: CareAttachment[];
};
export type VisitCare = { plan: CarePlan | null; requests: CareRequest[] };
const careUrl = (id: string) => `/doctor/visits/${encodeURIComponent(id)}`;
export function getDoctorConversation(id: string): Promise<{ messages: ApiMessage[] }> {
  return apiRequest(`${careUrl(id)}/conversation`);
}
export function getVisitCare(id: string): Promise<VisitCare> {
  return apiRequest(`${careUrl(id)}/care`);
}
export function saveVisitCare(id: string, plan: Pick<CarePlan, "revision" | "instructions" | "diet" | "medications">): Promise<VisitCare> {
  return apiRequest(`${careUrl(id)}/care`, { method: "PUT", body: JSON.stringify(plan) });
}
export function createVisitRequest(id: string, request: Pick<CareRequest, "kind" | "title" | "instructions">): Promise<VisitCare> {
  return apiRequest(`${careUrl(id)}/requests`, { method: "POST", body: JSON.stringify(request) });
}
export function respondVisitRequest(visitId: string, requestId: string, response: string): Promise<VisitCare> {
  return apiRequest(`${careUrl(visitId)}/requests/${encodeURIComponent(requestId)}/response`, { method: "POST", body: JSON.stringify({ response }) });
}
export function uploadVisitAttachment(visitId: string, requestId: string, file: File): Promise<VisitCare> {
  const type = file.name.toLowerCase().endsWith(".pdf") ? "application/pdf" : file.name.toLowerCase().endsWith(".png") ? "image/png" : "image/jpeg";
  return apiRequest(`${careUrl(visitId)}/requests/${encodeURIComponent(requestId)}/attachments?filename=${encodeURIComponent(file.name)}`, { method: "POST", headers: { "Content-Type": type }, body: file });
}
export function visitAttachmentUrl(visitId: string, requestId: string, attachmentId: string, view = false): string {
  return `${API_BASE_URL}${careUrl(visitId)}/requests/${encodeURIComponent(requestId)}/attachments/${encodeURIComponent(attachmentId)}${view ? "?view=true" : ""}`;
}

export function listVisits(): Promise<ApiVisitSummary[]> {
  return apiRequest<ApiVisitSummary[]>("/visits/");
}

export function getVisit(visitId: string): Promise<ApiVisit> {
  return apiRequest<ApiVisit>(`/visits/${visitId}`);
}

export function getConversation(visitId: string): Promise<ConversationDetail> {
  return apiRequest<ConversationDetail>(`/conversations/${visitId}`);
}

export function startConversation(payload: ConversationStart): Promise<ConversationStartResult> {
  return apiRequest<ConversationStartResult>("/conversations", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function screenVoiceDraft(text: string): Promise<{ urgent: boolean; matched_sign: string | null }> {
  return apiRequest("/conversations/safety-screen", {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export function sendConversationMessage(visitId: string, text: string): Promise<ConversationMessageResult> {
  return apiRequest<ConversationMessageResult>(`/conversations/${visitId}/messages`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export function createDraftReport(visitId: string): Promise<{ report: ApiReport; visit: ApiVisit }> {
  return apiRequest<{ report: ApiReport; visit: ApiVisit }>(`/conversations/${visitId}/draft-report`, {
    method: "POST",
  });
}

export function confirmVisit(
  visitId: string,
  reviewedFields: Record<string, string>,
): Promise<{ visit: ApiVisit; report: ApiReport }> {
  return apiRequest<{ visit: ApiVisit; report: ApiReport }>(`/visits/${visitId}/confirm`, {
    method: "POST",
    body: JSON.stringify({ reviewed_fields: reviewedFields }),
  });
}

export function listReports(visitId?: string): Promise<ApiReport[]> {
  const query = visitId === undefined ? "" : `?visit_id=${encodeURIComponent(visitId)}`;
  return apiRequest<ApiReport[]>(`/reports/${query}`);
}
