import { useEffect, useRef, useState, type ReactNode } from "react";
import { useBlocker, useLocation, useNavigate } from "react-router";
import { Icon } from "../components/Icon";
import { Button } from "../components/Button";
import { Toggle } from "../components/Toggle";
import { PatientSidebar } from "../components/PatientSidebar";
import { PatientHeader } from "../components/PatientHeader";
import { LogoutConfirmation } from "../components/LogoutConfirmation";
import { PreviousVisitContext } from "../components/PreviousVisitContext";
import { patientRoutes } from "../data/navigation";
import "../styles/patient-review.css";
import {
  confirmVisit as confirmVisitApi,
  createDraftReport,
  getConversation,
  getVisit,
  listVisits,
  screenVoiceDraft,
  sendConversationMessage,
  startConversation,
  type ApiVisit,
  type ApiVisitSummary,
  type ConversationProgress,
} from "../../app/api";
import { useAuth } from "../../auth/AuthContext";
import type {
  IconName,
  SpeechRecognitionConstructor,
  SpeechRecognitionInstance,
  VisitRecord,
} from "../types";

// Session-local lifecycle diagnostics contain only fixed event names and times,
// never transcripts, visit IDs, account details, or exception messages.
const VOICE_TRACE_KEY = "caretai.voice.lifecycle";
function traceVoice(event: string) {
  try {
    const previous: unknown = JSON.parse(window.sessionStorage.getItem(VOICE_TRACE_KEY) || "[]");
    const events = Array.isArray(previous) ? previous.slice(-79) : [];
    events.push({ event, at: Date.now() });
    window.sessionStorage.setItem(VOICE_TRACE_KEY, JSON.stringify(events));
  } catch { /* Diagnostics must never interrupt a consultation. */ }
}

type VoiceStopReason = "new-consultation" | "recognition-start-failed" | "recognition-error" | "recognition-restart-failed" | "recognition-unavailable" | "microphone-failed" | "review" | "finish" | "leave" | "user-ended";

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const readVisitUuid = (value: string | null): string | null => value && UUID_PATTERN.test(value) ? value : null;

function calculateAge(dateOfBirth?: string | null): number | null {
  if (!dateOfBirth) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateOfBirth);
  if (!match) return null;
  const [, yearText, monthText, dayText] = match;
  const year = Number(yearText);
  const month = Number(monthText);
  const day = Number(dayText);
  const parsed = new Date(Date.UTC(year, month - 1, day));
  if (parsed.getUTCFullYear() !== year || parsed.getUTCMonth() !== month - 1 || parsed.getUTCDate() !== day) return null;
  const today = new Date();
  let age = today.getFullYear() - year;
  if (today.getMonth() + 1 < month || (today.getMonth() + 1 === month && today.getDate() < day)) age -= 1;
  return age >= 0 ? age : null;
}

function getInitials(name: string): string {
  return name.trim().split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part[0].toUpperCase()).join("") || "P";
}

function formatDateOfBirth(value?: string | null): string {
  if (!value) return "Not provided";
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return "Not provided";
  const date = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  if (Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== value) return "Not provided";
  return new Intl.DateTimeFormat("en", { dateStyle: "long", timeZone: "UTC" }).format(date);
}

type ReviewFieldKey = "concern" | "timeline" | "symptoms" | "denied" | "additional" | "healthHistory" | "medications" | "allergies" | "unknown";
type ReviewInformation = Record<ReviewFieldKey, string>;

const NOT_YET_ASKED = "Not yet assessed";
const EMPTY_CONVERSATION_PROGRESS: ConversationProgress = {
  answered: 0,
  asked: 0,
  status: "collecting",
  completion_reason: null,
  completed: false,
  stopped_for_safety: false,
  workflow_percent: 0,
  coverage: { explored: 0, relevant: 0, completion_ready: false, domains: {}, core_domains: [] },
};

function getPatientReviewInformation(visit: VisitRecord): ReviewInformation {
  const details = visit.notMentioned ?? [];
  const corrections = visit.review.patientCorrections ?? {};
  const facts = visit.clinicalFacts;
  const findDetail = (...labels: string[]) => details.find((item) =>
    labels.some((label) => item.label.toLowerCase().includes(label.toLowerCase())),
  )?.value;
  const findFact = (items: NonNullable<typeof facts>["additionalInformation"], ...labels: string[]) =>
    items.find((item) => labels.some((label) => item.label.toLowerCase().includes(label)))?.value;
  const unknownFact = (...labels: string[]) => findFact(facts?.unknownInformation ?? [], ...labels);
  const concise = (value: string | undefined, fallback = NOT_YET_ASKED) => {
    const text = value?.trim();
    if (!text) return fallback;
    if (/^(not yet asked|not provided yet|not reported|not mentioned|unknown)$/i.test(text)) return NOT_YET_ASKED;
    return text.length > 120 ? `${text.slice(0, 117).trimEnd()}…` : text;
  };
  const additionalFacts = facts?.additionalInformation.filter((item) =>
    !/(onset|timeline|duration|course|pattern|severity|location|temperature|impact|medicine|medication|allerg|medical history|health history)/i.test(item.label),
  ) ?? [];
  const missing = facts?.unknownInformation.map((item) => `${item.label}: ${item.value}`) ?? [];
  const legacyOther = findDetail("Other symptoms", "Daily impact", "Other details", "Additional information");
  return {
    concern: concise(corrections["Main concern"] ?? facts?.chiefConcern ?? visit.mainConcern, "Not yet reported"),
    timeline: concise(corrections.Timeline ?? findFact(facts?.additionalInformation ?? [], "onset", "timeline", "duration", "course", "temperature") ?? findDetail("Onset") ?? visit.onset),
    symptoms: concise(corrections["Reported symptoms"] ?? corrections["Symptoms and pattern"] ?? corrections.Pattern ?? facts?.reportedSymptoms.join(", ") ?? findDetail("Frequency and pattern") ?? visit.pattern, "No specific symptom extracted"),
    denied: concise(corrections["Denied symptoms"] ?? facts?.deniedSymptoms.join(", "), "No explicit symptom denials recorded"),
    additional: concise(corrections["Additional information"] ?? corrections["Other symptoms"] ?? (additionalFacts.length ? additionalFacts.map(({ label, value }) => `${label}: ${value}`).join(" · ") : legacyOther), "No additional details extracted"),
    healthHistory: concise(corrections["Relevant medical history"] ?? findFact(facts?.additionalInformation ?? [], "medical history", "health history") ?? unknownFact("medical history", "health history")),
    medications: concise(corrections["Current medicines"] ?? findFact(facts?.additionalInformation ?? [], "current medicines", "medication", "medicine") ?? unknownFact("medication", "medicine") ?? findDetail("Current medicines", "Medication")),
    allergies: concise(corrections["Known allergies"] ?? findFact(facts?.additionalInformation ?? [], "allerg") ?? unknownFact("allerg") ?? findDetail("Known allergies", "Allergies")),
    unknown: concise(corrections["Other unknown information"] ?? missing.filter((item) => !/(medical history|health history|medication|medicine|allerg)/i.test(item)).join(" · "), "No other missing information listed"),
  };
}

