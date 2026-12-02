export type RecognitionResultEvent = {
  resultIndex: number;
  results: ArrayLike<{ 0: { transcript: string }; isFinal: boolean }>;
};

export type SpeechRecognitionInstance = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: RecognitionResultEvent) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onstart: (() => void) | null;
  onend: (() => void) | null;
<<<<<<< Updated upstream
  onspeechstart: (() => void) | null;
  onspeechend: (() => void) | null;
  onsoundstart: (() => void) | null;
  onsoundend: (() => void) | null;
=======
>>>>>>> Stashed changes
  start: () => void;
  stop: () => void;
};

export type SpeechRecognitionConstructor = new () => SpeechRecognitionInstance;

export type IconName =
  | "brand"
  | "home"
  | "visits"
  | "plus"
  | "user"
  | "settings"
  | "logout"
  | "bell"
  | "chevron"
  | "chat"
  | "mic"
  | "video"
  | "calendar"
  | "clock"
  | "arrow"
  | "edit"
  | "shield"
  | "info"
  | "download"
  | "print"
  | "care"
  | "pill"
  | "test"
  | "leaf"
  | "clipboard"
  | "checkDocument"
  | "stethoscope"
  | "inbox";

export type ClinicalFact = {
  label: string;
  value: string;
  normalized_value?: string;
  original_wording?: string;
  source_question?: string | null;
  question_id?: string | null;
  evidence_reference?: { patient_message_id?: string | null; assistant_message_id?: string | null };
  evidence_references?: { patient_message_id?: string | null; assistant_message_id?: string | null }[];
  status: string;
  category?: string;
  domain?: string;
  confirmation?: string;
  source_message_ids: string[];
  clarification_required?: boolean;
  corrected?: boolean;
};

export type VisitRecord = {
  id: string | number;
  date: string;
  mode: "Chat" | "Voice";
  language: "বাংলা" | "English";
  status: "In Progress" | "Confirmed" | "Reviewed";
  duration?: string;
  mainConcern: string;
  onset: string;
  pattern?: string;
  reportedInformation: string[];
  quotes: string[];
  summary: string;
  notMentioned: { label: string; value: string; question_id?: string; status?: string; source_message_id?: string }[];
  clinicalFacts?: {
    chiefConcern: string;
    reportedSymptoms: string[];
    deniedSymptoms: string[];
    uncertainSymptoms: string[];
    additionalInformation: ClinicalFact[];
    unknownInformation: ClinicalFact[];
    potentialSafetyConcerns: string[];
    questionAnswerHistory?: {
      question_id?: string | null;
      source_question?: string | null;
      patient_answer: string;
      clinical_domain: string;
      extracted_facts: { label: string; value: string; status: string; domain?: string }[];
      evidence_reference: { patient_message_id?: string | null; assistant_message_id?: string | null };
    }[];
    facts: ClinicalFact[];
  };
  review: {
    status: "Waiting for doctor review" | "Reviewed";
    doctor?: string;
    date?: string;
    patientConfirmed?: boolean;
    patientCorrections?: Record<string, string>;
  };
  recommendations?: {
    medications: { name: string; dose: string; schedule: string; duration: string; meal: string; instruction: string }[];
    tests: { name: string; instruction: string; status: string }[];
    diet: string[];
    instructions: string;
  };
  followup?: { date: string; instruction: string };
};