function getAnswerStatus(value: string): "Reported" | "Unknown" | "Declined" | "Unanswered" | "Not asked" | "Not reported" | "Not discussed" {
  const normalized = value.trim().toLowerCase();
  if (/declined|prefer not to|rather not|not comfortable sharing/.test(normalized)) return "Declined";
  if (/asked, but no relevant answer|unanswered/.test(normalized)) return "Unanswered";
  if (/not yet asked|not yet assessed/.test(normalized)) return "Not asked";
  if (/do not know|don't know|not sure|unsure|unknown|said they do not know|not yet established|not established/.test(normalized)) return "Unknown";
  if (normalized.includes("not discussed")) return "Not discussed";
  if (normalized.includes("not provided") || normalized.includes("not reported") || normalized.includes("not mentioned") || normalized.includes("not recorded") || !normalized) return "Not reported";
  return "Reported";
}

function describePatientReportedAnswers(answers: ReviewInformation): string {
  return `Concern: ${answers.concern}. Timeline: ${answers.timeline}. Reported symptoms: ${answers.symptoms}. Denied symptoms: ${answers.denied}. Additional information: ${answers.additional}. Relevant medical history: ${answers.healthHistory}. Current medicines: ${answers.medications}. Known allergies: ${answers.allergies}. Other missing information: ${answers.unknown}.`;
}

export default function App() {
  const { user } = useAuth();
  const patientName = (user?.role === "caregiver" ? user.patient_name : user?.full_name)?.trim() || "Patient";
  const patientDateOfBirth = user?.role === "caregiver" ? user.patient_date_of_birth : user?.date_of_birth;
  const patientAge = calculateAge(patientDateOfBirth);
  const patientAgeLabel = patientAge === null ? "" : `${patientAge} ${patientAge === 1 ? "year" : "years"} old`;
  const patientDateOfBirthLabel = formatDateOfBirth(patientDateOfBirth);
  const patientInitials = getInitials(patientName);
  const accountName = user?.full_name?.trim() || "Account";
  const accountRole = user?.role === "caregiver" ? "Caregiver" : user?.role === "doctor" ? "Doctor" : "Patient";
  const accountInitials = getInitials(accountName);
  const location = useLocation();
  const navigate = useNavigate();
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [logoutModalOpen, setLogoutModalOpen] = useState(false);
  const [downloadOpen, setDownloadOpen] = useState(false);
  const [toast, setToast] = useState("");
  const [notificationFilter, setNotificationFilter] = useState("All");
  const [readNotificationIds, setReadNotificationIds] = useState<number[]>([3, 4, 5]);
  const [account, setAccount] = useState({
    name: user?.full_name ?? "",
    email: user?.email ?? "",
    phone: "",
  });
  const [editingField, setEditingField] = useState<keyof typeof account | null>(null);
  const [preferredLanguage, setPreferredLanguage] = useState<"English" | "বাংলা">("বাংলা");
  const [consultationMode, setConsultationMode] = useState<"Chat" | "Voice">("Chat");
  const [accessibility, setAccessibility] = useState({
    largerText: false,
    voiceResponses: true,
    reducedMotion: false,
  });
  const [notificationPreferences, setNotificationPreferences] = useState({
    visitUpdates: true,
    carePlanUpdates: true,
    followupReminders: true,
    systemNotifications: true,
  });
  const [settingsDirty, setSettingsDirty] = useState(false);
  const [settingsSaved, setSettingsSaved] = useState(false);
  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [informationModal, setInformationModal] = useState<"privacy" | "about" | null>(null);
  const [consultationInProgress, setConsultationInProgress] = useState(false);
  const [consultationLanguage, setConsultationLanguage] = useState<"English" | "বাংলা">("বাংলা");
  const [voicePermission, setVoicePermission] = useState<"idle" | "requesting" | "granted" | "denied">("idle");
  const [voiceCallActive, setVoiceCallActive] = useState(false);
  const [voiceListening, setVoiceListening] = useState(false);
<<<<<<< Updated upstream
  const [voiceEditing, setVoiceEditing] = useState(false);
  const [voiceSaveUncertain, setVoiceSaveUncertain] = useState(false);
  const [speechVoices, setSpeechVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [voiceChoice, setVoiceChoice] = useState("");
  const [speechRate, setSpeechRate] = useState(0.9);
=======
>>>>>>> Stashed changes
  const [visitSaved, setVisitSaved] = useState(false);
  const [savedVisitLanguage, setSavedVisitLanguage] = useState<"en" | "bn" | null>(null);
  const [reviewInformation, setReviewInformation] = useState<ReviewInformation>({
    concern: "",
    symptoms: "",
    denied: "No explicit symptom denials recorded",
    timeline: "",
    additional: "No additional details extracted",
    healthHistory: NOT_YET_ASKED,
    medications: NOT_YET_ASKED,
    allergies: NOT_YET_ASKED,
    unknown: "No other missing information listed",
  });
  const [chatDraft, setChatDraft] = useState("");
  const [chatMessages, setChatMessages] = useState<{ author: string; text: string }[]>([]);
  const [assistantThinking, setAssistantThinking] = useState(false);
  const [voiceTranscript, setVoiceTranscript] = useState("");
  const [voiceTurnEditing, setVoiceTurnEditing] = useState(false);
  const [voiceSafetyAlert, setVoiceSafetyAlert] = useState("");
  const [voiceTranscriptHistory, setVoiceTranscriptHistory] = useState<string[]>([]);
  const [pendingVoiceText, setPendingVoiceText] = useState("");
  const pendingVoiceTextRef = useRef("");
  const [voiceResponse, setVoiceResponse] = useState("");
  const [activeVisitId, setActiveVisitId] = useState<string | null>(null);
  const [activeVisit, setActiveVisit] = useState<ApiVisit | null>(null);
  const [savedVisits, setSavedVisits] = useState<ApiVisitSummary[]>([]);
  const [visitApiAvailable, setVisitApiAvailable] = useState<boolean | null>(null);
  const [visitApiError, setVisitApiError] = useState("");
  const [conversationProgress, setConversationProgress] = useState<ConversationProgress>(EMPTY_CONVERSATION_PROGRESS);
  const conversationStarting = useRef(false);
  const activeVisitIdRef = useRef<string | null>(null);
  const reviewTransitionInProgress = useRef(false);
  const confirmationSaveInProgress = useRef(false);
  const confirmationTransitionStarted = useRef<number | null>(null);
  const [reviewTransitioning, setReviewTransitioning] = useState(false);
  const [confirmationSaving, setConfirmationSaving] = useState(false);
  const [editingReviewField, setEditingReviewField] = useState<ReviewFieldKey | null>(null);
  const [reviewDraftValue, setReviewDraftValue] = useState("");
  const [editingClinicalFact, setEditingClinicalFact] = useState<string | null>(null);
  const [clinicalFactDraftValue, setClinicalFactDraftValue] = useState("");
  const [clinicalFactCorrections, setClinicalFactCorrections] = useState<Record<string, string>>({});
  const [reviewConfirmed, setReviewConfirmed] = useState(false);
  const [followupParentId, setFollowupParentId] = useState<string | null>(null);
  const [followupRelationship, setFollowupRelationship] = useState<{ visitId: string; follow_up_of: string } | null>(null);
  const [previousFollowupVisit, setPreviousFollowupVisit] = useState<ApiVisit | null>(null);
  const [previousContextExpanded, setPreviousContextExpanded] = useState(true);
  const voiceStream = useRef<MediaStream | null>(null);
  const recognitionRef = useRef<SpeechRecognitionInstance | null>(null);
  const voiceSessionRef = useRef(false);
<<<<<<< Updated upstream
  const voiceEditingRef = useRef(false);
  const voiceTranscriptRef = useRef("");
  const voiceSilenceTimerRef = useRef<number | null>(null);
  const voiceFinalizeTimerRef = useRef<number | null>(null);
  const voiceFinalizingRef = useRef(false);
  const voiceListeningRef = useRef(false);
  const voiceSpeechActiveRef = useRef(false);
  const voiceEndCandidateRef = useRef(false);
  const voiceHasFinalRef = useRef(false);
  const voiceRecognitionFailuresRef = useRef(0);
  const playbackEpochRef = useRef(0);

  useEffect(() => {
    if (!("speechSynthesis" in window)) return;
    const synthesis = window.speechSynthesis;
    const loadVoices = () => setSpeechVoices(synthesis.getVoices());
    loadVoices();
    synthesis.addEventListener("voiceschanged", loadVoices);
    return () => synthesis.removeEventListener("voiceschanged", loadVoices);
  }, []);
=======
  const voiceTurnEditingRef = useRef(false);
  const voiceAwaitingResponseRef = useRef(false);
  const voiceTranscriptRef = useRef("");
  const voiceSafetyAlertRef = useRef(false);
  const voiceScreenEpochRef = useRef(0);
  const voicePlaybackEpochRef = useRef(0);
>>>>>>> Stashed changes

  const activeNav = location.pathname.startsWith("/patient/settings")
    ? "Settings"
    : location.pathname.startsWith("/patient/notifications")
      ? "Notifications"
      : location.pathname.startsWith("/patient/care-plan")
        ? "Care Plan"
        : location.pathname.startsWith("/patient/profile")
          ? "Patient Profile"
          : location.pathname.startsWith("/patient/visit/summary") || location.pathname.startsWith("/patient/follow-up/summary")
            ? "My Visits"
            : location.pathname.startsWith("/patient/visits")
              ? "My Visits"
              : location.pathname.startsWith("/patient/start-visit") || location.pathname.startsWith("/patient/visit/") || location.pathname.startsWith("/patient/follow-up")
                ? "Start a Visit"
                : "Home";

  const consultationBlocker = useBlocker(({ currentLocation, nextLocation }) =>
    consultationInProgress
    && (currentLocation.pathname === "/patient/visit/chat" || currentLocation.pathname === "/patient/visit/voice" || currentLocation.pathname === "/patient/follow-up/chat" || currentLocation.pathname === "/patient/follow-up/voice")
    && currentLocation.pathname !== nextLocation.pathname
    && nextLocation.pathname !== "/patient/visit/review"
    && nextLocation.pathname !== "/patient/follow-up/review"
  );

  useEffect(() => {
    const protectActiveConsultation = (event: BeforeUnloadEvent) => {
      if (!consultationInProgress) return;
      event.preventDefault();
    };
    window.addEventListener("beforeunload", protectActiveConsultation);
    return () => window.removeEventListener("beforeunload", protectActiveConsultation);
  }, [consultationInProgress]);

  useEffect(() => {
    if (location.pathname === "/patient/visit/chat") {
      setConsultationMode("Chat");
      setConsultationInProgress(true);
    }
    if (location.pathname === "/patient/visit/voice") {
      setConsultationMode("Voice");
      setConsultationInProgress(true);
    }
    if (location.pathname === "/patient/follow-up/chat") {
      setConsultationMode("Chat");
      setConsultationInProgress(true);
    }
    if (location.pathname === "/patient/follow-up/voice") {
      setConsultationMode("Voice");
      setConsultationInProgress(true);
    }
  }, [location.pathname]);

  useEffect(() => {
    if (!location.pathname.endsWith("/review") || confirmationTransitionStarted.current === null) return;
    const startedAt = confirmationTransitionStarted.current;
    let secondFrame = 0;
    const firstFrame = window.requestAnimationFrame(() => {
      secondFrame = window.requestAnimationFrame(() => {
        console.info(`confirmation_transition_ms=${(performance.now() - startedAt).toFixed(1)}`);
        confirmationTransitionStarted.current = null;
        reviewTransitionInProgress.current = false;
        setReviewTransitioning(false);
      });
    });
    return () => {
      window.cancelAnimationFrame(firstFrame);
      if (secondFrame) window.cancelAnimationFrame(secondFrame);
    };
  }, [location.pathname]);

  const queryVisitId = readVisitUuid(new URLSearchParams(location.search).get("visitId"));
  const rawDetailVisitId = location.pathname.startsWith("/patient/visits/")
    ? location.pathname.split("/").pop() ?? null
    : null;
  const detailVisitId: string | number | null = rawDetailVisitId
    ? readVisitUuid(rawDetailVisitId) ?? (Number(rawDetailVisitId) || null)
    : null;

  useEffect(() => {
    let mounted = true;
    listVisits()
      .then((visits) => {
        if (!mounted) return;
        setSavedVisits(visits);
        setVisitApiAvailable(true);
        setVisitApiError("");
      })
      .catch((error: Error) => {
        if (!mounted) return;
        setVisitApiAvailable(false);
        setVisitApiError(error.message);
      });
    return () => { mounted = false; };
  }, []);

  useEffect(() => {
    if (!queryVisitId) return;
    let mounted = true;
    setActiveVisitId(queryVisitId);
    activeVisitIdRef.current = queryVisitId;
    getConversation(queryVisitId)
      .then((detail) => {
        if (!mounted) return;
        setActiveVisit(detail.visit);
        if (detail.visit.follow_up_of) {
          setFollowupParentId(detail.visit.follow_up_of);
          void getVisit(detail.visit.follow_up_of).then((parent) => { if (mounted) setPreviousFollowupVisit(parent); }).catch(() => {});
        }
        setConversationProgress(detail.progress);
        setChatMessages(detail.messages.map((message) => ({ author: message.author, text: message.text })));
        setVoiceResponse([...detail.messages].reverse().find((message) => message.author === "CARETAI")?.text ?? "");
        setVoiceTranscriptHistory(detail.messages.filter((message) => message.author !== "CARETAI").map((message) => message.text));
        setConsultationMode(detail.visit.mode);
        setConsultationLanguage(detail.visit.language);
        setReviewInformation(getPatientReviewInformation(detail.visit));
      })
      .catch((error: Error) => { if (mounted) setVisitApiError(error.message); });
    return () => { mounted = false; };
  }, [queryVisitId]);

  useEffect(() => {
    if (typeof detailVisitId !== "string") {
      setDetailVisit(null);
      return;
    }
    let mounted = true;
    getVisit(detailVisitId)
      .then((visit) => {
        if (!mounted) return;
        setDetailVisit(visit);
        setVisitApiAvailable(true);
      })
      .catch((error: Error) => {
        if (mounted && visitApiAvailable !== true) setVisitApiError(error.message);
      });
    return () => { mounted = false; };
  }, [detailVisitId, visitApiAvailable]);

  const [detailVisit, setDetailVisit] = useState<ApiVisit | null>(null);
  const notify = (message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(""), 2400);
  };

  const navigatePatient = (label: string) => {
    const destination = patientRoutes[label];
    if (destination) navigate(destination);
    setNotificationsOpen(false);
    setMobileNavOpen(false);
  };

  const medications = [
    { name: "Medicine A", schedule: [1, 1, 1], dose: "1 tablet", duration: "5 days", instruction: "After meals" },
    { name: "Medicine B", schedule: [1, 1, 0], dose: "1 spoon", duration: "7 days", instruction: "As directed by doctor" },
  ];

  const dietItems = [
    { name: "Milk", schedule: [0, 1, 1], instruction: "Include as recommended." },
    { name: "Fruit", schedule: [1, 0, 1], instruction: "Include fresh fruit in the daily routine." },
  ];

  const notifications: {
    id: number;
    icon: IconName;
    title: string;
    description: string;
    time: string;
    action: string;
    category: "Visit" | "Care Plan" | "Follow-up" | "System";
    destination: string;
  }[] = [
    {
      id: 1,
      icon: "clipboard",
      title: "Your care plan has been updated",
      description: "Your doctor added new recommendations to a recent visit.",
      time: "2 hours ago",
      action: "View Care Plan",
      category: "Care Plan",
      destination: "/patient/care-plan",
    },
    {
      id: 2,
      icon: "calendar",
      title: "Follow-up reminder",
      description: "Your recommended follow-up is coming up on October 5, 2026.",
      time: "Yesterday",
      action: "View Follow-up",
      category: "Follow-up",
      destination: "/patient/follow-up",
    },
    {
      id: 3,
      icon: "checkDocument",
      title: "A recent visit was reviewed",
      description: "Your doctor has reviewed your confirmed visit information.",
      time: "Sep 29, 2026",
      action: "View Visits",
      category: "Visit",
      destination: "/patient/visits",
    },
    {
      id: 4,
      icon: "chat",
      title: "A recent visit was confirmed",
      description: "Your consultation information has been successfully confirmed and saved.",
      time: "Sep 28, 2026",
      action: "View Visits",
      category: "Visit",
      destination: "/patient/visits",
    },
    {
      id: 5,
      icon: "stethoscope",
      title: "Doctor recommendations available",
      description: "Recommendations have been added to your recent visit.",
      time: "Sep 28, 2026",
      action: "View Care Plan",
      category: "Care Plan",
      destination: "/patient/care-plan",
    },
  ];

  const unreadCount = notifications.filter((item) => !readNotificationIds.includes(item.id)).length;
  const visibleNotifications = notifications.filter((item) => {
    if (notificationFilter === "All") return true;
    if (notificationFilter === "Unread") return !readNotificationIds.includes(item.id);
    return item.category === notificationFilter;
  });

  const openNotification = (id: number, destination: string, category: string) => {
    setReadNotificationIds((current) => current.includes(id) ? current : [...current, id]);
    setNotificationsOpen(false);
    if (category === "Follow-up") {
      setFollowupParentId(null);
    }
    navigate(destination);
    notify(`${category} update opened`);
  };

  const Schedule = ({ values }: { values: number[] }) => (
    <div className="dose-schedule" aria-label={`${values.join(" plus ")} for morning, noon, and night`}>
      <div className="dose-schedule__numbers"><strong>{values[0]}</strong><span>+</span><strong>{values[1]}</strong><span>+</span><strong>{values[2]}</strong></div>
      <div className="dose-schedule__labels"><span>Morning</span><span>Noon</span><span>Night</span></div>
    </div>
  );

  const printCarePlan = () => {
    setDownloadOpen(false);
    notify("Opening print dialog — choose Save as PDF");
    window.setTimeout(() => window.print(), 250);
  };

  const downloadCarePlanImage = () => {
    setDownloadOpen(false);
    const canvas = document.createElement("canvas");
    canvas.width = 1200;
    canvas.height = 1600;
    const context = canvas.getContext("2d");
    if (!context) return;
    const ink = "#243235";
    const soft = "#5f6d6f";
    const teal = "#247d7b";
    const line = "#dfe6e3";
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    const text = (value: string, x: number, y: number, size = 20, color = ink, weight = 400) => {
      context.fillStyle = color;
      context.font = `${weight} ${size}px DM Sans, Arial, sans-serif`;
      context.fillText(value, x, y);
    };
    const rule = (y: number) => {
      context.strokeStyle = line;
      context.beginPath();
      context.moveTo(75, y);
      context.lineTo(1125, y);
      context.stroke();
    };
    text("CARETAI", 75, 90, 28, teal, 700);
    text("PATIENT CARE PLAN", 75, 145, 16, teal, 700);
    text(patientName, 75, 195, 34, ink, 700);
    if (patientAgeLabel) text(patientAgeLabel, 75, 228, 18, soft);
    text("Last updated: September 28, 2026 · Updated by Doctor", 650, 195, 15, soft);
    rule(265);
    text("MEDICATIONS", 75, 315, 17, teal, 700);
    text("Medicine A", 75, 365, 23, ink, 700);
    text("1 + 1 + 1", 75, 405, 28, teal, 700);
    text("Morning     Noon     Night", 75, 435, 15, soft);
    text("Dose: 1 tablet · Duration: 5 days · After meals", 75, 475, 16, soft);
    text("Medicine B", 650, 365, 23, ink, 700);
    text("1 + 1 + 0", 650, 405, 28, teal, 700);
    text("Morning     Noon     Night", 650, 435, 15, soft);
    text("Dose: 1 spoon · Duration: 7 days · As directed by doctor", 650, 475, 16, soft);
    rule(525);
    text("DIET & FOOD", 75, 575, 17, teal, 700);
    text("Milk", 75, 625, 22, ink, 700);
    text("0 + 1 + 1", 75, 665, 27, teal, 700);
    text("Morning     Noon     Night", 75, 695, 15, soft);
    text("Fruit", 650, 625, 22, ink, 700);
    text("1 + 0 + 1", 650, 665, 27, teal, 700);
    text("Morning     Noon     Night", 650, 695, 15, soft);
    rule(750);
    text("RECOMMENDED TESTS", 75, 800, 17, teal, 700);
    text("CBC", 75, 850, 22, ink, 700);
    text("Recommended · Complete and share at follow-up", 75, 885, 16, soft);
    text("Blood Sugar", 650, 850, 22, ink, 700);
    text("Recommended", 650, 885, 16, soft);
    rule(940);
    text("DOCTOR'S INSTRUCTIONS", 75, 990, 17, teal, 700);
    text("Continue following the recommended routine and monitor the reported symptoms.", 75, 1035, 17, ink);
    text("Bring any relevant test reports to the follow-up.", 75, 1065, 17, ink);
    text("Added by Doctor · September 28, 2026", 75, 1105, 14, soft);
    rule(1150);
    text("FOLLOW-UP", 75, 1200, 17, teal, 700);
    text("Recommended follow-up", 75, 1245, 19, ink, 700);
    text("October 5, 2026", 75, 1282, 27, teal, 700);
    text("Return for follow-up or start a new visit if more information needs to be reported.", 75, 1320, 16, soft);
    rule(1385);
    text("This care plan contains recommendations provided by a doctor and cannot be edited by the patient.", 75, 1435, 14, soft);
    text("This tool collects information for a doctor; it does not provide a diagnosis.", 75, 1480, 14, soft);
    const link = document.createElement("a");
    link.download = `CARETAI-Care-Plan-${patientName.replace(/[^a-z0-9]+/gi, "-")}.png`;
    link.href = canvas.toDataURL("image/png");
    link.click();
    notify("Care Plan image downloaded");
  };

  const updateSetting = (callback: () => void) => {
    callback();
    setSettingsDirty(true);
    setSettingsSaved(false);
  };

  const saveSettings = () => {
    setEditingField(null);
    setSettingsDirty(false);
    setSettingsSaved(true);
    window.setTimeout(() => setSettingsSaved(false), 3000);
  };

  const startConsultation = (mode: "Chat" | "Voice") => {
    setConsultationMode(mode);
    setConsultationInProgress(true);
    stopVoiceCall("new-consultation");
    setVoicePermission("idle");
<<<<<<< Updated upstream
    voiceEditingRef.current = false;
    setVoiceEditing(false);
    voiceTranscriptRef.current = "";
    setVoiceSaveUncertain(false);
    if (followupParentId && mode === "Voice") {
      setVoiceTranscript("");
      setVoiceTranscriptHistory([]);
      setVoiceResponse(consultationLanguage === "বাংলা" ? "আগের ভিজিটের পর থেকে কী পরিবর্তন হয়েছে?" : "What has changed since your last visit?");
      navigate("/patient/follow-up/voice");
      return;
    }
    if (!followupParentId) {
      activeVisitIdRef.current = null;
      setActiveVisitId(null);
      setActiveVisit(null);
      setChatMessages([]);
      setVoiceTranscript("");
      setVoiceTranscriptHistory([]);
      setVoiceResponse(consultationLanguage === "বাংলা" ? "আপনার প্রধান সমস্যাটি বলুন।" : "Please describe the main concern.");
      setConversationProgress(EMPTY_CONVERSATION_PROGRESS);
      setVisitApiError("");
      navigate(`/patient/visit/${mode === "Chat" ? "chat" : "voice"}`);
      return;
    }
    if (mode === "Chat") {
      setChatMessages(followupParentId
        ? (consultationLanguage === "বাংলা"
          ? [
              { author: "CARETAI", text: "আগের ভিজিটের পর থেকে কাশি কি ভালো হয়েছে, খারাপ হয়েছে, নাকি একই আছে?" },
              { author: accountName, text: "কাশি এখন অনেক ভালো এবং রাতে কম হচ্ছে।" },
              { author: "CARETAI", text: "ঘুমের সমস্যা কি আগের চেয়ে কমেছে? নতুন কোনো সমস্যা আছে?" },
              { author: accountName, text: "ঘুম ভালো হয়েছে, তবে গলায় নতুন একটু অস্বস্তি আছে।" },
            ]
          : [
              { author: "CARETAI", text: "Since the previous visit, is the cough better, worse, or about the same?" },
              { author: accountName, text: "The cough is much better and happens less often at night." },
              { author: "CARETAI", text: "Has sleep improved, and is there anything new?" },
              { author: accountName, text: "Sleep has improved, but there is some new throat discomfort." },
            ])
        : consultationLanguage === "বাংলা"
        ? [
            { author: "CARETAI", text: `হ্যালো ${accountName}। ${patientName}-এর কী সমস্যা হচ্ছে?` },
            { author: accountName, text: "কাশি প্রায় পাঁচ দিন ধরে হচ্ছে।" },
            { author: "CARETAI", text: "কাশি কখন থেকে হচ্ছে?" },
            { author: accountName, text: "রাতে বেশি হয়, তাই ঘুমাতে সমস্যা হচ্ছে।" },
          ]
        : [
            { author: "CARETAI", text: `Hello ${accountName}. What problem are you experiencing?` },
            { author: accountName, text: "The cough has been present for about five days." },
            { author: "CARETAI", text: "How long has the cough been present?" },
            { author: accountName, text: "It is worse at night, so I am having difficulty sleeping." },
          ]);
    }
    setVoiceTranscript(followupParentId
      ? (consultationLanguage === "বাংলা" ? "কাশি এখন অনেক ভালো এবং রাতে কম হচ্ছে।" : "The cough is much better and happens less often at night.")
      : consultationLanguage === "বাংলা" ? "আমার পাঁচ দিন ধরে কাশি হচ্ছে।" : "The cough has been present for about five days.");
    setVoiceTranscriptHistory(followupParentId
      ? (consultationLanguage === "বাংলা"
        ? ["কাশি এখন অনেক ভালো এবং রাতে কম হচ্ছে।", "ঘুম ভালো হয়েছে, তবে গলায় নতুন একটু অস্বস্তি আছে।"]
        : ["The cough is much better and happens less often at night.", "Sleep has improved, but there is some new throat discomfort."])
      : consultationLanguage === "বাংলা"
        ? ["আমার পাঁচ দিন ধরে কাশি হচ্ছে।", "রাতে কাশি বেশি হয়, তাই ঘুমাতে সমস্যা হচ্ছে।"]
        : ["The cough has been present for about five days.", "It is worse at night, so I am having difficulty sleeping."]);
=======
    activeVisitIdRef.current = null;
    setActiveVisitId(null);
    setActiveVisit(null);
    setChatMessages([]);
    setVoiceTranscript("");
    voiceTranscriptRef.current = "";
    voiceTurnEditingRef.current = false;
    voiceAwaitingResponseRef.current = false;
    setVoiceTurnEditing(false);
    voiceSafetyAlertRef.current = false;
    setVoiceSafetyAlert("");
    setVoiceTranscriptHistory([]);
    pendingVoiceTextRef.current = "";
    setPendingVoiceText("");
>>>>>>> Stashed changes
    const initialVoiceQuestion = followupParentId
      ? (consultationLanguage === "বাংলা" ? "আগের ভিজিটের পর থেকে কী পরিবর্তন হয়েছে?" : "What has changed since your last visit?")
      : (consultationLanguage === "বাংলা" ? "আপনার কী সমস্যা হচ্ছে?" : "What problem are you experiencing?");
    setVoiceResponse(initialVoiceQuestion);
    setConversationProgress(EMPTY_CONVERSATION_PROGRESS);
    setVisitApiError("");
    const routeBase = followupParentId ? "/patient/follow-up" : "/patient/visit";
    navigate(`${routeBase}/${mode === "Chat" ? "chat" : "voice"}`);
  };

  const languageCode = consultationLanguage === "বাংলা" ? "bn" : "en";

<<<<<<< Updated upstream
  const clearVoiceSilenceTimer = () => {
    if (voiceSilenceTimerRef.current !== null) window.clearTimeout(voiceSilenceTimerRef.current);
    voiceSilenceTimerRef.current = null;
  };

  const clearVoiceFinalizeTimer = () => {
    if (voiceFinalizeTimerRef.current !== null) window.clearTimeout(voiceFinalizeTimerRef.current);
    voiceFinalizeTimerRef.current = null;
  };

  const completeVoiceFinalization = (language: "English" | "বাংলা") => {
    if (!voiceFinalizingRef.current || !voiceSessionRef.current) return;
    voiceFinalizingRef.current = false;
    clearVoiceFinalizeTimer();
    const text = voiceTranscriptRef.current.trim();
    if (!text) return;
    voiceEditingRef.current = true;
    pauseRecognition();
    // Some browsers stop without producing a final result. Preserve and send
    // the latest words instead of silently stalling the call.
    void persistPatientMessage(text, "Voice", language);
  };

  const pauseRecognition = () => {
    const recognition = recognitionRef.current;
    recognitionRef.current = null;
    voiceListeningRef.current = false;
    setVoiceListening(false);
    voiceSpeechActiveRef.current = false;
    if (!recognition) return;
    recognition.onstart = recognition.onend = recognition.onspeechstart = recognition.onspeechend = recognition.onsoundstart = recognition.onsoundend = recognition.onresult = recognition.onerror = null;
=======
  const pauseRecognition = () => {
    const recognition = recognitionRef.current as (SpeechRecognitionInstance & { onend: (() => void) | null }) | null;
    recognitionRef.current = null;
    setVoiceListening(false);
    if (!recognition) return;
    recognition.onstart = null;
    recognition.onresult = null;
    recognition.onerror = null;
    recognition.onend = null;
>>>>>>> Stashed changes
    try { recognition.stop(); } catch { /* Already stopped. */ }
  };

  const speakResponse = (text: string, language: "English" | "বাংলা" = consultationLanguage) => {
<<<<<<< Updated upstream
    const epoch = ++playbackEpochRef.current;
    clearVoiceSilenceTimer();
    pauseRecognition();
    const resume = () => {
      if (epoch !== playbackEpochRef.current || !voiceSessionRef.current || voiceEditingRef.current) return;
      try { startSpeechRecognition(language); } catch {
        stopVoiceCall("recognition-start-failed");
        voiceEditingRef.current = true;
        setVoiceEditing(true);
        notify("Listening could not start. You can correct and send the answer, or use chat.");
      }
    };
    if (!("speechSynthesis" in window)) {
      notify("Voice playback is unavailable; read the question on screen.");
      resume();
=======
    // Invalidate callbacks from canceled speech before starting the next utterance.
    const playbackEpoch = ++voicePlaybackEpochRef.current;
    pauseRecognition();
    const resumeListening = () => {
      if (playbackEpoch !== voicePlaybackEpochRef.current || !voiceSessionRef.current || voiceTurnEditingRef.current || voiceAwaitingResponseRef.current) return;
      try { startSpeechRecognition(language); } catch {
        stopVoiceCall();
        setVoiceTurnEditing(true);
        voiceTurnEditingRef.current = true;
        notify("Listening could not start. Correct the words and send them, or use chat.");
      }
    };
    if (!("speechSynthesis" in window)) {
      notify("Voice output is not supported by this browser; read the question on screen.");
      resumeListening();
>>>>>>> Stashed changes
      return;
    }
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = language === "বাংলা" ? "bn-BD" : "en-US";
<<<<<<< Updated upstream
    utterance.rate = speechRate;
    const voices = window.speechSynthesis.getVoices();
    const prefix = language === "বাংলা" ? "bn" : "en";
    const matching = voices.filter((voice) => voice.lang.toLowerCase().split("-")[0] === prefix);
    const selected = matching.find((voice) => voice.voiceURI === voiceChoice)
      ?? matching.find((voice) => voice.lang.toLowerCase() === utterance.lang.toLowerCase())
      ?? matching[0];
    if (!selected) {
      notify(language === "বাংলা" ? "বাংলা ভয়েস পাওয়া যায়নি; প্রশ্নটি পড়ুন।" : "No English voice is available; read the question on screen.");
      resume();
      return;
    }
    utterance.voice = selected;
    utterance.onend = resume;
    utterance.onerror = () => {
      if (epoch !== playbackEpochRef.current) return;
      notify("Voice playback failed; read the question on screen.");
      resume();
    };
    try { window.speechSynthesis.speak(utterance); } catch {
      notify("Voice playback failed; read the question on screen.");
      resume();
    }
=======
    utterance.rate = 0.95;
    const voices = window.speechSynthesis.getVoices();
    const matchingVoice = voices.find((voice) => voice.lang.toLowerCase() === utterance.lang.toLowerCase())
      ?? voices.find((voice) => voice.lang.toLowerCase().startsWith(language === "বাংলা" ? "bn" : "en"));
    if (matchingVoice) utterance.voice = matchingVoice;
    else notify(language === "বাংলা" ? "বাংলা ভয়েস পাওয়া যায়নি; প্রশ্নটি পর্দায় পড়ুন।" : "No English voice was found; read the question on screen.");
    utterance.onend = resumeListening;
    utterance.onerror = () => {
      if (playbackEpoch !== voicePlaybackEpochRef.current) return;
      notify("Voice playback failed; read the question on screen.");
      resumeListening();
    };
    window.speechSynthesis.speak(utterance);
>>>>>>> Stashed changes
  };

  const updatePendingVoiceText = (text: string) => {
    pendingVoiceTextRef.current = text;
    setPendingVoiceText(text);
  };

  const persistPatientMessage = async (text: string, mode: "Chat" | "Voice" = consultationMode, language: "English" | "বাংলা" = consultationLanguage) => {
    if (conversationStarting.current) return;
    conversationStarting.current = true;
    if (mode === "Voice") traceVoice(activeVisitIdRef.current ? "submit-next" : "submit-first");
    setAssistantThinking(true);
    if (mode === "Voice") {
      setVoiceResponse(language === "বাংলা" ? "আপনার উত্তরটি পর্যালোচনা করা হচ্ছে…" : "Considering your reply…");
    }
    try {
      if (!activeVisitIdRef.current) {
        const started = await startConversation({
          main_concern: text,
          mode,
          language,
          reporter: user?.role === "caregiver" ? "Caregiver" : "Patient",
          ...(followupParentId ? { follow_up_of: followupParentId } : {}),
        });
        if (mode === "Voice") traceVoice("submit-first-succeeded");
        const visitId = started.visit.id;
        activeVisitIdRef.current = visitId;
        setActiveVisitId(visitId);
        setActiveVisit(started.visit);
        setConversationProgress(started.progress);
        setChatMessages(started.messages.map((message) => ({ author: message.author, text: message.text })));
        const assistantText = started.next_question ?? started.messages[started.messages.length - 1]?.text ?? "";
<<<<<<< Updated upstream
        if (mode === "Voice") {
          voiceTranscriptRef.current = "";
          setVoiceTranscript("");
          setVoiceTranscriptHistory((current) => [...current, text]);
          voiceEditingRef.current = false;
          setVoiceEditing(false);
          setVoiceSaveUncertain(false);
        }
=======
        voiceAwaitingResponseRef.current = false;
>>>>>>> Stashed changes
        setVoiceResponse(assistantText);
        setSavedVisitLanguage(language === "বাংলা" ? "bn" : "en");
        if (started.progress.completed || started.progress.stopped_for_safety) {
          transitionToPatientReview(visitId, started.visit, started.progress);
          if (mode === "Voice" && started.progress.stopped_for_safety && assistantText) speakResponse(assistantText, language);
        } else {
          navigate(`${location.pathname}?visitId=${visitId}`, { replace: true });
          if (mode === "Voice" && started.next_question && voiceSessionRef.current) speakResponse(started.next_question, language);
        }
        void listVisits().then((visits) => {
          setSavedVisits(visits);
          setVisitApiAvailable(true);
          setVisitApiError("");
        }).catch(() => {});
      } else {
        const result = await sendConversationMessage(activeVisitIdRef.current, text);
        if (mode === "Voice") traceVoice("submit-next-succeeded");
        setActiveVisit(result.visit);
        setConversationProgress(result.progress);
        setChatMessages((current) => [
          ...current,
          { author: result.message.author, text: result.message.text },
          { author: result.assistant_message.author, text: result.assistant_message.text },
        ]);
<<<<<<< Updated upstream
        if (mode === "Voice") {
          voiceTranscriptRef.current = "";
          setVoiceTranscript("");
          setVoiceTranscriptHistory((current) => [...current, text]);
          voiceEditingRef.current = false;
          setVoiceEditing(false);
          setVoiceSaveUncertain(false);
        }
        setVoiceResponse(result.assistant_message.text);
        if (result.progress.completed || result.progress.stopped_for_safety) {
          transitionToPatientReview(activeVisitIdRef.current, result.visit, result.progress);
        } else if (mode === "Voice" && voiceSessionRef.current) {
=======
        voiceAwaitingResponseRef.current = false;
        setVoiceResponse(result.assistant_message.text);
        if (result.progress.completed || result.progress.stopped_for_safety) {
          transitionToPatientReview(activeVisitIdRef.current, result.visit, result.progress);
          if (mode === "Voice" && result.progress.stopped_for_safety) speakResponse(result.assistant_message.text, language);
        } else if (mode === "Voice") {
>>>>>>> Stashed changes
          speakResponse(result.assistant_message.text, language);
        }
        void listVisits().then(setSavedVisits).catch(() => {});
      }
      if (mode === "Voice") setVoiceTranscriptHistory((current) => [...current, text]);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not save this response.";
      if (mode === "Chat") setChatDraft(text);
      if (mode === "Voice") {
<<<<<<< Updated upstream
        traceVoice("submit-failed");
        voiceEditingRef.current = true;
        setVoiceEditing(true);
        setVoiceSaveUncertain(true);
=======
        voiceAwaitingResponseRef.current = false;
        updatePendingVoiceText([text, pendingVoiceTextRef.current].filter(Boolean).join(" ")); 
        setVoiceResponse(language === "বাংলা"
          ? "উত্তরটি সংরক্ষিত হয়েছে কি না নিশ্চিত নয়। আবার পাঠানোর আগে কথোপকথন দেখুন।"
          : "Could not verify that your response was saved. Check the conversation before sending it again.");
>>>>>>> Stashed changes
      }
      setVisitApiError(message);
      notify(message);
    } finally {
      conversationStarting.current = false;
      setAssistantThinking(false);
    }
  };

<<<<<<< Updated upstream
  const scheduleVoiceTurn = (language: "English" | "বাংলা") => {
    clearVoiceSilenceTimer();
    if (!voiceSessionRef.current || voiceEditingRef.current || voiceFinalizingRef.current || !voiceEndCandidateRef.current || !voiceTranscriptRef.current.trim() || followupParentId) return;
    voiceSilenceTimerRef.current = window.setTimeout(() => {
      voiceSilenceTimerRef.current = null;
      traceVoice("silence-expired");
      if (!voiceSessionRef.current || voiceEditingRef.current || !voiceEndCandidateRef.current) {
        traceVoice("silence-skipped");
        return;
      }
      // A response already being saved is not a reason to lose this turn.
      if (conversationStarting.current) {
        scheduleVoiceTurn(language);
        return;
      }
      const text = voiceTranscriptRef.current.trim();
      if (!text) return;
      if (!voiceHasFinalRef.current) {
        const recognition = recognitionRef.current;
        if (!recognition) {
          // Do not silently abandon words if the browser has stopped listening.
          voiceEditingRef.current = true;
          setVoiceEditing(true);
          notify(language === "বাংলা" ? "কথাগুলো যাচাই করে উত্তর পাঠান।" : "Review your words and send the answer.");
          return;
        }
        // Ask the browser to flush its interim result instead of waiting forever.
        voiceFinalizingRef.current = true;
        traceVoice("request-final-result");
        voiceFinalizeTimerRef.current = window.setTimeout(() => completeVoiceFinalization(language), 5000);
        try { recognition.stop(); } catch { completeVoiceFinalization(language); }
        return;
      }
      voiceEditingRef.current = true;
      pauseRecognition();
      void persistPatientMessage(text, "Voice", language);
    }, 6000);
=======
  const checkVoiceSafety = (text: string, language: "English" | "বাংলা") => {
    if (!text.trim()) return;
    const epoch = voiceScreenEpochRef.current;
    void screenVoiceDraft(text).then((result) => {
      if (epoch !== voiceScreenEpochRef.current || !result.urgent || voiceSafetyAlertRef.current) return;
      voiceSafetyAlertRef.current = true;
      const warning = language === "বাংলা"
        ? "জরুরি লক্ষণ হতে পারে। এখনই স্থানীয় জরুরি নম্বরে কল করুন বা জরুরি বিভাগে যান; অপেক্ষা করবেন না।"
        : "This may be an emergency. Call your local emergency number or go to emergency care now; do not wait.";
      setVoiceSafetyAlert(warning);
      speakResponse(warning, language);
    }).catch(() => {
      if (epoch !== voiceScreenEpochRef.current || voiceSafetyAlertRef.current) return;
      setVoiceSafetyAlert(language === "বাংলা"
        ? "নিরাপত্তা যাচাই করা যায়নি। জরুরি লক্ষণ থাকলে এখনই জরুরি সহায়তা নিন।"
        : "Safety screening is unavailable. If symptoms are urgent, seek emergency help now.");
    });
  };

  const updateVoiceTranscript = (text: string, language: "English" | "বাংলা" = consultationLanguage) => {
    voiceTranscriptRef.current = text;
    setVoiceTranscript(text);
    checkVoiceSafety(text, language);
>>>>>>> Stashed changes
  };

  const startSpeechRecognition = (language: "English" | "বাংলা") => {
    const speechWindow = window as typeof window & {
      SpeechRecognition?: SpeechRecognitionConstructor;
      webkitSpeechRecognition?: SpeechRecognitionConstructor;
    };
    const Recognition = speechWindow.SpeechRecognition || speechWindow.webkitSpeechRecognition;
    if (!Recognition) {
      notify("Speech recognition is not supported by this browser; use chat instead.");
      return false;
    }
    pauseRecognition();
    const base = voiceTranscriptRef.current.trim();
<<<<<<< Updated upstream
    const baseWasFinal = !base || voiceHasFinalRef.current;
    if (!base) {
      voiceHasFinalRef.current = false;
      voiceEndCandidateRef.current = false;
    }
    const recognition = new Recognition();
=======
    const recognition = new Recognition() as SpeechRecognitionInstance & { onend: (() => void) | null };
>>>>>>> Stashed changes
    recognition.lang = language === "বাংলা" ? "bn-BD" : "en-US";
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.onstart = () => {
<<<<<<< Updated upstream
      if (recognitionRef.current !== recognition) return;
      voiceListeningRef.current = true;
      traceVoice("recognition-started");
      setVoiceListening(true);
      // Resume an already-detected pause only if its timer expired during a restart.
      if (voiceSilenceTimerRef.current === null && voiceEndCandidateRef.current) scheduleVoiceTurn(language);
    };
    // Background sound is not necessarily speech. Do not cancel or restart
    // the turn timer for sound events; speech and recognition results do that.
    recognition.onspeechstart = () => {
      if (recognitionRef.current !== recognition) return;
      voiceSpeechActiveRef.current = true;
      voiceEndCandidateRef.current = false;
      voiceHasFinalRef.current = false;
      voiceFinalizingRef.current = false;
      clearVoiceFinalizeTimer();
      clearVoiceSilenceTimer();
    };
    recognition.onspeechend = () => {
      if (recognitionRef.current !== recognition) return;
      voiceSpeechActiveRef.current = false;
      voiceEndCandidateRef.current = true;
      scheduleVoiceTurn(language);
    };
    recognition.onresult = (event) => {
      if (recognitionRef.current !== recognition || voiceEditingRef.current) return;
      const parts: string[] = [];
      let allFinal = event.results.length > 0;
      for (let index = 0; index < event.results.length; index += 1) {
        const part = event.results[index][0].transcript.trim();
        if (part) parts.push(part);
        allFinal &&= event.results[index].isFinal;
      }
      const transcript = [base, ...parts].filter(Boolean).join(" ");
      const isFinal = allFinal && baseWasFinal;
      const changed = transcript !== voiceTranscriptRef.current || isFinal !== voiceHasFinalRef.current;
      voiceTranscriptRef.current = transcript;
      voiceHasFinalRef.current = isFinal;
      traceVoice(allFinal ? "recognition-final" : "recognition-interim");
      voiceRecognitionFailuresRef.current = 0;
      setVoiceTranscript(transcript);
      if (voiceFinalizingRef.current) return;
      // Some engines repeat an unchanged interim result even after speech ends.
      // Only new words or finalization should restart the quiet period.
      const hadEndCandidate = voiceEndCandidateRef.current;
      voiceEndCandidateRef.current = Boolean(transcript.trim());
      if (!voiceEndCandidateRef.current) clearVoiceSilenceTimer();
      else if (changed || !hadEndCandidate || voiceSilenceTimerRef.current === null) scheduleVoiceTurn(language);
    };
    recognition.onerror = (event) => {
      if (recognitionRef.current !== recognition) return;
      const errorCode = ["no-speech", "aborted", "network", "not-allowed", "service-not-allowed", "audio-capture", "language-not-supported"].includes(event.error) ? event.error : "other";
      traceVoice(`recognition-error:${errorCode}`);
      voiceListeningRef.current = false;
      setVoiceListening(false);
      if (voiceFinalizingRef.current) {
        if (event.error !== "aborted" && event.error !== "no-speech") completeVoiceFinalization(language);
        return;
      }
      if (event.error === "no-speech") return;
      if ((event.error === "aborted" || event.error === "network") && voiceRecognitionFailuresRef.current < 2) {
        voiceRecognitionFailuresRef.current += 1;
        return; // onend restarts recognition without replaying the question.
      }
      stopVoiceCall("recognition-error");
      voiceEditingRef.current = true;
      setVoiceEditing(true);
      notify(language === "বাংলা" ? "শোনা বন্ধ হয়েছে। কথাগুলো যাচাই করুন বা চ্যাট ব্যবহার করুন।" : "Listening stopped. Check your words or use chat.");
=======
      if (recognitionRef.current === recognition) setVoiceListening(true);
    };
    recognition.onresult = (event) => {
      if (recognitionRef.current !== recognition || voiceTurnEditingRef.current) return;
      const parts: string[] = [];
      for (let index = 0; index < event.results.length; index += 1) {
        const part = event.results[index][0].transcript.trim();
        if (part) parts.push(part);
      }
      updateVoiceTranscript([base, ...parts].filter(Boolean).join(" "), language);
    };
    recognition.onerror = (event) => {
      if (recognitionRef.current !== recognition) return;
      setVoiceListening(false);
      // A silence timeout is normal; onend restarts the recognizer.
      if (event.error === "no-speech") return;
      stopVoiceCall();
      voiceTurnEditingRef.current = true;
      setVoiceTurnEditing(true);
      notify(language === "বাংলা" ? "শোনা বন্ধ হয়েছে। কথাগুলো ঠিক করে পাঠান বা চ্যাট ব্যবহার করুন।" : "Listening stopped. Correct the words and send them, or use chat.");
>>>>>>> Stashed changes
    };
    recognition.onend = () => {
      if (recognitionRef.current !== recognition) return;
      recognitionRef.current = null;
<<<<<<< Updated upstream
      traceVoice("recognition-ended");
      voiceListeningRef.current = false;
      setVoiceListening(false);
      voiceSpeechActiveRef.current = false;
      if (voiceFinalizingRef.current) {
        completeVoiceFinalization(language);
        return;
      }
      if (voiceTranscriptRef.current.trim() && !voiceHasFinalRef.current) voiceEndCandidateRef.current = true;
      // Recognizer shutdown alone is not evidence that the answer is complete.
      if (voiceSessionRef.current && !voiceEditingRef.current) {
        try { startSpeechRecognition(language); } catch {
          stopVoiceCall("recognition-restart-failed");
          voiceEditingRef.current = true;
          setVoiceEditing(true);
          notify("Listening stopped. Check your words or use chat.");
=======
      setVoiceListening(false);
      if (voiceSessionRef.current && !voiceTurnEditingRef.current && !voiceAwaitingResponseRef.current) {
        try { startSpeechRecognition(language); } catch {
          stopVoiceCall();
          voiceTurnEditingRef.current = true;
          setVoiceTurnEditing(true);
          notify("Listening stopped. Correct the words and send them, or use chat.");
>>>>>>> Stashed changes
        }
      }
    };
    recognitionRef.current = recognition;
    recognition.start();
    return true;
  };

<<<<<<< Updated upstream
  const resumeVoiceTurn = () => {
    if (!voiceSessionRef.current || voiceSaveUncertain || conversationStarting.current) return;
    voiceEditingRef.current = false;
    setVoiceEditing(false);
    try { startSpeechRecognition(consultationLanguage); } catch {
      stopVoiceCall("recognition-restart-failed");
      voiceEditingRef.current = true;
      setVoiceEditing(true);
      notify("Listening could not restart. Correct the answer or use chat.");
    }
  };

  const reviewVoiceTurn = () => {
    if (!voiceTranscriptRef.current.trim() || conversationStarting.current) return;
    clearVoiceSilenceTimer();
    clearVoiceFinalizeTimer();
    voiceFinalizingRef.current = false;
    voiceEditingRef.current = true;
    setVoiceEditing(true);
    pauseRecognition();
  };

  const sendVoiceTurn = () => {
    const text = voiceTranscriptRef.current.trim();
    if (!text || conversationStarting.current || voiceSaveUncertain || followupParentId) return;
    void persistPatientMessage(text, "Voice", consultationLanguage);
  };

  const requestMicrophone = async () => {
    traceVoice("start-requested");
    setVoicePermission("requesting");
    try {
      voiceStream.current = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      traceVoice("microphone-request-failed");
      stopVoiceCall("microphone-failed");
      setVoicePermission("denied");
      return;
    }
    setVoicePermission("granted");
    const speechWindow = window as typeof window & { SpeechRecognition?: SpeechRecognitionConstructor; webkitSpeechRecognition?: SpeechRecognitionConstructor };
    if (!speechWindow.SpeechRecognition && !speechWindow.webkitSpeechRecognition) {
      stopVoiceCall("recognition-unavailable");
      voiceEditingRef.current = true;
      setVoiceEditing(true);
      notify("Speech recognition is unavailable. Type your answer or use chat.");
      return;
    }
    voiceSessionRef.current = true;
    voiceRecognitionFailuresRef.current = 0;
    voiceEditingRef.current = false;
    setVoiceEditing(false);
    setVoiceCallActive(true);
    traceVoice("session-opened");
    try {
      if (voiceTranscriptRef.current.trim()) {
        // Keep an interrupted answer eligible for submission even if the
        // speaker has already finished and produces no new recognition event.
        voiceEndCandidateRef.current = true;
        startSpeechRecognition(consultationLanguage);
      } else {
        const greeting = voiceResponse || (consultationLanguage === "বাংলা" ? "আপনার কী সমস্যা হচ্ছে?" : "What problem are you experiencing?");
        setVoiceResponse(greeting);
        speakResponse(greeting);
      }
    } catch {
      // A speech-engine failure is not a microphone permission failure.
      stopVoiceCall("recognition-start-failed");
      voiceEditingRef.current = true;
      setVoiceEditing(true);
      notify(consultationLanguage === "বাংলা" ? "ভয়েস শোনা শুরু হয়নি। কথাগুলো নিচে রাখা আছে।" : "Listening could not start. Your words are kept below.");
    }
  };

  const stopVoiceCall = (reason: VoiceStopReason) => {
    traceVoice(`session-stopped:${reason}`);
    voiceSessionRef.current = false;
    clearVoiceSilenceTimer();
    clearVoiceFinalizeTimer();
    voiceFinalizingRef.current = false;
    voiceListeningRef.current = false;
    voiceSpeechActiveRef.current = false;
    voiceEndCandidateRef.current = false;
    ++playbackEpochRef.current;
=======
  const finishVoiceTurn = () => {
    voiceTurnEditingRef.current = true;
    setVoiceTurnEditing(true);
    pauseRecognition();
    checkVoiceSafety(voiceTranscriptRef.current, consultationLanguage);
  };

  const sendVoiceTurn = () => {
    const text = voiceTranscriptRef.current.trim();
    if (!text || conversationStarting.current) return;
    checkVoiceSafety(text, consultationLanguage);
    voiceTranscriptRef.current = "";
    setVoiceTranscript("");
    voiceTurnEditingRef.current = false;
    voiceAwaitingResponseRef.current = true;
    setVoiceTurnEditing(false);
    void persistPatientMessage(text, "Voice", consultationLanguage);
  };

  const sendPendingVoiceText = () => {
    const text = pendingVoiceTextRef.current.trim();
    if (!text || conversationStarting.current) return;
    updatePendingVoiceText("");
    void persistPatientMessage(text, "Voice", consultationLanguage);
  };

  const refreshVoiceConversation = async () => {
    const visitId = activeVisitIdRef.current;
    if (!visitId || conversationStarting.current) return;
    conversationStarting.current = true;
    setAssistantThinking(true);
    try {
      const detail = await getConversation(visitId);
      setActiveVisit(detail.visit);
      setConversationProgress(detail.progress);
      setChatMessages(detail.messages.map((message) => ({ author: message.author, text: message.text })));
      const lastAssistant = [...detail.messages].reverse().find((message) => message.author === "CARETAI");
      if (lastAssistant) setVoiceResponse(lastAssistant.text);
      if (detail.progress.completed || detail.progress.stopped_for_safety) {
        transitionToPatientReview(visitId, detail.visit, detail.progress);
      }
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load the saved conversation.");
    } finally {
      conversationStarting.current = false;
      setAssistantThinking(false);
    }
  };

  const requestMicrophone = async () => {
    setVoicePermission("requesting");
    try {
      voiceStream.current = await navigator.mediaDevices.getUserMedia({ audio: true });
      setVoicePermission("granted");
      voiceSessionRef.current = true;
      voiceTurnEditingRef.current = false;
      setVoiceTurnEditing(false);
      const speechWindow = window as typeof window & { SpeechRecognition?: SpeechRecognitionConstructor; webkitSpeechRecognition?: SpeechRecognitionConstructor };
      if (!speechWindow.SpeechRecognition && !speechWindow.webkitSpeechRecognition) {
        stopVoiceCall();
        voiceTurnEditingRef.current = true;
        setVoiceTurnEditing(true);
        notify("Speech recognition is not supported by this browser; type your answer or use chat.");
        return;
      }
      setVoiceCallActive(true);
      const greeting = voiceResponse || (consultationLanguage === "বাংলা" ? "আপনার কী সমস্যা হচ্ছে?" : "What problem are you experiencing?");
      setVoiceResponse(greeting);
      speakResponse(greeting);
    } catch {
      stopVoiceCall();
      setVoicePermission("denied");
      notify(consultationLanguage === "বাংলা"
        ? "মাইক্রোফোন বা ভয়েস চালু করা যায়নি। অনুমতি ও ব্রাউজার সাপোর্ট দেখুন।"
        : "Could not start the microphone or speech recognition. Check permission and browser support.");
    }
  };

  const stopVoiceCall = () => {
    voiceSessionRef.current = false;
    voiceScreenEpochRef.current += 1;
    voicePlaybackEpochRef.current += 1;
>>>>>>> Stashed changes
    pauseRecognition();
    window.speechSynthesis?.cancel();
    voiceStream.current?.getTracks().forEach((track) => track.stop());
    voiceStream.current = null;
    setVoiceCallActive(false);
  };

  function transitionToPatientReview(visitId: string, visit: ApiVisit, progress: ConversationProgress) {
    reviewTransitionInProgress.current = true;
    confirmationTransitionStarted.current = performance.now();
    setReviewTransitioning(true);
    stopVoiceCall("review");
    setActiveVisitId(visitId);
    activeVisitIdRef.current = visitId;
    setActiveVisit(visit);
    setConversationProgress(progress);
    setReviewInformation(getPatientReviewInformation(visit));
    setClinicalFactCorrections({});
    setEditingClinicalFact(null);
    setEditingReviewField(null);
    setReviewConfirmed(false);
    setConsultationInProgress(false);
    navigate(`${followupParentId ? "/patient/follow-up" : "/patient/visit"}/review?visitId=${visitId}`);
  }

  const finishConsultation = () => {
    if (reviewTransitionInProgress.current) return;
<<<<<<< Updated upstream
    if (voiceTranscriptRef.current.trim() || voiceSaveUncertain || conversationStarting.current) {
      notify(consultationLanguage === "বাংলা" ? "উত্তর প্রক্রিয়া শেষ হওয়ার জন্য অপেক্ষা করুন বা সংরক্ষণের সমস্যা সমাধান করুন।" : "Wait for your answer to be processed or resolve the save error before finishing.");
      return;
    }
    if (!followupParentId && !conversationProgress.completed && !conversationProgress.stopped_for_safety) {
=======
    if (!conversationProgress.completed && !conversationProgress.stopped_for_safety) {
>>>>>>> Stashed changes
      notify(consultationLanguage === "বাংলা"
        ? "সাক্ষাৎকার সম্পূর্ণ করতে CARETAI-এর শেষ প্রশ্নের উত্তর দিন।"
        : "Please answer CARETAI’s final question before moving to confirmation.");
      return;
    }
<<<<<<< Updated upstream
    stopVoiceCall("finish");
    if (!followupParentId) {
=======
    stopVoiceCall();
    {
>>>>>>> Stashed changes
      const visitId = activeVisitIdRef.current;
      if (!visitId) {
        notify(consultationLanguage === "বাংলা" ? "প্রথমে আপনার প্রধান সমস্যাটি বলুন।" : "Please share the main concern before finishing.");
        return;
      }
      reviewTransitionInProgress.current = true;
      setReviewTransitioning(true);
      void createDraftReport(visitId)
        .then(({ visit }) => transitionToPatientReview(visitId, visit, conversationProgress))
        .catch((error: Error) => {
          reviewTransitionInProgress.current = false;
          setReviewTransitioning(false);
          notify(error.message);
        });
      return;
    }
  };

  const confirmVisit = () => {
    if (activeVisitIdRef.current) {
      if (confirmationSaveInProgress.current) return;
      confirmationSaveInProgress.current = true;
      setConfirmationSaving(true);
      const reviewedFields = activeVisit?.clinicalFacts?.facts.length ? clinicalFactCorrections : {
        "Main concern": reviewInformation.concern,
        "Timeline": reviewInformation.timeline,
        "Reported symptoms": reviewInformation.symptoms,
        "Denied symptoms": reviewInformation.denied,
        "Additional information": reviewInformation.additional,
        "Relevant medical history": reviewInformation.healthHistory,
        "Current medicines": reviewInformation.medications,
        "Known allergies": reviewInformation.allergies,
        "Other unknown information": reviewInformation.unknown,
      };
      void confirmVisitApi(activeVisitIdRef.current, reviewedFields)
        .then(async ({ visit }) => {
          confirmationSaveInProgress.current = false;
          setConfirmationSaving(false);
          setActiveVisit(visit);
          setVisitSaved(true);
          setSavedVisitLanguage(languageCode);
          setFollowupRelationship(followupParentId ? { visitId: visit.id, follow_up_of: followupParentId } : null);
          setVisitApiAvailable(true);
          void listVisits().then(setSavedVisits).catch(() => {});
          navigate(`${followupParentId ? "/patient/follow-up" : "/patient/visit"}/summary?visitId=${visit.id}`);
        })
        .catch((error: Error) => {
          confirmationSaveInProgress.current = false;
          setConfirmationSaving(false);
          notify(error.message);
        });
      return;
    }
    notify("No saved visit is available to confirm.");
  };

  const sendChatMessage = () => {
    const value = chatDraft.trim();
    if (!value) return;
    setChatDraft("");
    void persistPatientMessage(value, "Chat", consultationLanguage);
  };

  const changeConsultationLanguage = (language: "English" | "বাংলা") => {
    if (language === consultationLanguage) return;
    if (activeVisitIdRef.current || conversationStarting.current) {
      notify("The language is fixed once a visit starts. Start a new visit to switch languages.");
      return;
    }
    setConsultationLanguage(language);
    notify(`Language changed to ${language}`);
    const nextQuestion = followupParentId
      ? (language === "বাংলা" ? "আগের ভিজিটের পর থেকে কী পরিবর্তন হয়েছে?" : "What has changed since the previous visit?")
      : language === "বাংলা" ? "আপনার কী সমস্যা হচ্ছে?" : "What problem are you experiencing?";
    if (followupParentId && location.pathname === "/patient/follow-up/chat") {
      setChatMessages((current) => [...current, { author: "CARETAI", text: nextQuestion }]);
    }
    if (location.pathname === "/patient/visit/voice" || location.pathname === "/patient/follow-up/voice") {
      setVoiceResponse(nextQuestion);
<<<<<<< Updated upstream
      if (voiceCallActive && !voiceEditingRef.current) speakResponse(nextQuestion, language);
=======
      if (voiceCallActive && !voiceTurnEditingRef.current) speakResponse(nextQuestion, language);
>>>>>>> Stashed changes
    }
  };

  const downloadPatientData = () => {
    const data = JSON.stringify({
      patient: { name: patientName, date_of_birth: patientDateOfBirth ?? null },
      account,
      visits: savedVisits,
    }, null, 2);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([data], { type: "application/json" }));
    link.download = "CARETAI-patient-data.json";
    link.click();
    URL.revokeObjectURL(link.href);
    notify("CARETAI data downloaded");
  };

  const printVisitSummary = () => {
    setDownloadOpen(false);
    notify("Opening print dialog — choose Save as PDF");
    window.setTimeout(() => window.print(), 200);
  };

  const downloadVisitImage = (visit: VisitRecord) => {
    setDownloadOpen(false);
    const canvas = document.createElement("canvas");
    canvas.width = 1400;
    canvas.height = 2300;
    const context = canvas.getContext("2d");
    if (!context) return;
    const ink = "#243235";
    const soft = "#5f6d6f";
    const teal = "#247d7b";
    const line = "#dfe6e3";
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    let y = 90;
    const text = (value: string, x: number, size = 22, color = ink, weight = 400) => {
      context.fillStyle = color;
      context.font = `${weight} ${size}px DM Sans, Arial, sans-serif`;
      context.fillText(value, x, y);
    };
    const wrapped = (value: string, x: number, maxWidth: number, size = 20, color = soft, weight = 400) => {
      context.fillStyle = color;
      context.font = `${weight} ${size}px DM Sans, Arial, sans-serif`;
      const words = value.split(" ");
      let row = "";
      for (const word of words) {
        const next = `${row}${word} `;
        if (context.measureText(next).width > maxWidth && row) {
          context.fillText(row.trim(), x, y);
          y += size * 1.5;
          row = `${word} `;
        } else row = next;
      }
      if (row) {
        context.fillText(row.trim(), x, y);
        y += size * 1.5;
      }
    };
    const rule = () => {
      context.strokeStyle = line;
      context.beginPath();
      context.moveTo(80, y);
      context.lineTo(1320, y);
      context.stroke();
      y += 35;
    };
    const section = (title: string) => {
      y += 20;
      text(title.toUpperCase(), 80, 17, teal, 700);
      y += 34;
    };
    text("CARETAI", 80, 28, teal, 700);
    text("CONFIRMED VISIT SUMMARY", 980, 16, soft, 700);
    y += 58;
    text(`Visit #${visit.id}`, 80, 38, ink, 700);
    text(visit.status, 1120, 18, visit.status === "Reviewed" ? teal : soft, 700);
    y += 38;
    text(`${visit.date}  ·  ${visit.mode} consultation  ·  ${visit.language}`, 80, 18, soft);
    y += 35;
    rule();
    const patientAnswers = getPatientReviewInformation(visit);
    section("Patient-reported information");
    for (const [label, value] of [
      ["Main concern", patientAnswers.concern],
      ["Timeline", patientAnswers.timeline],
      ["Symptoms and pattern", patientAnswers.symptoms],
      ["Other symptoms", patientAnswers.additional],
      ["Current medicines", patientAnswers.medications],
      ["Known allergies", patientAnswers.allergies],
    ]) {
      wrapped(`${label}: ${value}`, 90, 1200, 19, ink, 600);
      y += 5;
    }
    section("Original patient answers");
    for (const quote of visit.quotes?.length ? visit.quotes : visit.reportedInformation) {
      wrapped(`“${quote}”`, 90, 1200, 18, soft);
      y += 8;
    }
    section("Patient and visit details");
    wrapped(`${patientName}${patientAgeLabel ? ` · ${patientAgeLabel}` : ""}`, 80, 1240, 18, soft);
    section("Visit information");
    wrapped(`Visit #${visit.id} · ${visit.date} · ${visit.mode} · ${visit.language} · ${visit.status}${visit.duration ? ` · ${visit.duration}` : ""}`, 80, 1240, 18, ink, 600);
    section("Record overview");
    wrapped(describePatientReportedAnswers(patientAnswers), 80, 1240, 19, ink);
    y += 8;
    section("Not mentioned");
    for (const item of visit.notMentioned) {
      text(`${item.label}: ${item.value}`, 90, 18, soft, 500);
      y += 29;
    }
    section("Clinical review");
    wrapped(visit.review.status === "Reviewed" ? `Reviewed by ${visit.review.doctor} · ${visit.review.date}` : visit.review.status, 80, 1240, 19, ink, 600);
    section("Doctor recommendations");
    if (visit.recommendations) {
      for (const medication of visit.recommendations.medications) {
        wrapped(`${medication.name} — ${medication.dose} · ${medication.schedule} (Morning · Noon · Night) · ${medication.duration} · ${medication.meal}`, 90, 1200, 18, ink, 600);
        wrapped(medication.instruction, 90, 1200, 17, soft);
      }
      for (const test of visit.recommendations.tests) wrapped(`${test.name} — ${test.status}. ${test.instruction}`, 90, 1200, 18, ink, 500);
      for (const diet of visit.recommendations.diet) wrapped(`Diet: ${diet}`, 90, 1200, 18, ink, 500);
      wrapped(`Doctor's instructions: ${visit.recommendations.instructions}`, 90, 1200, 18, ink, 500);
    } else {
      wrapped("No doctor recommendations yet. This visit is currently waiting for doctor review.", 90, 1200, 18, soft);
    }
    if (visit.followup) {
      section("Follow-up");
      wrapped(`${visit.followup.date} — ${visit.followup.instruction}`, 80, 1240, 19, ink, 600);
    }
    y = Math.min(y + 45, 2210);
    rule();
    wrapped("This tool collects information for a doctor; it does not provide a diagnosis.", 80, 1240, 17, soft, 600);
    const link = document.createElement("a");
    link.download = `CARETAI-Visit-${visit.id}-Summary.png`;
    link.href = canvas.toDataURL("image/png");
    link.click();
    notify(`Visit #${visit.id} image downloaded`);
  };

  const startFollowup = (visit: ApiVisit | VisitRecord) => {
    if (typeof visit.id !== "string" || !readVisitUuid(visit.id)) {
      notify("Follow-up requires a saved visit.");
      return;
    }
    setFollowupParentId(visit.id);
    setPreviousFollowupVisit(visit as ApiVisit);
    setConsultationLanguage(visit.language);
    setPreviousContextExpanded(true);
    setReviewConfirmed(false);
    setVisitSaved(false);
    setFollowupRelationship(null);
    navigate("/patient/follow-up");
  };

  const viewPreviousVisit = (visitId: number | string) => {
    window.open(`/patient/visits/${visitId}`, "_blank", "noopener,noreferrer");
  };

  if (activeNav === "Settings") {
    const accountRows: { key: keyof typeof account; label: string; type: string }[] = [
      { key: "name", label: "Name", type: "text" },
      { key: "email", label: "Email", type: "email" },
      { key: "phone", label: "Phone", type: "tel" },
    ];

    return (
      <div className={`app-shell settings-shell ${accessibility.largerText ? "settings-shell--large-text" : ""} ${accessibility.reducedMotion ? "settings-shell--reduced-motion" : ""}`}>
        <PatientSidebar activeNav={activeNav} open={mobileNavOpen} onNavigate={navigatePatient} onLogout={() => setLogoutModalOpen(true)} onClose={() => setMobileNavOpen(false)} />

        <main className="main settings-main">
          <PatientHeader title="Settings" unreadCount={unreadCount} readIds={readNotificationIds} notificationsOpen={notificationsOpen} onToggleNotifications={() => setNotificationsOpen(!notificationsOpen)} onMenu={() => setMobileNavOpen(true)} onNavigate={navigatePatient} onOpenNotification={openNotification} onLogout={() => setLogoutModalOpen(true)} />

          <section className="settings-page-header">
            <div className="eyebrow">Account preferences</div>
            <div className="page-title">Settings</div>
            <p>Manage your account, consultation preferences, and CARETAI experience.</p>
          </section>

          <div className="settings-grid">
            <div className="settings-column">
              <section className="settings-card account-settings-card">
                <div className="settings-card__heading"><span><Icon name="user" size={18} /></span><div><div className="section-title section-title--small">Account</div><p>Your caregiver account details</p></div></div>
                <div className="account-settings-list">
                  {accountRows.map((row) => (
                    <div className="account-settings-row" key={row.key}>
                      <div>
                        <span>{row.label}</span>
                        {editingField === row.key ? (
                          <input
                            type={row.type}
                            value={account[row.key]}
                            aria-label={row.label}
                            autoFocus
                            onChange={(event) => {
                              setAccount({ ...account, [row.key]: event.target.value });
                              setSettingsDirty(true);
                              setSettingsSaved(false);
                            }}
                          />
                        ) : <strong>{account[row.key]}</strong>}
                      </div>
                      <button type="button" onClick={() => setEditingField(editingField === row.key ? null : row.key)}>{editingField === row.key ? "Cancel" : "Edit"}</button>
                    </div>
                  ))}
                </div>
                {editingField && <div className="account-card-action"><Button onClick={saveSettings}>Save Changes</Button></div>}
              </section>

              <section className="settings-card">
                <div className="settings-card__heading"><span><Icon name="chat" size={18} /></span><div><div className="section-title section-title--small">Consultation Preferences</div><p>Choose how CARETAI supports your consultations</p></div></div>
                <div className="preference-group">
                  <div className="setting-label">Preferred Language</div>
                  <div className="segmented-control" aria-label="Preferred language">
                    {(["English", "বাংলা"] as const).map((language) => <button className={preferredLanguage === language ? "active" : ""} type="button" key={language} onClick={() => updateSetting(() => { setPreferredLanguage(language); setConsultationLanguage(language); })}>{language}</button>)}
                  </div>
                  <p>CARETAI will use your selected language during consultations when available.</p>
                </div>
                <div className="preference-group preference-group--mode">
                  <div className="setting-label">Default Consultation Mode</div>
                  <div className="consultation-mode-options">
                    {(["Chat", "Voice"] as const).map((mode) => <button className={consultationMode === mode ? "active" : ""} type="button" key={mode} onClick={() => updateSetting(() => setConsultationMode(mode))}><i />{mode}</button>)}
                    <button className="disabled" type="button" disabled><i />Video <span>Coming Soon</span></button>
                  </div>
                </div>
              </section>

              <section className="settings-card about-settings-card">
                <div className="settings-card__heading"><span><Icon name="brand" size={18} /></span><div><div className="section-title section-title--small">About CARETAI</div><p>Clinical information support for patients and caregivers</p></div></div>
                <div className="about-settings-content">
                  <div><strong>CARETAI</strong><span>v1.0.0</span></div>
                  <p>Clinical Analysis for Responsive Evaluation &amp; Tracking using AI</p>
                  <p>CARETAI helps collect, organize, summarize, and track patient-reported information for clinical review.</p>
                  <button type="button" onClick={() => setInformationModal("about")}>About CARETAI <Icon name="arrow" size={13} /></button>
                </div>
              </section>
            </div>

            <div className="settings-column">
              <section className="settings-card">
                <div className="settings-card__heading"><span><Icon name="info" size={18} /></span><div><div className="section-title section-title--small">Accessibility &amp; Communication</div><p>Adjust how the interface works for you</p></div></div>
                <div className="toggle-list">
                  {[
                    { key: "largerText" as const, title: "Larger Text", description: "Make text and interface elements easier to read." },
                    { key: "voiceResponses" as const, title: "Voice Responses", description: "Allow CARETAI to read responses aloud during voice-enabled consultations." },
                    { key: "reducedMotion" as const, title: "Reduced Motion", description: "Reduce animations and visual movement throughout the interface." },
                  ].map((item) => (
                    <div className="toggle-row" key={item.key}><div><strong>{item.title}</strong><p>{item.description}</p></div><Toggle checked={accessibility[item.key]} label={item.title} onChange={() => updateSetting(() => setAccessibility({ ...accessibility, [item.key]: !accessibility[item.key] }))} /></div>
                  ))}
                </div>
              </section>

              <section className="settings-card">
                <div className="settings-card__heading"><span><Icon name="bell" size={18} /></span><div><div className="section-title section-title--small">Notifications</div><p>Choose which updates you receive</p></div></div>
                <div className="toggle-list">
                  {[
                    { key: "visitUpdates" as const, title: "Visit Updates", description: "Get notified when your visit status changes." },
                    { key: "carePlanUpdates" as const, title: "Care Plan Updates", description: "Get notified when your doctor updates your care plan." },
                    { key: "followupReminders" as const, title: "Follow-up Reminders", description: "Receive reminders about recommended follow-ups." },
                    { key: "systemNotifications" as const, title: "System Notifications", description: "Receive important system and account updates." },
                  ].map((item) => (
                    <div className="toggle-row" key={item.key}><div><strong>{item.title}</strong><p>{item.description}</p></div><Toggle checked={notificationPreferences[item.key]} label={item.title} onChange={() => updateSetting(() => setNotificationPreferences({ ...notificationPreferences, [item.key]: !notificationPreferences[item.key] }))} /></div>
                  ))}
                </div>
              </section>

              <section className="settings-card privacy-settings-card">
                <div className="settings-card__heading"><span><Icon name="shield" size={18} /></span><div><div className="section-title section-title--small">Privacy &amp; Data</div><p>Understand and manage your information</p></div></div>
                <div className="privacy-settings-list">
                  <div><span><strong>How CARETAI Uses Your Information</strong><p>Learn how consultation information is collected and presented to doctors.</p></span><button type="button" onClick={() => setInformationModal("privacy")}>View Privacy Information <Icon name="arrow" size={12} /></button></div>
                  <div><span><strong>Download My Data</strong><p>Download a copy of your available CARETAI information.</p></span><button type="button" onClick={downloadPatientData}>Download Data</button></div>
                  <div className="privacy-settings-row--danger"><span><strong>Delete Account</strong><p>Permanently remove your account and associated information.</p></span><button type="button" onClick={() => setDeleteModalOpen(true)}>Delete Account</button></div>
                </div>
              </section>
            </div>
          </div>

          <footer className="settings-footer"><Icon name="shield" size={13} /> This tool collects information for a doctor; it does not provide a diagnosis.</footer>

          <div className="settings-save-bar" aria-live="polite">
            <div>{settingsSaved ? <span className="settings-saved"><Icon name="checkDocument" size={16} /> Settings saved successfully.</span> : <span>{settingsDirty ? "You have unsaved changes." : "Your settings are up to date."}</span>}</div>
            {!settingsSaved && <Button disabled={!settingsDirty} onClick={saveSettings}>Save Changes</Button>}
          </div>
        </main>

        {deleteModalOpen && (
          <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setDeleteModalOpen(false); }}>
            <div className="delete-modal" role="dialog" aria-modal="true" aria-labelledby="delete-account-title">
              <span className="delete-modal__icon"><Icon name="user" size={21} /></span>
              <div className="section-title" id="delete-account-title">Delete your account?</div>
              <p>This will permanently remove your account and associated CARETAI information. This action cannot be undone.</p>
              <div><Button variant="secondary" onClick={() => setDeleteModalOpen(false)}>Cancel</Button><button className="danger-button" type="button" onClick={() => navigate("/logout")}>Delete Account</button></div>
            </div>
          </div>
        )}
        {informationModal && (
          <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setInformationModal(null); }}>
            <div className="delete-modal information-modal" role="dialog" aria-modal="true" aria-labelledby="information-modal-title">
              <span className="delete-modal__icon"><Icon name={informationModal === "privacy" ? "shield" : "brand"} size={21} /></span>
              <div className="section-title" id="information-modal-title">{informationModal === "privacy" ? "How CARETAI uses your information" : "About CARETAI"}</div>
              <p>{informationModal === "privacy" ? "CARETAI collects information reported by patients and caregivers, organizes it, and presents it to doctors for clinical review. It does not provide a diagnosis or expose internal AI reasoning." : "CARETAI helps collect, organize, summarize, and track patient-reported information for clinical review. Version v1.0.0."}</p>
              <div><Button onClick={() => setInformationModal(null)}>Close</Button></div>
            </div>
          </div>
        )}
        <LogoutConfirmation open={logoutModalOpen} onCancel={() => setLogoutModalOpen(false)} onConfirm={() => navigate("/logout")} />
        {toast && <div className="toast" role="status">{toast}</div>}
      </div>
    );
  }

  if (activeNav === "Notifications") {
    return (
      <div className="app-shell notifications-shell">
        <PatientSidebar activeNav={activeNav} open={mobileNavOpen} onNavigate={navigatePatient} onLogout={() => setLogoutModalOpen(true)} onClose={() => setMobileNavOpen(false)} />

        <main className="main notifications-main">
          <PatientHeader title="Notifications" unreadCount={unreadCount} readIds={readNotificationIds} notificationsOpen={notificationsOpen} onToggleNotifications={() => setNotificationsOpen(!notificationsOpen)} onMenu={() => setMobileNavOpen(true)} onNavigate={navigatePatient} onOpenNotification={openNotification} onLogout={() => setLogoutModalOpen(true)} />

          <section className="notifications-page-header">
            <div>
              <div className="eyebrow">Updates &amp; reminders</div>
              <div className="page-title">Notifications</div>
              <p>Stay updated about your visits, care plan, and follow-up.</p>
            </div>
            <Button variant="text" disabled={unreadCount === 0} onClick={() => setReadNotificationIds(notifications.map((item) => item.id))}>
              Mark all as read
            </Button>
          </section>

          <section className="notifications-content" aria-label="Notifications">
            <div className="notification-filters" role="tablist" aria-label="Filter notifications">
              {["All", "Unread", "Visits", "Care Plan", "Follow-up"].map((filter) => {
                const category = filter === "Visits" ? "Visit" : filter;
                return (
                  <button
                    className={notificationFilter === category ? "active" : ""}
                    key={filter}
                    type="button"
                    role="tab"
                    aria-selected={notificationFilter === category}
                    onClick={() => setNotificationFilter(category)}
                  >
                    {filter}
                    {filter === "Unread" && unreadCount > 0 && <span>{unreadCount}</span>}
                  </button>
                );
              })}
            </div>

            {visibleNotifications.length > 0 ? (
              <div className="notification-list">
                {visibleNotifications.map((item) => {
                  const isUnread = !readNotificationIds.includes(item.id);
                  return (
                    <button
                      className={`notification-card ${isUnread ? "notification-card--unread" : ""}`}
                      key={item.id}
                      type="button"
                      onClick={() => openNotification(item.id, item.destination, item.category)}
                    >
                      <span className="notification-card__state" aria-hidden="true">{isUnread && <i />}</span>
                      <span className="notification-card__icon"><Icon name={item.icon} size={20} /></span>
                      <span className="notification-card__body">
                        <span className="notification-card__meta"><span>{item.category}</span><time>{item.time}</time></span>
                        <strong>{item.title}</strong>
                        <span className="notification-card__description">{item.description}</span>
                      </span>
                      <span className="notification-card__action">{item.action} <Icon name="arrow" size={14} /></span>
                    </button>
                  );
                })}
              </div>
            ) : (
              <div className="notifications-empty">
                <span><Icon name="inbox" size={25} /></span>
                <strong>{notificationFilter === "Unread" ? "No unread notifications" : "You're all caught up"}</strong>
                <p>{notificationFilter === "Unread" ? "You've read all your updates." : "You don't have any new updates right now."}</p>
              </div>
            )}
          </section>

          <footer className="notifications-footer"><Icon name="shield" size={13} /> This tool collects information for a doctor; it does not provide a diagnosis.</footer>
        </main>
        <LogoutConfirmation open={logoutModalOpen} onCancel={() => setLogoutModalOpen(false)} onConfirm={() => navigate("/logout")} />
        {toast && <div className="toast" role="status">{toast}</div>}
      </div>
    );
  }

  if (activeNav !== "Care Plan") {
    const isVisitDetail = location.pathname.startsWith("/patient/visits/");
    const selectedVisitId = detailVisitId;
    const selectedVisit = selectedVisitId
      ? detailVisit?.id === selectedVisitId
        ? detailVisit
        : null
      : null;
    const selectedVisitAnswers = selectedVisit ? getPatientReviewInformation(selectedVisit) : null;
    const selectedVisitOriginalAnswers = selectedVisit?.quotes?.length
      ? selectedVisit.quotes
      : selectedVisit?.reportedInformation ?? [];
    const confirmedSummaryAnswers = activeVisit ? getPatientReviewInformation(activeVisit) : reviewInformation;
    const isFollowup = location.pathname.startsWith("/patient/follow-up");
    const isFollowupLanding = location.pathname === "/patient/follow-up";
    const isChat = location.pathname === "/patient/visit/chat" || location.pathname === "/patient/follow-up/chat";
    const isVoice = location.pathname === "/patient/visit/voice" || location.pathname === "/patient/follow-up/voice";
    const isReview = location.pathname === "/patient/visit/review" || location.pathname === "/patient/follow-up/review";
    const isSummary = location.pathname === "/patient/visit/summary" || location.pathname === "/patient/follow-up/summary";
    const previousVisit = followupParentId ? previousFollowupVisit : null;
    const isBangla = consultationLanguage === "বাংলা";
    const pageTitle = isSummary
      ? (isBangla ? "নিশ্চিত ভিজিট সারাংশ" : "Confirmed Visit Summary")
      : isVisitDetail
        ? "Visit Summary"
        : isChat
          ? (isBangla ? "বাংলা · চ্যাট পরামর্শ" : "English · Chat Consultation")
          : isVoice
            ? (isBangla ? "বাংলা · Voice Consultation" : "English · Voice Consultation")
            : isReview
              ? (isBangla ? "আপনার ভিজিট পর্যালোচনা করুন" : "Review Your Visit")
              : isFollowup ? "Follow-up Visit" : activeNav;
    const reviewItems: { key: ReviewFieldKey; label: string; icon: IconName; hint: string }[] = [
      { key: "concern", label: "Main concern", icon: "chat", hint: "Your reason for this visit" },
      { key: "timeline", label: "Timeline and course", icon: "clock", hint: "Onset or measured details reported" },
      { key: "symptoms", label: "Reported symptoms", icon: "visits", hint: "Symptoms identified in your answers" },
      { key: "denied", label: "Denied symptoms", icon: "shield", hint: "Only symptoms you explicitly denied" },
      { key: "additional", label: "Additional information", icon: "info", hint: "Other concise facts you shared" },
      { key: "healthHistory", label: "Relevant health history", icon: "user", hint: "History reported or still unknown" },
      { key: "medications", label: "Current medicines", icon: "pill", hint: "Reported medicines; do not change them here" },
      { key: "allergies", label: "Known allergies", icon: "shield", hint: "Reported allergies or unknown status" },
      { key: "unknown", label: "Other information not yet known", icon: "info", hint: "Unknown details are not treated as negative findings" },
    ];
    const clinicalFacts = activeVisit?.clinicalFacts?.facts ?? [];
    const factsFor = (category: string) => clinicalFacts.filter((fact) => fact.category === category);
    const chiefComplaintFacts = factsFor("chief_complaint");
    const hpiFacts = factsFor("history_of_present_illness").filter((fact) => !fact.clarification_required);
    const clinicalFindingFacts = factsFor("clinical_findings");
    const clinicalAliasConcept = (text: string): string | null => {
      const normalized = text.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
      if (/\b(?:stiff neck|neck stiffness)\b/.test(normalized)) return "neck stiffness";
      if (/\b(?:fever|feverish|high temperature)\b/.test(normalized)) return "fever";
      if (/\b(?:body aches?|muscle aches?|myalgia)\b/.test(normalized)) return "body aches";
      if (/\b(?:abdominal pain|stomachache|stomach ache|stomach pain|belly pain)\b/.test(normalized)) return "abdominal pain";
      return null;
    };
    const dedupeFindings = (facts: typeof clinicalFindingFacts) => {
      const seen = new Set<string>();
      return facts.filter((fact) => {
        const concept = clinicalAliasConcept(fact.label) ?? clinicalAliasConcept(fact.value) ?? fact.label.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
        const key = `${concept}:${fact.status}`;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      });
    };
    const positiveFacts = dedupeFindings(clinicalFindingFacts.filter((fact) => fact.status === "reported" || fact.status === "corrected"));
    const deniedFacts = dedupeFindings(clinicalFindingFacts.filter((fact) => fact.status === "denied"));
    const uncertainFacts = dedupeFindings(clinicalFindingFacts.filter((fact) => fact.status === "uncertain" || fact.status === "conflicting"));
    const backgroundFacts = factsFor("medical_background").filter((fact) => !fact.clarification_required);
    const historyFacts = backgroundFacts.filter((fact) => /medical history|health history|condition/i.test(fact.label));
    const medicationFacts = backgroundFacts.filter((fact) => /medication|medicine/i.test(fact.label));
    const medicationGroups = activeVisit?.clinicalFacts?.medications ?? [];
    const allergyFacts = backgroundFacts.filter((fact) => /allerg/i.test(fact.label));
    const additionalFacts = factsFor("additional_information").filter((fact) => !fact.clarification_required && !clinicalFindingFacts.some((finding) => {
      const concept = clinicalAliasConcept(fact.value) ?? clinicalAliasConcept(fact.label);
      return concept !== null && (clinicalAliasConcept(finding.label) ?? clinicalAliasConcept(finding.value)) === concept;
    }));
    const unknownFacts = clinicalFacts.filter((fact) => fact.clarification_required || ["unknown", "not_asked", "unanswered", "declined", "uncertain"].includes(fact.status));
    const safetyConcerns = activeVisit?.clinicalFacts?.potentialSafetyConcerns ?? [];
    const savedDoctorSummary = activeVisit?.summary?.match(/Summary for Doctor Review:\s*([\s\S]*)$/)?.[1]?.trim();
    const doctorReviewSummary = savedDoctorSummary || [
      `Main concern: ${activeVisit?.clinicalFacts?.chiefConcern ?? activeVisit?.mainConcern ?? "Not yet reported"}.`,
      `History of present illness: ${hpiFacts.map((fact) => `${fact.label}: ${fact.value}`).join("; ") || "not yet established"}.`,
      `Positive findings: ${positiveFacts.map((fact) => fact.label).join(", ") || "none specifically established"}.`,
      `Relevant medical history: ${historyFacts.map((fact) => `${fact.label}: ${fact.value}`).join("; ") || "not yet obtained"}.`,
      `Previous episodes: ${hpiFacts.filter((fact) => fact.domain === "previous_episodes").map((fact) => fact.value).join("; ") || "not yet established"}.`,
      `Medication use: ${medicationGroups.map((medication) => `${medication.name ?? "Name not established"}; use: ${medication.use}; amount: ${medication.amount ?? "Unknown"}; strength: ${medication.strength}; formulation: ${medication.formulation}; frequency: ${medication.frequency}; response: ${medication.response}`).join("; ") || medicationFacts.map((fact) => `${fact.label}: ${fact.value}`).join("; ") || "not yet obtained"}.`,
      `Known allergies: ${allergyFacts.map((fact) => `${fact.label}: ${fact.value}`).join("; ") || "not yet obtained"}.`,
      `Information not yet known: ${unknownFacts.map((fact) => `${fact.label}: ${fact.value}`).join("; ") || "none recorded"}.`,
      "Original answers remain available below for verification.",
    ].join(" ");
    const conversationHighlights = consultationMode === "Chat"
      ? chatMessages.filter((message) => message.author !== "CARETAI").map((message) => message.text).slice(-3)
      : voiceTranscriptHistory.slice(-3);

    const renderClinicalFact = (fact: NonNullable<ApiVisit["clinicalFacts"]>["facts"][number], details?: ReactNode) => {
      const editedValue = clinicalFactCorrections[fact.label];
      const value = editedValue ?? fact.value;
      const status = fact.status === "denied"
        ? "Denied"
        : fact.status === "uncertain" || fact.status === "conflicting"
          ? "Uncertain"
          : editedValue !== undefined || fact.status === "corrected" || fact.corrected
            ? "Corrected"
            : fact.status.charAt(0).toUpperCase() + fact.status.slice(1);
      const statusClass = status.toLowerCase().replace(/\s+/g, "-");
      const isEditing = editingClinicalFact === fact.label;
      const normalizedLabel = fact.label.toLowerCase().replace(/[^a-z0-9]/g, "");
      const normalizedValue = value.toLowerCase().replace(/[^a-z0-9]/g, "");
      const valueRepeatsLabel = normalizedLabel === normalizedValue;
      return <article className="review-dashboard-fact" key={fact.label}>
        <div className="review-dashboard-fact__heading"><span>{fact.label}</span><span className={`answer-status answer-status--${statusClass}`}>{status}</span></div>
        {isEditing ? <div className="patient-review-editor"><textarea autoFocus rows={2} aria-label={`Edit ${fact.label}`} value={clinicalFactDraftValue} onChange={(event) => setClinicalFactDraftValue(event.target.value)} /><div><button type="button" onClick={() => { const nextValue = clinicalFactDraftValue.trim() || fact.value; setClinicalFactCorrections((current) => ({ ...current, [fact.label]: nextValue })); setEditingClinicalFact(null); setClinicalFactDraftValue(""); setReviewConfirmed(false); }}><Icon name="checkDocument" size={13} /> Save correction</button><button type="button" className="patient-review-cancel" onClick={() => { setEditingClinicalFact(null); setClinicalFactDraftValue(""); }}>Cancel</button></div></div> : <div className="review-dashboard-fact__value">{!valueRepeatsLabel && <strong>{value}</strong>}<button type="button" onClick={() => { setClinicalFactDraftValue(value); setEditingClinicalFact(fact.label); }}><Icon name="edit" size={13} /> Edit</button></div>}
        {details}
      </article>;
    };

    const renderLegacyReviewField = (item: typeof reviewItems[number]) => {
      const answer = reviewInformation[item.key];
      const answerStatus = getAnswerStatus(answer);
      return <article className="review-fact patient-review-fact" key={item.key}>
        <div className="review-fact__top"><span><Icon name={item.icon} size={14} /> {item.label}</span><span className={`answer-status answer-status--${answerStatus.toLowerCase().replace(/\s+/g, "-")}`}>{answerStatus}</span></div>
        {editingReviewField === item.key ? <div className="review-inline-edit patient-review-editor"><textarea autoFocus rows={3} aria-label={`Edit ${item.label}`} value={reviewDraftValue} onChange={(event) => setReviewDraftValue(event.target.value)} /><div><button type="button" onClick={() => { setReviewInformation({ ...reviewInformation, [item.key]: reviewDraftValue.trim() || NOT_YET_ASKED }); setEditingReviewField(null); setReviewDraftValue(""); setReviewConfirmed(false); }}><Icon name="checkDocument" size={13} /> Save correction</button><button type="button" className="patient-review-cancel" onClick={() => { setEditingReviewField(null); setReviewDraftValue(""); }}>Cancel</button></div></div> : <div className="patient-review-answer"><strong>{answer}</strong><button type="button" onClick={() => { setReviewDraftValue(answer); setEditingReviewField(item.key); }}><Icon name="edit" size={13} /> Edit</button></div>}
        <p className="patient-review-hint">{item.hint}</p>
      </article>;
    };

    return (
      <div className="app-shell connected-page-shell">
        <PatientSidebar activeNav={isReview ? "" : activeNav} open={mobileNavOpen} onNavigate={navigatePatient} onLogout={() => setLogoutModalOpen(true)} onClose={() => setMobileNavOpen(false)} />
        <main className="main connected-main">
          <PatientHeader title={pageTitle} unreadCount={unreadCount} readIds={readNotificationIds} notificationsOpen={notificationsOpen} onToggleNotifications={() => setNotificationsOpen(!notificationsOpen)} onMenu={() => setMobileNavOpen(true)} onNavigate={navigatePatient} onOpenNotification={openNotification} onLogout={() => setLogoutModalOpen(true)} />

          {activeNav === "Home" && (
            <div className="connected-content">
              <section className="connected-page-heading"><div><div className="eyebrow">Patient dashboard</div><div className="page-title">Welcome back, {accountName}</div><p>Manage {patientName}'s visits, follow-up, and latest care information.</p></div><Button onClick={() => navigate("/patient/start-visit")}>Start a New Visit <Icon name="arrow" size={14} /></Button></section>
              <section className="dashboard-action-card"><span><Icon name="chat" size={23} /></span><div><div className="section-title">Report new information</div><p>Start a guided consultation to collect information for clinical review.</p></div><Button onClick={() => navigate("/patient/start-visit")}>Start a Visit</Button></section>
              <div className="connected-card-grid">
                <section className="connected-card"><div className="connected-card__heading"><div><div className="section-title section-title--small">Recent Visits</div><p>Your latest confirmed information</p></div><button type="button" onClick={() => navigate("/patient/visits")}>View all <Icon name="arrow" size={12} /></button></div>{visitApiAvailable === true ? (savedVisits.length ? savedVisits.slice(0, 1).map((visit) => <button className="compact-visit-row" type="button" key={visit.id} onClick={() => navigate(`/patient/visits/${visit.id}`)}><span><Icon name="visits" size={17} /></span><div><strong>Visit #{visit.id}</strong><p>{visit.status} · {visit.date} · {visit.mode}</p></div><Icon name="arrow" size={14} /></button>) : <p>No saved visits yet.</p>) : <p>{visitApiError || "Loading saved visits…"}</p>}</section>
                <section className="connected-card"><div className="connected-card__heading"><div><div className="section-title section-title--small">Care Plan</div><p>Updated by your doctor</p></div></div><div className="dashboard-care-summary"><span><Icon name="care" size={19} /></span><div><strong>Recommendations available</strong><p>Last updated September 28, 2026</p></div></div><Button variant="secondary" onClick={() => navigate("/patient/care-plan")}>View Care Plan <Icon name="arrow" size={13} /></Button></section>
              </div>
            </div>
          )}

          {activeNav === "My Visits" && (
            <div className={`connected-content ${isVisitDetail ? "visit-detail-page" : ""}`}>
              {isVisitDetail ? (
                selectedVisit ? (
                  <>
                    <section className="visit-detail-page-header">
                      <div>
                        <button type="button" onClick={() => navigate("/patient/visits")}><Icon name="arrow" size={13} /> Back to My Visits</button>
                        <div><div className="page-title">Visit Summary</div><span className="visit-confirmed-badge"><Icon name="checkDocument" size={12} /> {selectedVisit.status}</span></div>
                        <p>Visit #{selectedVisit.id} · {selectedVisit.date} · {selectedVisit.mode} consultation · {selectedVisit.language}</p>
                      </div>
                      <div className="download-control visit-download-control">
                        <Button variant="secondary" onClick={() => setDownloadOpen(!downloadOpen)}><Icon name="download" size={15} /> Download <Icon name="chevron" size={13} /></Button>
                        {downloadOpen && <div className="download-menu"><button type="button" onClick={printVisitSummary}><Icon name="print" size={17} /><span><strong>Download PDF</strong><small>Clean printable visit record</small></span></button><button type="button" onClick={() => downloadVisitImage(selectedVisit)}><Icon name="download" size={17} /><span><strong>Download Image</strong><small>Professional PNG document</small></span></button></div>}
                      </div>
                    </section>

                    <article className="visit-detail-document patient-summary-redesign">
                      <header className="visit-document-brand"><div><span><Icon name="brand" size={21} /></span><div><strong>CARETAI</strong><small>Patient-reported visit summary</small></div></div><span className="summary-confirmed-label"><Icon name="checkDocument" size={13} /> Confirmed</span></header>

                      <section className="patient-reported-panel">
                        <div className="patient-reported-heading"><div><span className="patient-reported-heading__icon"><Icon name="clipboard" size={19} /></span><div><h2>What you reported</h2><p>Patient-shared information, organized for your review</p></div></div><span className="patient-reported-source">From your answers</span></div>
                        <div className="patient-report-answer-grid">
                          {reviewItems.map((item) => {
                            const answer = selectedVisitAnswers?.[item.key] ?? NOT_YET_ASKED;
                            const answerStatus = getAnswerStatus(answer);
                            return <article className="patient-report-answer" key={item.key}>
                              <div className="patient-report-answer__label"><span>{item.label}</span><span className={`answer-status answer-status--${answerStatus.toLowerCase().replace(/\s+/g, "-")}`}>{answerStatus}</span></div>
                              <strong>{answer}</strong>
                            </article>;
                          })}
                        </div>
                        <details className="patient-original-answers"><summary><Icon name="chat" size={15} /> View original answers</summary><div className="patient-original-answers__content">{selectedVisitOriginalAnswers.length ? selectedVisitOriginalAnswers.map((quote, index) => <blockquote key={`${quote}-${index}`}>“{quote}”</blockquote>) : <p>Original answer text is not available for this visit.</p>}</div></details>
                      </section>

                      <section className="visit-document-two-column patient-metadata-panel">
                        <section className="visit-document-section">
                          <div className="visit-document-section__heading"><span><Icon name="user" size={16} /></span><div><strong>Patient details</strong><p>Only details stored with this visit</p></div></div>
                          <dl className="visit-document-details"><div><dt>Patient identity</dt><dd>{patientName}</dd></div>{patientAgeLabel && <div><dt>Age / demographics</dt><dd>{patientAgeLabel}</dd></div>}<div><dt>Reporter</dt><dd>{user?.role === "caregiver" ? accountName : patientName}</dd></div></dl>
                        </section>
                        <section className="visit-document-section">
                          <div className="visit-document-section__heading"><span><Icon name="visits" size={16} /></span><div><strong>Visit details</strong><p>Record and consultation context</p></div></div>
                          <dl className="visit-document-details"><div><dt>Visit number</dt><dd>#{selectedVisit.id}</dd></div><div><dt>Visit date</dt><dd>{selectedVisit.date}</dd></div><div><dt>Consultation mode</dt><dd>{selectedVisit.mode}</dd></div><div><dt>Language</dt><dd>{selectedVisit.language}</dd></div><div><dt>Visit status</dt><dd>{selectedVisit.status}</dd></div>{selectedVisit.duration && <div><dt>Duration</dt><dd>{selectedVisit.duration}</dd></div>}</dl>
                        </section>
                      </section>

                      <section className="visit-document-section clinical-review-card">
                        <div className="visit-document-section__heading"><span><Icon name="stethoscope" size={16} /></span><div><strong>Clinical Review</strong><p>Doctor review status</p></div></div>
                        <span className={`clinical-review-status ${selectedVisit.review.status === "Reviewed" ? "reviewed" : ""}`}>{selectedVisit.review.status}</span>
                        {selectedVisit.review.doctor && <strong>{selectedVisit.review.doctor}</strong>}
                        {selectedVisit.review.date && <p>Reviewed on {selectedVisit.review.date}</p>}
                      </section>

                      <section className="visit-document-section doctor-recommendations-section">
                        <div className="visit-document-section__heading"><span><Icon name="care" size={16} /></span><div><strong>Doctor Recommendations</strong><p>Recommendations added after clinical review</p></div></div>
                        {selectedVisit.recommendations ? (
                          <div className="visit-recommendations-content">
                            <div><div className="document-kicker">Medications</div><div className="visit-medication-grid">{selectedVisit.recommendations.medications.map((medication) => <article key={medication.name}><strong>{medication.name}</strong><span>{medication.schedule}</span><small>Morning · Noon · Night</small><dl><div><dt>Dose</dt><dd>{medication.dose}</dd></div><div><dt>Duration</dt><dd>{medication.duration}</dd></div><div><dt>Meal</dt><dd>{medication.meal}</dd></div></dl><p>{medication.instruction}</p></article>)}</div></div>
                            <div className="visit-recommendations-grid"><div><div className="document-kicker">Recommended Tests</div>{selectedVisit.recommendations.tests.map((test) => <article className="visit-recommendation-row" key={test.name}><div><strong>{test.name}</strong><p>{test.instruction}</p></div><span>{test.status}</span></article>)}</div><div><div className="document-kicker">Diet &amp; Food</div>{selectedVisit.recommendations.diet.map((diet) => <p className="visit-diet-item" key={diet}><Icon name="leaf" size={13} /> {diet}</p>)}</div></div>
                            <div className="visit-doctor-instruction"><strong>Doctor's Instructions</strong><p>{selectedVisit.recommendations.instructions}</p></div>
                          </div>
                        ) : <div className="no-recommendations"><Icon name="clock" size={20} /><div><strong>No doctor recommendations yet</strong><p>Your visit is currently waiting for doctor review.</p></div></div>}
                      </section>

                      {selectedVisit.followup && <section className="visit-followup-section"><div><span>Follow-up</span><strong>{selectedVisit.followup.date}</strong><p>{selectedVisit.followup.instruction}</p></div><Button onClick={() => startFollowup(selectedVisit)}>Start Follow-up Visit <Icon name="arrow" size={13} /></Button></section>}
                      <footer className="visit-document-footer"><Icon name="shield" size={13} /> This tool collects information for a doctor; it does not provide a diagnosis.</footer>
                    </article>
                  </>
                ) : <section className="notifications-empty"><span><Icon name="inbox" size={25} /></span><strong>Visit not found</strong><p>The selected visit record is not available.</p><Button variant="secondary" onClick={() => navigate("/patient/visits")}>Back to My Visits</Button></section>
              ) : (
                <>
                  <section className="connected-page-heading"><div><div className="eyebrow">{isSummary && isBangla ? "ভিজিট নিশ্চিত হয়েছে" : "Visit history"}</div><div className="page-title">{isSummary ? pageTitle : "My Visits"}</div><p>{isSummary ? (isBangla ? "এই ভিজিটের নিশ্চিত করা তথ্য পর্যালোচনা করুন।" : "Review the information confirmed for this visit.") : "Review confirmed visits and doctor follow-up activity."}</p></div>{isSummary ? <Button variant="secondary" onClick={() => navigate("/patient/visits")}>{isBangla ? "আমার ভিজিটে ফিরে যান" : "Back to My Visits"}</Button> : <Button onClick={() => navigate("/patient/start-visit")}>Start a New Visit</Button>}</section>
                  {!isSummary && <div className="visit-patient-line"><div className="avatar avatar--mini">{patientInitials}</div><span>Viewing visits for <strong>{patientName}</strong>{patientAgeLabel && <><i />{patientAgeLabel}</>}</span></div>}
                  {isSummary ? (
                    <>
                      <article className="patient-summary-document patient-summary-redesign">
                        <header className="visit-document-brand"><div><span><Icon name="brand" size={21} /></span><div><strong>CARETAI</strong><small>Confirmed patient-reported summary</small></div></div><span className="summary-confirmed-label"><Icon name="checkDocument" size={13} /> {activeVisit?.status ?? "Confirmed"}</span></header>
                        <section className="patient-reported-panel">
                          <div className="patient-reported-heading"><div><span className="patient-reported-heading__icon"><Icon name="clipboard" size={19} /></span><div><h2>What you reported</h2><p>Patient-shared information, organized for your review</p></div></div><span className="patient-reported-source">Patient reported</span></div>
                          <div className="patient-report-answer-grid">{reviewItems.map((item) => { const answer = confirmedSummaryAnswers[item.key]; const answerStatus = getAnswerStatus(answer); return <article className="patient-report-answer" key={item.key}><div className="patient-report-answer__label"><span>{item.label}</span><span className={`answer-status answer-status--${answerStatus.toLowerCase().replace(/\s+/g, "-")}`}>{answerStatus}</span></div><strong>{answer}</strong></article>; })}</div>
                          <details className="patient-original-answers"><summary><Icon name="chat" size={15} /> View original answers</summary><div className="patient-original-answers__content">{activeVisit?.quotes?.length ? activeVisit.quotes.map((quote, index) => <blockquote key={`${quote}-${index}`}>“{quote}”</blockquote>) : activeVisit?.reportedInformation?.length ? activeVisit.reportedInformation.map((answer, index) => <blockquote key={`${answer}-${index}`}>{answer}</blockquote>) : chatMessages.filter((message) => message.author !== "CARETAI").length ? chatMessages.filter((message) => message.author !== "CARETAI").map((message, index) => <blockquote key={`${message.text}-${index}`}>{message.text}</blockquote>) : voiceTranscriptHistory.length ? voiceTranscriptHistory.map((answer, index) => <blockquote key={`${answer}-${index}`}>{answer}</blockquote>) : <p>Original answer text is not available for this visit.</p>}</div></details>
                        </section>
                        <section className="patient-review-metadata patient-summary-metadata"><div className="patient-review-metadata__heading"><span><Icon name="visits" size={16} /></span><div><strong>Patient &amp; visit details</strong><p>Context for this confirmed record</p></div></div><div className="patient-review-metadata__grid"><div><span>Patient identity</span><strong>{patientName}{patientAgeLabel ? ` · ${patientAgeLabel}` : ""}</strong></div><div><span>Visit reference</span><strong>{activeVisit ? `#${activeVisit.id}` : "Local session"}</strong></div><div><span>Visit date</span><strong>{activeVisit?.date ?? "Date not available"}</strong></div><div><span>Consultation</span><strong>{activeVisit?.mode ?? consultationMode}{isFollowup ? " · Follow-up" : ""}</strong></div><div><span>Language</span><strong>{activeVisit?.language ?? (savedVisitLanguage === "bn" ? "বাংলা" : "English")}</strong></div><div><span>Doctor review</span><strong>{activeVisit?.review.status ?? "Awaiting review"}</strong></div>{isFollowup && <div><span>Visit relationship</span><strong>Follow-up of Visit #{followupRelationship?.follow_up_of ?? followupParentId ?? "previous"}</strong></div>}</div></section>
                      </article>
                      {isFollowup && followupParentId && <section className="followup-summary-relationship"><div><span>Previous Visit</span><strong>Visit #{followupParentId}</strong><p>Historical context remains with the previous visit.</p></div><Icon name="arrow" size={18} /><div><span>Current Visit</span><strong>{activeVisit ? `Visit #${activeVisit.id}` : "New visit"}</strong><p>{reviewInformation.concern} · {reviewInformation.additional}</p></div><button type="button" onClick={() => viewPreviousVisit(followupParentId)}>Compare with Previous Visit <Icon name="arrow" size={12} /></button></section>}
                      {isFollowup && followupParentId && <section className="patient-timeline-card"><div className="section-title section-title--small">Patient Timeline</div><div>{savedVisits.map((visit) => <span className={visit.id === String(followupParentId) ? "current" : ""} key={visit.id}>{visit.date}</span>)}</div></section>}
                    </>
                  ) : (
                    <section className="connected-card visit-history-card">
                      
                      {visitApiAvailable === true ? (savedVisits.length ? savedVisits.map((visit) => <button className="history-navigation-row" type="button" key={visit.id} onClick={() => navigate(`/patient/visits/${visit.id}`)}><span><Icon name="visits" size={18} /></span><div><strong>Visit #{visit.id}</strong><p>{visit.date} · {visit.mode} · {visit.language}</p></div><span className="badge badge--complete">{visit.status}</span><Icon name="arrow" size={14} /></button>) : <p>No visits have been saved to the local API yet.</p>) : <p>{visitApiError || "Loading saved visits…"}</p>}
                    </section>
                  )}
                </>
              )}
            </div>
          )}

          {activeNav === "Start a Visit" && (
            <div className="connected-content">
              {!isReview && <>
                <section className="connected-page-heading"><div><div className="eyebrow">{isBangla && (isChat || isVoice) ? "নির্দেশিত পরামর্শ" : isFollowup ? "Recommended follow-up" : "Guided consultation"}</div><div className="page-title">{pageTitle}</div><p>{isChat || isVoice ? (isBangla ? "ডাক্তারের পর্যালোচনার জন্য রোগীর জানানো তথ্য শেয়ার করুন।" : "Share patient-reported information for a doctor's review.") : isFollowup ? "Continue with the recommended follow-up from your recent visit." : "Choose how you would like to provide information for this visit."}</p></div></section>
                <div className="consultation-patient-context"><div className="avatar avatar--patient">{patientInitials}</div><div><span>{isBangla && (isChat || isVoice) ? "নির্বাচিত রোগী" : "Selected patient"}</span><strong>{patientName}</strong>{patientAgeLabel && <p>{patientAgeLabel}</p>}</div>{(isChat || isVoice) && <span className="consultation-status"><i /> {isBangla ? "চলমান" : "In Progress"}</span>}</div>
              </>}
              {isFollowupLanding && previousVisit && (
                <section className="followup-context-hero">
                  <div className="followup-context-hero__top"><span><Icon name="care" size={21} /></span><div><div className="eyebrow">Follow-up for {patientName}</div><div className="section-title">Let's see how things are now.</div><p>CARETAI remembers the previous visit as historical context. Please report what is happening today.</p></div></div>
                  <div className="followup-context-grid">
                    <div><span>Previous Visit</span><strong>Visit #{previousVisit.id}</strong><p>{previousVisit.date}</p></div>
                    <div><span>Previously reported</span><strong>{previousVisit.mainConcern} · {previousVisit.onset}</strong><p>{previousVisit.pattern} · {previousVisit.reportedInformation.find((item) => item.includes("sleep"))}</p></div>
                    <div><span>Previous doctor instructions</span><strong>{previousVisit.recommendations?.instructions ?? "No instructions available"}</strong></div>
                  </div>
                </section>
              )}
              {isFollowup && previousVisit && (isChat || isVoice) && <PreviousVisitContext visit={previousVisit} expanded={previousContextExpanded} onToggle={() => setPreviousContextExpanded(!previousContextExpanded)} onView={() => viewPreviousVisit(previousVisit.id)} />}
              {!isChat && !isVoice && !isReview && (
                <section className="previsit-language-card">
                  <div><strong>Consultation Language</strong><p>CARETAI will use this language during your consultation.</p></div>
                  <div className="consultation-language consultation-language--large">{(["English", "বাংলা"] as const).map((language) => <button className={consultationLanguage === language ? "active" : ""} type="button" key={language} onClick={() => changeConsultationLanguage(language)}>{language}</button>)}</div>
                </section>
              )}
              {isReview ? (
                <div className="smart-review-page">
                  <div className="review-progress" aria-label="Visit progress">
                    {[isBangla ? "১. কথা বলুন" : "1. Talk", isBangla ? "২. পর্যালোচনা" : "2. Review", isBangla ? "৩. নিশ্চিত করুন" : "3. Confirm"].map((step, index) => <div className={index <= 2 ? "active" : ""} key={step}><span>{index + 1}</span><strong>{step.split(". ")[1]}</strong></div>)}
                  </div>
                  <section className="review-introduction">
                    <div className="eyebrow">{isBangla ? "CARETAI যা বুঝেছে" : "CARETAI understood this"}</div>
                    <div className="page-title">{isFollowup ? (isBangla ? "আজকের তথ্য পর্যালোচনা করুন" : "Review Current Information") : isBangla ? "আমরা যা বুঝেছি" : "Here's what we understood"}</div>
                    <p>{isFollowup ? (isBangla ? "আগের তথ্য শুধু ঐতিহাসিক প্রসঙ্গ। আজ যা জানিয়েছেন সেটিই নতুন ভিজিটে সংরক্ষিত হবে।" : "Previous information is historical context only. Only what you reported today will be saved as the new visit.") : isBangla ? "নিচের তথ্যগুলো দেখে নিন। ভিজিট সংরক্ষণের আগে যেকোনো কিছু সংশোধন করতে পারেন।" : "Please check the information below. You can correct anything before we save your visit."}</p>
                    <div className="review-context-badges"><span><Icon name="chat" size={13} /> {activeVisit ? `Visit #${activeVisit.id} · Local record` : "New visit · Local draft"}</span><span><Icon name={consultationMode === "Chat" ? "chat" : "mic"} size={13} /> {activeVisit?.mode ?? consultationMode} · {activeVisit?.language ?? consultationLanguage}</span></div>
                  </section>

                  {conversationProgress.stopped_for_safety && (
                    <aside className="review-safety-alert" role="alert">
                      <strong>{isBangla ? "সম্ভাব্য জরুরি সতর্ক লক্ষণ শনাক্ত হয়েছে" : "A possible urgent warning sign was detected"}</strong>
                      <p>{isBangla
                        ? "CARETAI জরুরি অবস্থা মূল্যায়ন করতে পারে না। এটি এখন ঘটলে, স্থানীয় জরুরি নম্বরে কল করুন বা এখনই জরুরি বিভাগে যান; এই পর্যালোচনার জন্য অপেক্ষা করবেন না।"
                        : "CARETAI cannot assess emergencies. If this is happening now, contact your local emergency number or seek emergency care now; do not wait for this review."}</p>
                    </aside>
                  )}
                  {pendingVoiceText && (
                    <aside className="review-safety-alert" role="alert">
                      <strong>{isBangla ? "কিছু বলা কথা সংরক্ষণ নিশ্চিত নয়" : "Some spoken words are not confirmed saved"}</strong>
                      <p>{isBangla ? "আগের উত্তর দেখে নিন; প্রয়োজন হলে নিচের তথ্য সংশোধনে এই কথাগুলো যোগ করুন। এই কথাগুলো নিরাপত্তার জন্য যাচাই হয়েছে কি না নিশ্চিত নয়। জরুরি লক্ষণ থাকলে অপেক্ষা না করে এখনই জরুরি সহায়তা নিন।" : "Check the original answers first; if needed, add these details to the review fields below. These words may not have been screened for safety. If symptoms are urgent, seek emergency help now; do not wait."}</p>
                      <p>{pendingVoiceText}</p>
                      <Button variant="secondary" onClick={() => updatePendingVoiceText("")}>{isBangla ? "আমি কথাগুলো পর্যালোচনা করেছি" : "I have reviewed these words"}</Button>
                    </aside>
                  )}
                  {isFollowup && previousVisit && (
                    <details className="patient-history-context">
                      <summary>Previous visit context · Visit #{previousVisit.id}</summary>
                      <PreviousVisitContext visit={previousVisit} expanded={previousContextExpanded} onToggle={() => setPreviousContextExpanded(!previousContextExpanded)} onView={() => viewPreviousVisit(previousVisit.id)} />
                    </details>
                  )}

                  <section className="review-dashboard patient-review-answers" aria-labelledby="clinical-dashboard-title">
                    <div className="patient-reported-heading"><div><span className="patient-reported-heading__icon"><Icon name="clipboard" size={19} /></span><div><h2 id="clinical-dashboard-title">Clinical summary</h2><p>Check each extracted fact and correct anything that is not right.</p></div></div><span className="patient-reported-source">Patient reported</span></div>
                    {clinicalFacts.length ? <>
                      <section className="review-dashboard__chief" aria-label="Main concern">
                        <div><span>Main Concern</span><p>The main concern you shared</p></div>
                        {chiefComplaintFacts.map((fact) => renderClinicalFact(fact))}
                      </section>
                      <section className="review-dashboard__section" aria-labelledby="hpi-title">
                        <div className="review-dashboard__section-heading"><div><span className="review-dashboard__kicker">History of present illness</span><h3 id="hpi-title">What happened and when</h3></div></div>
                        {hpiFacts.length ? <div className="review-dashboard__grid">{hpiFacts.map((fact) => renderClinicalFact(fact))}</div> : <p className="review-dashboard__empty">No related details have been established yet.</p>}
                      </section>
                      <section className="review-dashboard__section" aria-labelledby="findings-title">
                        <div className="review-dashboard__section-heading"><div><span className="review-dashboard__kicker">Clinical findings</span><h3 id="findings-title">Symptoms you mentioned</h3></div></div>
                        <div className="review-dashboard__finding-grid">
                          <div className="review-dashboard__finding-group"><strong>Positive Findings</strong><div className="review-dashboard__chips">{positiveFacts.length ? positiveFacts.map((fact) => renderClinicalFact(fact)) : <span className="review-dashboard__empty-chip">No positive symptoms extracted</span>}</div></div>
                          <div className="review-dashboard__finding-group"><strong>Relevant Negative Findings</strong><div className="review-dashboard__chips">{deniedFacts.length ? deniedFacts.map((fact) => renderClinicalFact(fact)) : <span className="review-dashboard__empty-chip">No explicit denials recorded</span>}</div></div>
                          <div className="review-dashboard__finding-group"><strong>Uncertain findings</strong><div className="review-dashboard__chips">{uncertainFacts.length ? uncertainFacts.map((fact) => renderClinicalFact(fact)) : <span className="review-dashboard__empty-chip">No uncertain findings recorded</span>}</div></div>
                        </div>
                      </section>
                      <section className="review-dashboard__section" aria-labelledby="medical-history-title">
                        <div className="review-dashboard__section-heading"><div><span className="review-dashboard__kicker">Relevant Medical History</span><h3 id="medical-history-title">Health history</h3></div></div>
                        {historyFacts.length ? <div className="review-dashboard__grid">{historyFacts.map((fact) => renderClinicalFact(fact))}</div> : <p className="review-dashboard__empty">Not yet obtained.</p>}
                      </section>
                      <section className="review-dashboard__section" aria-labelledby="medications-title">
                        <div className="review-dashboard__section-heading"><div><span className="review-dashboard__kicker">Current Medications</span><h3 id="medications-title">Regular and recent medication use</h3></div></div>
                        {medicationGroups.length ? <div className="review-dashboard__grid">{medicationGroups.map((medication, index) => {
                          const nameLabel = index === 0 ? "Medication name" : `Medication ${index + 1} name`;
                          const nameFact = { label: nameLabel, value: medication.name ?? "Name not established", status: medication.corrected ? "corrected" : medication.status, category: "medical_background", domain: "medication_name", source_message_ids: medication.source_message_ids, corrected: medication.corrected } as NonNullable<ApiVisit["clinicalFacts"]>["facts"][number];
                          return renderClinicalFact(nameFact, <dl className="visit-document-details"><div><dt>Use</dt><dd>{medication.use || "Unknown"}</dd></div><div><dt>Amount</dt><dd>{medication.amount ?? "Unknown"}</dd></div><div><dt>Strength</dt><dd>{medication.strength || "Unknown"}</dd></div><div><dt>Formulation</dt><dd>{medication.formulation || "Unknown"}</dd></div><div><dt>Frequency</dt><dd>{medication.frequency || "Unknown"}</dd></div><div><dt>Response</dt><dd>{medication.response || "Unknown"}</dd></div></dl>);
                        })}</div> : medicationFacts.length ? <div className="review-dashboard__grid">{medicationFacts.map((fact) => renderClinicalFact(fact))}</div> : <p className="review-dashboard__empty">Not yet obtained.</p>}
                      </section>
                      <section className="review-dashboard__section" aria-labelledby="allergies-title">
                        <div className="review-dashboard__section-heading"><div><span className="review-dashboard__kicker">Known Allergies</span><h3 id="allergies-title">Allergies and sensitivities</h3></div></div>
                        {allergyFacts.length ? <div className="review-dashboard__grid">{allergyFacts.map((fact) => renderClinicalFact(fact))}</div> : <p className="review-dashboard__empty">Not yet obtained.</p>}
                      </section>
                      <section className="review-dashboard__section" aria-labelledby="additional-title">
                        <div className="review-dashboard__section-heading"><div><span className="review-dashboard__kicker">Additional information</span><h3 id="additional-title">Other details</h3></div></div>
                        {additionalFacts.length ? <div className="review-dashboard__grid">{additionalFacts.map((fact) => renderClinicalFact(fact))}</div> : <p className="review-dashboard__empty">No additional facts were extracted.</p>}
                      </section>
                      <section className="review-dashboard__section review-dashboard__unknown" aria-labelledby="unknown-title">
                        <div className="review-dashboard__section-heading"><div><span className="review-dashboard__kicker">Information Not Yet Known</span><h3 id="unknown-title">Details for the doctor to clarify</h3></div><span className="answer-status answer-status--unknown">Not negative findings</span></div>
                        {unknownFacts.length ? <div className="review-dashboard__grid">{unknownFacts.map((fact) => renderClinicalFact(fact))}</div> : <p className="review-dashboard__empty">No other unassessed details are listed.</p>}
                      </section>
                      <section className="review-dashboard__section" aria-labelledby="safety-concerns-title">
                        <div className="review-dashboard__section-heading"><div><span className="review-dashboard__kicker">Potential Safety Concerns</span><h3 id="safety-concerns-title">Safety screen</h3></div></div>
                        {safetyConcerns.length ? <ul>{safetyConcerns.map((concern) => <li key={concern}>{concern}</li>)}</ul> : <p className="review-dashboard__empty">No configured emergency phrase matched. This limited screen does not rule out an emergency.</p>}
                      </section>
                      <section className="review-dashboard__section" aria-labelledby="doctor-review-summary-title">
                        <div className="review-dashboard__section-heading"><div><span className="review-dashboard__kicker">Summary for Doctor Review</span><h3 id="doctor-review-summary-title">Organized patient-reported information</h3></div></div>
                        <p className="review-dashboard__summary-text">{doctorReviewSummary}</p>
                      </section>
                    </> : <div className="review-fact-grid patient-review-facts">{reviewItems.map(renderLegacyReviewField)}</div>}
                    <details className="patient-original-answers"><summary><Icon name="chat" size={15} /> View original conversation answers</summary><div className="patient-original-answers__content">{chatMessages.some((message) => message.author !== "CARETAI") ? chatMessages.filter((message) => message.author !== "CARETAI").map((message, index) => <blockquote key={`${message.text}-${index}`}>{message.text}</blockquote>) : voiceTranscriptHistory.length ? voiceTranscriptHistory.map((answer, index) => <blockquote key={`${answer}-${index}`}>{answer}</blockquote>) : conversationHighlights.length ? conversationHighlights.map((answer, index) => <blockquote key={`${answer}-${index}`}>{answer}</blockquote>) : <p>No original response text is available yet.</p>}</div></details>
                  </section>

                  <aside className="patient-review-metadata">
                    <div className="patient-review-metadata__heading"><span><Icon name="visits" size={16} /></span><div><strong>Patient &amp; visit details</strong><p>Context for this report</p></div></div>
                    <div className="patient-review-metadata__grid"><div><span>Patient identity</span><strong>{patientName}{patientAgeLabel ? ` · ${patientAgeLabel}` : ""}</strong></div><div><span>Visit</span><strong>{activeVisit ? `#${activeVisit.id}` : isFollowup ? "Follow-up draft" : "New visit draft"}</strong></div><div><span>Consultation</span><strong>{activeVisit?.mode ?? consultationMode}</strong></div><div><span>Language</span><strong>{activeVisit?.language ?? consultationLanguage}</strong></div><div><span>Visit status</span><strong>{activeVisit?.status ?? "In review"}</strong></div></div>
                  </aside>

                  <section className="review-confirmation-card">
                    <div><span className="review-confirmation-card__icon"><Icon name="shield" size={20} /></span><div><div className="section-title">{isBangla ? "এই ভিজিট সংরক্ষণের জন্য প্রস্তুত?" : "Ready to save this visit?"}</div><p>{isFollowup ? `CARETAI will create a follow-up of Visit #${previousVisit?.id ?? followupParentId ?? "previous"}. Historical information will not be copied as current information.` : isBangla ? "CARETAI উপরের তথ্য ব্যবহার করে ডাক্তারের পর্যালোচনার জন্য নিশ্চিত ভিজিট রেকর্ড তৈরি করবে।" : "Your saved corrections and reported answers will be kept with this visit for doctor review."}</p><small className="review-save-explainer">Edits are applied to this review now; confirming saves the reviewed fields to the visit.</small></div></div>
                    <label className="review-confirm-check"><input type="checkbox" checked={reviewConfirmed} onChange={(event) => setReviewConfirmed(event.target.checked)} /><span>{isBangla ? "আমি তথ্য পর্যালোচনা করেছি এবং এটি সঠিক।" : "I have reviewed the information and it is correct."}</span></label>
                    <div className="review-confirmation-actions"><Button variant="secondary" onClick={() => { setConsultationInProgress(true); const base = isFollowup ? "/patient/follow-up" : "/patient/visit"; navigate(`${base}/${consultationMode === "Voice" ? "voice" : "chat"}`); }}>{isBangla ? "কথোপকথনে ফিরে যান" : "Back to Conversation"}</Button><Button disabled={!reviewConfirmed || confirmationSaving || Boolean(pendingVoiceText)} onClick={confirmVisit}>{confirmationSaving ? (isBangla ? "সংরক্ষণ হচ্ছে…" : "Saving…") : isBangla ? "তথ্য নিশ্চিত করুন ও সংরক্ষণ করুন" : "Confirm & Save Visit"} <Icon name="arrow" size={13} /></Button></div>
                  </section>
                </div>
              ) : isChat ? (
                <section className="consultation-workspace">
                  <div className="consultation-primary-panel">
                    <div className="consultation-toolbar"><div><strong>{isBangla ? "CARETAI চ্যাট" : "CARETAI Chat"}</strong><span>{isBangla ? "তথ্য সংগ্রহ চলছে" : "Information collection in progress"}</span></div><div className="consultation-language">{(["English", "বাংলা"] as const).map((language) => <button className={consultationLanguage === language ? "active" : ""} type="button" key={language} onClick={() => changeConsultationLanguage(language)}>{language}</button>)}</div></div>
                    <div className="consultation-conversation" aria-live="polite">{chatMessages.map((message, index) => <div className={`consultation-message ${message.author !== "CARETAI" ? "consultation-message--patient" : ""}`} key={`${message.author}-${index}`}><span>{message.author}</span><p>{message.text}</p></div>)}{assistantThinking && <div className="consultation-message" role="status"><span>CARETAI</span><p>{isBangla ? "আপনার উত্তরটি পর্যালোচনা করা হচ্ছে…" : "CARETAI is considering a relevant follow-up…"}</p></div>}</div>
                    <div className="consultation-composer"><textarea value={chatDraft} disabled={assistantThinking} aria-label="Chat response" placeholder={activeVisitId ? (isBangla ? "আপনার উত্তর লিখুন…" : "Type your response…") : (isBangla ? "আপনার প্রধান সমস্যাটি লিখুন…" : "Describe the main concern to start…")} onChange={(event) => setChatDraft(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); sendChatMessage(); } }} /><button type="button" onClick={sendChatMessage} disabled={!chatDraft.trim() || assistantThinking}><Icon name="arrow" size={17} /></button></div>
                  </div>
                  <aside className="consultation-side-panel"><div className="consultation-side-section"><span>{isFollowup ? (isBangla ? "আজ জানানো হয়েছে" : "Reported Today") : isBangla ? "বর্তমান সংগৃহীত তথ্য" : "Current reported information"}</span><strong>{activeVisit?.mainConcern || (isBangla ? "প্রথম উত্তরটি এখনো সংরক্ষিত হয়নি" : "Waiting for your first response")}</strong><p>{activeVisit?.pattern || activeVisit?.onset || (isBangla ? "আরও তথ্য কথোপকথনের সঙ্গে সংরক্ষিত হবে" : "Details will appear as you respond")}</p></div><div className="consultation-progress"><span>Visit progress</span><div><i style={{ width: `${conversationProgress.workflow_percent}%` }} /></div><strong>{conversationProgress.status === "completed" ? "Ready for your review" : conversationProgress.status === "incomplete" ? "Some details remain unknown or unanswered" : "Gathering the details you share"}</strong><small>{conversationProgress.status === "escalated" ? "Stopped for safety; follow the urgent guidance shown." : conversationProgress.status === "incomplete" ? "Some answers could not be established; they are marked for review." : conversationProgress.status === "completed" ? "Your answers are ready for review." : "A few relevant questions may help prepare your draft."}</small></div>{reviewTransitioning && <p className="review-transition-status" role="status">Preparing your review…</p>}<Button disabled={reviewTransitioning} onClick={finishConsultation}>{reviewTransitioning ? "Preparing review…" : isBangla ? "ভিজিট শেষ করুন" : "End Visit"} <Icon name="arrow" size={13} /></Button></aside>
                </section>
              ) : isVoice ? (
                <section className="voice-consultation-layout">
                  <div className="connected-card voice-call-panel">
<<<<<<< Updated upstream
                    <div className="consultation-toolbar"><div><strong>{isBangla ? "বাংলা · Voice Consultation" : "English · Voice Consultation"}</strong><span>{voiceListening ? (isBangla ? "শোনা হচ্ছে" : "Listening now") : assistantThinking ? (isBangla ? "উত্তর প্রক্রিয়া হচ্ছে" : "Processing your answer") : voiceEditing ? (isBangla ? "ভয়েস সংযোগ বন্ধ হয়েছে" : "Voice interrupted") : voiceCallActive ? (isBangla ? "শোনার প্রস্তুতি চলছে" : "Preparing to listen") : voicePermission === "granted" ? (isBangla ? "কল বন্ধ" : "Call ended") : (isBangla ? "মাইক্রোফোনের অনুমতি প্রয়োজন" : "Microphone access required")}</span></div><div className="consultation-language">{(["English", "বাংলা"] as const).map((language) => <button className={consultationLanguage === language ? "active" : ""} type="button" key={language} onClick={() => changeConsultationLanguage(language)}>{language}</button>)}</div></div>
                    <div className={`voice-orb ${voiceCallActive ? "voice-orb--active" : ""}`}><Icon name="mic" size={28} /></div>
                    <strong className="voice-call-status">{voiceListening ? (isBangla ? "চলমান কথোপকথন শোনা হচ্ছে…" : `Listening to ${accountName}…`) : assistantThinking ? (isBangla ? "উত্তর প্রক্রিয়া হচ্ছে…" : "Processing your answer…") : voiceEditing ? (isBangla ? "ভয়েস সংযোগ বন্ধ হয়েছে" : "Voice interrupted") : voiceCallActive ? (isBangla ? "শোনার প্রস্তুতি চলছে…" : "Preparing to listen…") : voicePermission === "denied" ? (isBangla ? "মাইক্রোফোনের অনুমতি পাওয়া যায়নি" : "Microphone permission was not granted") : (isBangla ? "শুরু করার জন্য প্রস্তুত" : "Ready to begin")}</strong>
=======
                    <div className="consultation-toolbar"><div><strong>{isBangla ? "বাংলা · Voice Consultation" : "English · Voice Consultation"}</strong><span>{voiceListening ? (isBangla ? "শোনা হচ্ছে" : "Listening now") : voiceTurnEditing ? (isBangla ? "উত্তর যাচাই করুন" : "Review your answer") : assistantThinking ? (isBangla ? "উত্তর পর্যালোচনা করা হচ্ছে" : "Considering your reply") : voiceCallActive ? (isBangla ? "শোনার প্রস্তুতি চলছে" : "Preparing to listen") : (isBangla ? "মাইক্রোফোনের অনুমতি প্রয়োজন" : "Microphone access required")}</span></div><div className="consultation-language">{(["English", "বাংলা"] as const).map((language) => <button className={consultationLanguage === language ? "active" : ""} type="button" key={language} onClick={() => changeConsultationLanguage(language)}>{language}</button>)}</div></div>
                    <div className={`voice-orb ${voiceCallActive ? "voice-orb--active" : ""}`}><Icon name="mic" size={28} /></div>
                    <strong className="voice-call-status">{voiceListening ? (isBangla ? "চলমান কথোপকথন শোনা হচ্ছে…" : `Listening to ${accountName}…`) : voiceTurnEditing ? (isBangla ? "আপনার উত্তর যাচাই করুন" : "Review your answer") : assistantThinking ? (isBangla ? "উত্তর পর্যালোচনা করা হচ্ছে…" : "Considering your reply…") : voiceCallActive ? (isBangla ? "শোনার প্রস্তুতি চলছে…" : "Preparing to listen…") : voicePermission === "denied" ? (isBangla ? "মাইক্রোফোনের অনুমতি পাওয়া যায়নি" : "Microphone permission was not granted") : (isBangla ? "শুরু করার জন্য প্রস্তুত" : "Ready to begin")}</strong>
>>>>>>> Stashed changes
                    <p className="voice-current-question">“{voiceResponse}”</p>
                    <div className="voice-preferences">
                      <label htmlFor="voice-choice">{isBangla ? "কণ্ঠ" : "Voice"}</label>
                      <select id="voice-choice" value={speechVoices.some((voice) => voice.voiceURI === voiceChoice && voice.lang.toLowerCase().split("-")[0] === (isBangla ? "bn" : "en")) ? voiceChoice : ""} onChange={(event) => setVoiceChoice(event.target.value)}>
                        <option value="">{isBangla ? "স্বয়ংক্রিয় নির্বাচন" : "Automatic selection"}</option>
                        {speechVoices.filter((voice) => voice.lang.toLowerCase().split("-")[0] === (isBangla ? "bn" : "en")).map((voice) => <option key={voice.voiceURI} value={voice.voiceURI}>{voice.name} ({voice.lang})</option>)}
                      </select>
                      <label htmlFor="voice-speed">{isBangla ? "কথার গতি" : "Speaking speed"}</label>
                      <select id="voice-speed" value={speechRate} onChange={(event) => setSpeechRate(Number(event.target.value))}>
                        <option value={0.75}>{isBangla ? "ধীর" : "Slow"}</option><option value={0.9}>{isBangla ? "মাঝারি" : "Moderate"}</option><option value={1}>{isBangla ? "স্বাভাবিক" : "Normal"}</option>
                      </select>
                      <Button variant="secondary" disabled={!voiceResponse || assistantThinking} onClick={() => speakResponse(voiceResponse)}>{isBangla ? "প্রশ্নটি আবার শুনুন" : "Replay question"}</Button>
                    </div>
                    <p>{voicePermission === "denied" ? (isBangla ? "ব্রাউজার সেটিংসে মাইক্রোফোনের অনুমতি দিন, তারপর আবার চেষ্টা করুন।" : "Allow microphone access in your browser settings, then try again.") : (isBangla ? "CARETAI আপনার জানানো তথ্য ডাক্তারের পর্যালোচনার জন্য সংগঠিত করবে।" : "CARETAI will organize the information you report for clinical review.")}</p>
                    <div className="voice-call-controls">{!voiceCallActive ? <Button onClick={requestMicrophone} disabled={voicePermission === "requesting"}><Icon name="mic" size={15} /> {voicePermission === "requesting" ? (isBangla ? "মাইক্রোফোন চাওয়া হচ্ছে…" : "Requesting Microphone…") : voicePermission === "denied" ? (isBangla ? "আবার চেষ্টা করুন" : "Try Microphone Again") : (isBangla ? "ভয়েস চ্যাট শুরু করুন" : "Start Voice Chat")}</Button> : <button className="end-call-button" type="button" onClick={() => stopVoiceCall("user-ended")}>{isBangla ? "কল শেষ করুন" : "End Call"}</button>}<Button variant="secondary" disabled={reviewTransitioning} onClick={finishConsultation}>{reviewTransitioning ? "Preparing review…" : isBangla ? "পরামর্শ শেষ করুন" : "Finish Consultation"}</Button></div>
                  </div>
                  <div className="voice-information-column">
<<<<<<< Updated upstream
                    <section className="connected-card live-transcript-card">
                      <div className="section-title section-title--small">{isBangla ? "লাইভ ট্রান্সক্রিপ্ট" : "Live Transcript"}</div>
                      <p role="note">{isBangla ? "জরুরি লক্ষণ থাকলে অপেক্ষা করবেন না; এখনই স্থানীয় জরুরি নম্বরে কল করুন বা জরুরি বিভাগে যান। কথায় ভুল থাকলে পরের উত্তরে ঠিক করে বলুন।" : "For urgent symptoms, do not wait: call your local emergency number or seek emergency care now. If the transcript is wrong, correct it in your next answer."}</p>
                      {voiceEditing ? <div className="voice-draft"><p role="alert">{voiceCallActive && !voiceSaveUncertain ? (isBangla ? "উত্তরটি যাচাই করে পাঠান।" : "Review your answer before sending.") : (isBangla ? "ভয়েস বা সংরক্ষণে সমস্যা হয়েছে। আপনার কথাগুলো নিচে রাখা আছে।" : "Voice recognition or saving was interrupted. Your words are kept below.")}</p><label htmlFor="voice-draft">{isBangla ? "আপনার উত্তর যাচাই ও সংশোধন করুন" : "Review and correct your answer"}</label><textarea id="voice-draft" rows={4} value={voiceTranscript} disabled={assistantThinking} onChange={(event) => { voiceTranscriptRef.current = event.target.value; setVoiceTranscript(event.target.value); }} /><Button disabled={assistantThinking || !voiceTranscript.trim() || voiceSaveUncertain || Boolean(followupParentId)} onClick={sendVoiceTurn}>{isBangla ? "উত্তর পাঠান" : "Send answer"}</Button>{voiceCallActive && <Button variant="secondary" disabled={assistantThinking || voiceSaveUncertain} onClick={resumeVoiceTurn}>{isBangla ? "আবার বলুন" : "Continue speaking"}</Button>}</div> : <><p><strong>{accountName}:</strong> {voiceTranscript || (isBangla ? "আপনার সময় নিন।" : "Take your time.")}</p><p>{!voiceCallActive && voiceTranscript.trim() ? (isBangla ? "কল বন্ধ। না-পাঠানো কথাগুলো রাখতে আবার ভয়েস চ্যাট শুরু করুন।" : "Call ended. Your unsent words are retained; start voice chat to continue.") : (isBangla ? "কথা শেষ হলে CARETAI স্বয়ংক্রিয়ভাবে উত্তর দেবে।" : "When you finish speaking, CARETAI will respond automatically.")}</p>{voiceCallActive && voiceTranscript.trim() && !assistantThinking && !followupParentId && <Button variant="secondary" onClick={reviewVoiceTurn}>{isBangla ? "উত্তর যাচাই ও পাঠান" : "Review and send answer"}</Button>}</>}
                      {followupParentId && <p role="alert">{isBangla ? "ফলো-আপ ভয়েস উত্তর সংরক্ষণ বর্তমানে উপলব্ধ নয়; নতুন ভিজিট শুরু করুন।" : "Follow-up voice answers cannot currently be saved; start a new visit."}</p>}
                      {voiceSaveUncertain && <div role="alert"><p>{isBangla ? "উত্তরটি সংরক্ষিত হয়েছে কি না নিশ্চিত নয়। আবার পাঠানোর আগে সংরক্ষিত কথোপকথন বা ভিজিটের তালিকা দেখুন।" : "It is unclear whether your answer was saved. Check the saved conversation or My Visits before retrying to avoid duplicates."}</p><Button variant="secondary" onClick={() => setVoiceSaveUncertain(false)}>{isBangla ? "যাচাই করেছি; আবার পাঠানোর সুযোগ দিন" : "I checked; allow retry"}</Button></div>}
                      <div className="voice-response-block"><span>{isBangla ? "CARETAI-এর উত্তর" : "CARETAI response"}</span><p>{voiceResponse}</p></div>
                    </section>
                    <section className="connected-card voice-extracted-card"><div className="section-title section-title--small">{isFollowup ? (isBangla ? "আজ জানানো হয়েছে" : "Reported Today") : isBangla ? "বর্তমান সংগৃহীত তথ্য" : "Current Reported Information"}</div><div><span>{isBangla ? "সমস্যা" : "Concern"}</span><strong>{isFollowup ? (isBangla ? "কাশি আগের চেয়ে ভালো" : "Cough improved") : activeVisit?.mainConcern || "Waiting for first response"}</strong></div><div><span>{isBangla ? "সময়কাল / ধরণ" : "Timeline / Pattern"}</span><strong>{isFollowup ? (isBangla ? "রাতে কম · ঘুম ভালো" : "Less frequent at night · Sleep improved") : [activeVisit?.onset, activeVisit?.pattern].filter(Boolean).join(" · ") || "Not reported yet"}</strong></div><div className="consultation-progress"><span>Visit progress</span><div><i style={{ width: `${conversationProgress.workflow_percent}%` }} /></div><strong>{conversationProgress.status === "completed" ? "Ready for your review" : conversationProgress.status === "incomplete" ? "Some details remain unknown or unanswered" : "Gathering the details you share"}</strong><small>{conversationProgress.status === "escalated" ? "Stopped for safety; follow the urgent guidance shown." : conversationProgress.status === "incomplete" ? "Some answers could not be established; they are marked for review." : conversationProgress.status === "completed" ? "Your answers are ready for review." : "A few relevant questions may help prepare your draft."}</small></div></section>
=======
                    <section className="connected-card live-transcript-card"><div className="section-title section-title--small">{isBangla ? "লাইভ ট্রান্সক্রিপ্ট" : "Live Transcript"}</div>{voiceSafetyAlert && <aside className="review-safety-alert" role="alert">{voiceSafetyAlert}</aside>}{voiceTurnEditing ? <><label htmlFor="voice-turn-draft">{isBangla ? "কথাগুলো যাচাই ও সংশোধন করুন" : "Review and correct your words"}</label><textarea id="voice-turn-draft" rows={4} value={voiceTranscript} onChange={(event) => updateVoiceTranscript(event.target.value)} /><Button disabled={assistantThinking || !voiceTranscript.trim()} onClick={sendVoiceTurn}>{isBangla ? "উত্তর পাঠান" : "Send answer"}</Button></> : <><p><strong>{accountName}:</strong> {voiceTranscript || (isBangla ? "আপনার সময় নিন।" : "Take your time.")}</p>{voiceCallActive && <Button variant="secondary" onClick={finishVoiceTurn}>{isBangla ? "বলা শেষ" : "Done speaking"}</Button>}</>}<div className="voice-response-block"><span>{isBangla ? "CARETAI-এর উত্তর" : "CARETAI response"}</span><p>{voiceResponse}</p></div>{pendingVoiceText && <div role="status"><strong>{isBangla ? "সংরক্ষণ নিশ্চিত নয়" : "Not confirmed saved"}</strong><p>{isBangla ? "প্রশ্নটি দেখে কথাগুলো যাচাই করে পাঠান। সংরক্ষণ ব্যর্থ হলে আবার পাঠানোর আগে কথোপকথন বা ভিজিটের তালিকা দেখুন। এই কথাগুলো নিরাপত্তার জন্য যাচাই হয়েছে কি না নিশ্চিত নয়। জরুরি লক্ষণ থাকলে অপেক্ষা না করে এখনই জরুরি সহায়তা নিন।" : "Review these words after the question, then send them. After a save error, check the saved conversation or My Visits before retrying to avoid duplicates. These words may not have been screened for safety. If symptoms are urgent, seek emergency help now; do not wait."}</p><textarea aria-label={isBangla ? "সংরক্ষিত না হওয়া উত্তর" : "Unsaved voice response"} value={pendingVoiceText} onChange={(event) => updatePendingVoiceText(event.target.value)} /><Button disabled={assistantThinking || !pendingVoiceText.trim()} onClick={sendPendingVoiceText}>{isBangla ? "উত্তর পাঠান" : "Send response"}</Button></div>}{activeVisitId && <details><summary>{isBangla ? "সংরক্ষিত কথোপকথন" : "Saved conversation"}</summary><Button variant="secondary" disabled={assistantThinking} onClick={() => void refreshVoiceConversation()}>{isBangla ? "আবার লোড করুন" : "Refresh conversation"}</Button>{chatMessages.map((message, index) => <p key={`${message.author}-${index}`}><strong>{message.author}:</strong> {message.text}</p>)}</details>}</section>
                    <section className="connected-card voice-extracted-card"><div className="section-title section-title--small">{isFollowup ? (isBangla ? "আজ জানানো হয়েছে" : "Reported Today") : isBangla ? "বর্তমান সংগৃহীত তথ্য" : "Current Reported Information"}</div><div><span>{isBangla ? "সমস্যা" : "Concern"}</span><strong>{activeVisit?.mainConcern || "Waiting for first response"}</strong></div><div><span>{isBangla ? "সময়কাল / ধরণ" : "Timeline / Pattern"}</span><strong>{[activeVisit?.onset, activeVisit?.pattern].filter(Boolean).join(" · ") || "Not reported yet"}</strong></div><div className="consultation-progress"><span>Visit progress</span><div><i style={{ width: `${conversationProgress.workflow_percent}%` }} /></div><strong>{conversationProgress.status === "completed" ? "Ready for your review" : conversationProgress.status === "incomplete" ? "Some details remain unknown or unanswered" : "Gathering the details you share"}</strong><small>{conversationProgress.status === "escalated" ? "Stopped for safety; follow the urgent guidance shown." : conversationProgress.status === "incomplete" ? "Some answers could not be established; they are marked for review." : conversationProgress.status === "completed" ? "Your answers are ready for review." : "A few relevant questions may help prepare your draft."}</small></div></section>
>>>>>>> Stashed changes
                  </div>
                </section>
              ) : (
                <div className="visit-mode-navigation-grid">
                  <section className="connected-card visit-mode-navigation-card"><span><Icon name="chat" size={23} /></span><div className="section-title">Chat</div><p>Type responses in a guided consultation.</p><Button onClick={() => startConsultation("Chat")}>Start Chat</Button></section>
                  <section className="connected-card visit-mode-navigation-card"><span><Icon name="mic" size={23} /></span><div className="section-title">Voice</div><p>Speak responses in a voice-enabled consultation.</p><Button variant="secondary" onClick={() => startConsultation("Voice")}>Start Voice Chat</Button></section>
                  <section className="connected-card visit-mode-navigation-card visit-mode-navigation-card--disabled"><span><Icon name="video" size={23} /></span><div><span className="badge badge--soon">Coming Soon</span><div className="section-title">Video</div></div><p>Video consultation will be available in a future update.</p><Button disabled>Unavailable</Button></section>
                </div>
              )}
            </div>
          )}

          {activeNav === "Patient Profile" && (
            <div className="connected-content">
              <section className="connected-page-heading"><div><div className="eyebrow">Patient information</div><div className="page-title">Patient Profile</div><p>View the information used to support {patientName}'s consultations.</p></div></section>
              <section className="connected-card profile-navigation-card"><div className="profile-navigation-identity"><div className="avatar avatar--patient">{patientInitials}</div><div><strong>{patientName}</strong>{patientAgeLabel && <p>{patientAgeLabel}</p>}</div></div><div className="profile-navigation-grid"><div><span>Date of birth</span><strong>{patientDateOfBirthLabel}</strong></div><div><span>Caregiver</span><strong>{user?.role === "caregiver" ? accountName : "Not recorded"}</strong></div><div><span>Relationship</span><strong>{user?.role === "caregiver" ? user.caregiver_relationship || "Not provided" : "Not provided"}</strong></div><div><span>Contact</span><strong>{user?.email || "Not provided"}</strong></div></div></section>
            </div>
          )}

          <footer className="connected-footer"><Icon name="shield" size={13} /> This tool collects information for a doctor; it does not provide a diagnosis.</footer>
        </main>
        {consultationBlocker.state === "blocked" && (
          <div className="modal-backdrop">
            <div className="delete-modal consultation-leave-modal" role="dialog" aria-modal="true" aria-labelledby="leave-consultation-title">
              <span className="delete-modal__icon"><Icon name="chat" size={21} /></span><div className="section-title" id="leave-consultation-title">Leave this consultation?</div><p>Your current consultation is still in progress. Leaving may discard the current conversation.</p><div><Button variant="secondary" onClick={() => consultationBlocker.reset()}>Stay in Consultation</Button><button className="danger-button" type="button" onClick={() => { stopVoiceCall("leave"); setConsultationInProgress(false); consultationBlocker.proceed(); }}>Leave Consultation</button></div>
            </div>
          </div>
        )}
        <LogoutConfirmation open={logoutModalOpen} onCancel={() => setLogoutModalOpen(false)} onConfirm={() => navigate("/logout")} />
        {toast && <div className="toast" role="status">{toast}</div>}
      </div>
    );
  }

  return (
    <div className="app-shell care-plan-shell">
      <PatientSidebar activeNav={activeNav} open={mobileNavOpen} onNavigate={navigatePatient} onLogout={() => setLogoutModalOpen(true)} onClose={() => setMobileNavOpen(false)} />

      <main className="main care-plan-main">
        <PatientHeader title="Care Plan" unreadCount={unreadCount} readIds={readNotificationIds} notificationsOpen={notificationsOpen} onToggleNotifications={() => setNotificationsOpen(!notificationsOpen)} onMenu={() => setMobileNavOpen(true)} onNavigate={navigatePatient} onOpenNotification={openNotification} onLogout={() => setLogoutModalOpen(true)} />
        <section className="care-plan-header care-plan-page-heading app-only"><div><div className="eyebrow">Doctor recommendations</div><div className="page-title">Care Plan</div><p>View your current recommendations and instructions from your doctor.</p></div></section>

        <section className="care-plan-context app-only">
          <div className="care-plan-patient"><div className="avatar avatar--patient">{patientInitials}</div><div><span>Current patient</span><strong>{patientName}</strong>{patientAgeLabel && <p>{patientAgeLabel}</p>}</div></div>
          <div className="care-plan-update"><span className="recent-badge">Updated recently</span><div><span>Last updated</span><strong>September 28, 2026</strong></div><div><span>Updated by</span><strong>Doctor</strong></div></div>
          <div className="download-control">
            <Button variant="secondary" onClick={() => setDownloadOpen(!downloadOpen)}><Icon name="download" size={15} /> Download Care Plan <Icon name="chevron" size={14} /></Button>
            {downloadOpen && (
              <div className="download-menu">
                <button type="button" onClick={printCarePlan}><Icon name="print" size={17} /><span><strong>Download as PDF</strong><small>Print-ready care plan</small></span></button>
                <button type="button" onClick={downloadCarePlanImage}><Icon name="download" size={17} /><span><strong>Download as Image</strong><small>Long-form PNG image</small></span></button>
              </div>
            )}
          </div>
        </section>

        <div className="care-plan-document" id="care-plan-document">
          <header className="care-document-header print-only-header"><div className="document-brand"><span><Icon name="brand" size={24} /></span><div><strong>CARETAI</strong><small>Patient Care Plan</small></div></div><div><strong>{patientName}</strong><small>Updated September 28, 2026</small></div></header>

          <div className="care-plan-grid">
            <section className="care-section medication-section">
              <div className="care-section__heading"><div className="care-section__icon"><Icon name="pill" size={19} /></div><div><div className="section-title section-title--small">Medications</div><p>Doctor-prescribed medications</p></div><span className="new-section-badge">New</span></div>
              <div className="medication-list">
                {medications.map((medication) => (
                  <article className="medication-card" key={medication.name}>
                    <div className="medication-card__top"><div><span>Doctor's recommendation</span><strong>{medication.name}</strong></div><Icon name="shield" size={15} /></div>
                    <Schedule values={medication.schedule} />
                    <dl><div><dt>Dose</dt><dd>{medication.dose}</dd></div><div><dt>Duration</dt><dd>{medication.duration}</dd></div><div><dt>Instruction</dt><dd>{medication.instruction}</dd></div></dl>
                  </article>
                ))}
              </div>
            </section>

            <div className="care-plan-side">
              <section className="care-section diet-section">
                <div className="care-section__heading"><div className="care-section__icon"><Icon name="leaf" size={19} /></div><div><div className="section-title section-title--small">Diet &amp; Food</div><p>Food-related instructions from your doctor.</p></div></div>
                <div className="diet-list">
                  {dietItems.map((item) => (
                    <article className="diet-card" key={item.name}><div><strong>{item.name}</strong><span>{item.instruction}</span></div><Schedule values={item.schedule} /></article>
                  ))}
                </div>
              </section>

              <section className="care-section tests-section">
                <div className="care-section__heading"><div className="care-section__icon"><Icon name="test" size={19} /></div><div><div className="section-title section-title--small">Recommended Tests</div><p>Tests requested for clinical review</p></div></div>
                <div className="test-list">
                  <article><div><strong>CBC</strong><p>Complete the test and share the report during the follow-up.</p></div><span>Recommended</span></article>
                  <article><div><strong>Blood Sugar</strong><p>Follow the test instructions provided by your doctor.</p></div><span>Recommended</span></article>
                </div>
              </section>
            </div>
          </div>

          <div className="care-plan-bottom-grid">
            <section className="doctor-instruction-card"><div className="doctor-instruction-card__icon"><Icon name="care" size={20} /></div><div><div className="document-kicker">Doctor's Instructions</div><blockquote>“Continue following the recommended routine and monitor the reported symptoms. Bring any relevant test reports to the follow-up.”</blockquote><span>Added by Doctor · September 28, 2026</span></div></section>
            <section className="followup-plan-card"><div><div className="document-kicker">Follow-up</div><span>Recommended follow-up</span><strong>October 5, 2026</strong><p>Return for follow-up or start a new visit if further information needs to be reported.</p></div><Button onClick={() => navigate("/patient/start-visit")}>Start a New Visit <Icon name="arrow" size={14} /></Button></section>
          </div>

          <footer className="care-plan-footer"><span><Icon name="shield" size={13} /> Recommendations shown here were provided by a doctor and cannot be edited by the patient.</span><span>This tool collects information for a doctor; it does not provide a diagnosis.</span></footer>
        </div>
      </main>

      <LogoutConfirmation open={logoutModalOpen} onCancel={() => setLogoutModalOpen(false)} onConfirm={() => navigate("/logout")} />
      {toast && <div className="toast app-only" role="status">{toast}</div>}
    </div>
  );
}
