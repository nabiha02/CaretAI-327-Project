import { useEffect, useRef, useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router";
import {
  ApiError, askAssistant, cancelVisit, getAssistantHistory, getDoctorOptions, getVisitCare, listVisits, updateProfile,
  type ApiVisitSummary, type AssistantAction, type AssistantChange, type ProfileChanges,
} from "../../app/api";
import { useAuth } from "../../auth/AuthContext";
import { patientRoutes } from "../data/navigation";
import { Icon } from "./Icon";
import { canListen, listenOnce, spokenMode, speak, stopSpeaking, yesNo, type AssistantLanguage } from "./assistantSpeech";
import "../styles/chatbot.css";

// PatientApp listens for this so every screen drops the deleted visit at once.
export const VISIT_DELETED_EVENT = "caretai:visit-deleted";
// PatientApp listens for this and starts a new visit in the chosen mode.
export const START_VISIT_EVENT = "caretai:start-visit";

type Message = { from: "bot" | "you"; text: string; choices?: string[] };
type Pending =
  | { kind: "choose"; visits: ApiVisitSummary[] }
  | { kind: "confirm"; visit: ApiVisitSummary; label: string }
  | { kind: "profile"; changes: ProfileChanges }
  | { kind: "mode" }
  | null;

const NUMBERS: Record<string, number> = { one: 1, first: 1, two: 2, second: 2, three: 3, third: 3, four: 4, fourth: 4, five: 5, fifth: 5, six: 6, sixth: 6, seven: 7, seventh: 7, eight: 8, eighth: 8, nine: 9, ninth: 9, ten: 10, tenth: 10 };

const PAGES: [RegExp, string][] = [
  [/\b(home|dashboard)\b/, "Home"],
  [/\bcare ?plan\b/, "Care Plan"],
  [/\bprofile\b/, "Patient Profile"],
  [/\bsettings?\b/, "Settings"],
  [/\bnotifications?\b/, "Notifications"],
  [/\b(start|new|book)\b.*\b(visit|appointment|consultation|chat)\b/, "Start a Visit"],
  [/\b(my )?(visits|appointments)\b/, "My Visits"],
];

const HELP = "I can:\n• book an appointment (by chat or voice)\n• show my visits\n• show any visit (like show visit 1 or 2)\n• cancel any visit (like cancel visit 1 or 2)\n• change my name or date of birth\n• who is the doctor for visit\n• show my care plan\n• open home, profile, settings or notifications\n\nTap the microphone to talk to me.";
const BOOK = /\b(start|new|book|make|schedule|set up)\b.*\b(visit|appointment|consultation)\b/;
const MODE_QUESTION = "Would you like to do it by chat or by voice?";
const PROFILE_LABELS: Record<keyof ProfileChanges, string> = {
  full_name: "your name", date_of_birth: "your date of birth", patient_name: "the patient's name",
  patient_date_of_birth: "the patient's date of birth", caregiver_relationship: "your relationship to the patient",
};

/** The visit number in a command, or null when there is none or more than one. */
function position(command: string, count: number): number | null {
  const text = command.replace(/\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|latest|this|that|which) one\b/g, "$1");
  if (/\b(last|latest|newest|most recent)\b/.test(text)) return 1; // the API lists newest first
  if (/\boldest\b/.test(text)) return count;
  const found = text.match(/\b(\d+(st|nd|rd|th)?|one|first|two|second|three|third|four|fourth|five|fifth|six|sixth|seven|seventh|eight|eighth|nine|ninth|ten|tenth)\b/g) ?? [];
  if (found.length !== 1) return null;
  return NUMBERS[found[0]] ?? parseInt(found[0], 10);
}

const describe = (visit: ApiVisitSummary) => `${visit.date} · ${visit.mode} · ${visit.status} · ${visit.mainConcern || "no concern recorded"}`;
const listText = (visits: ApiVisitSummary[]) => visits.map((visit, index) => `Visit ${index + 1}: ${describe(visit)}`).join("\n");

function displayValue(key: keyof ProfileChanges, value: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!key.endsWith("date_of_birth") || !match) return value;
  return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3])).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
}
const describeChanges = (changes: ProfileChanges) => (Object.entries(changes) as [keyof ProfileChanges, string][])
  .map(([key, value]) => `${PROFILE_LABELS[key]} to ${displayValue(key, value)}`).join(" and ");

export default function PatientChatbot() {
  const { user, setUser } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<Pending>(null);
  const [language, setLanguage] = useState<AssistantLanguage>("en");
  const [speakReplies, setSpeakReplies] = useState(true);
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [notice, setNotice] = useState("");
  const [messages, setMessages] = useState<Message[]>([{ from: "bot", text: `Hi! ${HELP}` }]);
  const [showHistory, setShowHistory] = useState(false);
  const [historyItems, setHistoryItems] = useState<AssistantChange[]>([]);
  const [historyOwner, setHistoryOwner] = useState<string | null>(null);
  const [historyNext, setHistoryNext] = useState<number | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [historyVersion, setHistoryVersion] = useState(0);
  const historyUserRef = useRef(user?.id);
  historyUserRef.current = user?.id;
  const busyRef = useRef(false);
  const logRef = useRef<HTMLDivElement>(null);
  const pendingRef = useRef<Pending>(null);
  const openRef = useRef(false);
  const stopListeningRef = useRef<(() => void) | null>(null);
  const spokenRef = useRef<string[]>([]);
  const voiceTurnRef = useRef(false);
  const expectsReplyRef = useRef(false);
  const offlineNoticeRef = useRef(false);
  const sendRef = useRef<(text: string, viaVoice?: boolean) => Promise<void>>(async () => undefined);
  // The consultation page runs its own microphone; two recognizers cannot share it.
  const micBlocked = /^\/patient\/(visit|follow-up)\/voice$/.test(location.pathname);

  useEffect(() => { logRef.current?.scrollTo({ top: logRef.current.scrollHeight }); }, [messages, open]);
  useEffect(() => { openRef.current = open; }, [open]);
  useEffect(() => () => { stopListeningRef.current?.(); stopSpeaking(); }, []);
  useEffect(() => {
    setShowHistory(false);
    setHistoryItems([]);
    setHistoryOwner(null);
    setHistoryNext(null);
    setHistoryError("");
  }, [user?.id]);
  useEffect(() => {
    if (!showHistory || !user?.id) return;
    let active = true;
    const owner = user.id;
    setHistoryLoading(true);
    setHistoryError("");
    getAssistantHistory().then((page) => {
      if (!active || historyUserRef.current !== owner) return;
      setHistoryItems(page.items);
      setHistoryNext(page.next_offset);
      setHistoryOwner(owner);
    }).catch(() => { if (active) setHistoryError("Could not load change history. Please try again."); })
      .finally(() => { if (active) setHistoryLoading(false); });
    return () => { active = false; };
  }, [showHistory, user?.id, historyVersion]);

  const loadMoreHistory = async () => {
    if (historyNext === null || historyLoading || !user?.id) return;
    const owner = user.id;
    setHistoryLoading(true);
    setHistoryError("");
    try {
      const page = await getAssistantHistory(historyNext);
      if (historyUserRef.current !== owner) return;
      setHistoryItems((previous) => [...previous, ...page.items]);
      setHistoryNext(page.next_offset);
    } catch {
      if (historyUserRef.current === owner) setHistoryError("Could not load more changes. Please try again.");
    } finally {
      if (historyUserRef.current === owner) setHistoryLoading(false);
    }
  };

  const updatePending = (next: Pending) => { pendingRef.current = next; setPending(next); };
  const say = (text: string, from: Message["from"] = "bot", choices?: string[]) => {
    if (from === "bot") spokenRef.current.push(text);
    setMessages((current) => [...current, { from, text, choices }]);
  };
  const go = (page: string) => navigate(patientRoutes[page]);

  const stopVoice = () => {
    stopListeningRef.current?.();
    stopListeningRef.current = null;
    stopSpeaking();
    setListening(false);
    setSpeaking(false);
  };

  const startListening = () => {
    if (stopListeningRef.current || busyRef.current || micBlocked) return;
    stopSpeaking();
    setSpeaking(false);
    setNotice("");
    let ended = false;
    setListening(true);
    const stop = listenOnce(language, {
      onResult: (text) => void sendRef.current(text, true),
      onError: setNotice,
      onEnd: () => { ended = true; stopListeningRef.current = null; setListening(false); },
    });
    if (!ended) stopListeningRef.current = stop;
  };

  const toggleMic = () => {
    if (stopListeningRef.current) { stopVoice(); return; }
    startListening();
  };

  /** Speak what the assistant said this turn, then listen for the answer when it asked a question. */
  const finishTurn = () => {
    const text = spokenRef.current.join(" ").replace(/[•·]/g, ",").replace(/\s+/g, " ").trim().slice(0, 700);
    spokenRef.current = [];
    const wantsAnswer = pendingRef.current !== null || expectsReplyRef.current;
    expectsReplyRef.current = false;
    if (!voiceTurnRef.current || !speakReplies || !text) return;
    setSpeaking(true);
    speak(text, () => {
      setSpeaking(false);
      if (wantsAnswer && openRef.current && canListen()) startListening();
    });
  };

  const askToConfirm = (visit: ApiVisitSummary, number: number) => {
    const label = `Visit ${number}`;
    updatePending({ kind: "confirm", visit, label });
    say(`Cancel ${label}?\n${describe(visit)}\n\nThis permanently deletes it from the database, along with its conversation, reports, care plan and attachments. Reply "yes" or "no".`);
  };

  const askToConfirmProfile = (changes: ProfileChanges) => {
    updatePending({ kind: "profile", changes });
    say(`Change ${describeChanges(changes)}? Reply "yes" or "no".`);
  };

  const remove = async (visit: ApiVisitSummary, label: string) => {
    await cancelVisit(visit.id, true);
    setHistoryVersion((version) => version + 1);
    window.dispatchEvent(new CustomEvent<string>(VISIT_DELETED_EVENT, { detail: visit.id }));
    say(`${label} is cancelled and deleted from the database.`);
  };

  const saveProfile = async (changes: ProfileChanges) => {
    setUser(await updateProfile(changes, true));
    setHistoryVersion((version) => version + 1);
    go("Patient Profile");
    say(`Done. I changed ${describeChanges(changes)}.`);
  };

  const beginVisit = (mode: "Chat" | "Voice") => {
    window.dispatchEvent(new CustomEvent<"Chat" | "Voice">(START_VISIT_EVENT, { detail: mode }));
    say(mode === "Voice"
      ? "Starting a voice visit. Tap the microphone button on the page when you are ready to speak."
      : "Starting a chat visit. Type your first answer on the page.");
  };

  const askForMode = () => {
    updatePending({ kind: "mode" });
    say(MODE_QUESTION, "bot", ["Chat", "Voice"]);
  };

  const openVisit = (visit: ApiVisitSummary, number: number) => {
    navigate(`/patient/visits/${visit.id}`);
    say(`Opened visit ${number}.\n${describe(visit)}`);
  };

  const tellDoctor = async (visit: ApiVisitSummary, number: number) => {
    if (visit.status === "In Progress" || visit.review?.patientConfirmed !== true) return say(`Visit ${number} isn't confirmed yet, so it has no doctor.`);
    const { assigned } = await getDoctorOptions(visit.id);
    if (assigned) return say(`Visit ${number}: ${assigned.full_name} (${assigned.specialty}).`);
    navigate(`/patient/visits/${visit.id}`);
    say(`No doctor is chosen for visit ${number}. I opened it so you can choose one.`);
  };

  const showCarePlan = async () => {
    go("Care Plan");
    const visits = (await listVisits()).filter((visit) => visit.status !== "In Progress" && visit.review?.patientConfirmed === true);
    const plans = await Promise.all(visits.map(async (visit) => ({ visit, plan: (await getVisitCare(visit.id)).plan })));
    const lines = plans.flatMap(({ visit, plan }) => plan ? [[
      `${visit.date} (${visit.mainConcern})`,
      `Medicines: ${plan.medications.map((med) => `${med.name} ${[med.morning, med.noon, med.night].every(Boolean) ? `(${med.morning}+${med.noon}+${med.night})` : ""}`.trim()).join(", ") || "none"}`,
      `Diet: ${plan.diet || "none"}`,
      `Instructions: ${plan.instructions || "none"}`,
    ].join("\n")] : []);
    say(lines.length ? lines.join("\n\n") : "Your doctor hasn't added a care plan yet.");
  };

  /** Built-in command parser: used when the AI model is unreachable or not configured. */
  const run = async (command: string, raw: string, current: Pending) => {
    if (current?.kind === "mode") {
      const mode = spokenMode(command);
      if (mode) { updatePending(null); return beginVisit(mode); }
      if (/^(no|none|never ?mind|stop|cancel)$/.test(command)) { updatePending(null); return say("Okay, I won't start a visit."); }
      return askForMode();
    }
    const wantsCancel = /\b(cancel|delete|remove)\b/.test(command);
    if (current?.kind === "choose") {
      const { visits } = current;
      updatePending(null);
      const number = position(command, visits.length);
      if (number && visits[number - 1] && !/\b(show|open|doctor|no|not|don'?t)\b/.test(command)) return askToConfirm(visits[number - 1], number);
      if (/^(no|none|never ?mind|stop)$/.test(command)) return say("Okay, nothing was deleted.");
    } else {
      updatePending(null);
    }
    if (wantsCancel) {
      if (/\b(not|don'?t|never)\b/.test(command)) return say("Okay, I won't cancel anything.");
      if (/\baccount\b/.test(command)) return say("I can't delete accounts. I can only cancel visits.");
      if (/\b(all|every|both)\b/.test(command)) return say("For safety I cancel one visit at a time. Which visit number?");
      const visits = await listVisits();
      if (!visits.length) return say("You have no visits to cancel.");
      const number = position(command, visits.length);
      if (number !== null) return visits[number - 1] ? askToConfirm(visits[number - 1], number) : say(`There's no visit ${number}.\n\n${listText(visits)}`);
      if (visits.length === 1) return askToConfirm(visits[0], 1);
      updatePending({ kind: "choose", visits });
      return say(`Which one? Reply with the number.\n\n${listText(visits)}`);
    }
    const rename = /\b(?:change|update|set)\s+my\s+name\s+(?:to|as)\s+(.+)$/i.exec(raw.trim().replace(/[.!?]+$/, ""));
    if (rename) return askToConfirmProfile({ full_name: rename[1].trim() });
    if (/\b(change|update|edit)\b.*\b(name|birth|birthday|dob|relationship)\b/.test(command)) {
      return say("To change profile details by voice I need the AI assistant, which is offline right now. You can try again in a moment, or say \"change my name to ...\".");
    }
    if (BOOK.test(command)) {
      const mode = spokenMode(command);
      return mode ? beginVisit(mode) : askForMode();
    }
    if (/\bdoctor\b/.test(command) || /\bvisit\b.*\b(\d+|one|two|three|four|five)\b|\b(first|second|third|last|latest) (visit|appointment)\b/.test(command)) {
      const visits = await listVisits();
      if (!visits.length) return say("You have no saved visits yet.");
      const number = position(command, visits.length) ?? (visits.length === 1 ? 1 : null);
      if (number === null) return say(`Tell me the visit number.\n\n${listText(visits)}`);
      const visit = visits[number - 1];
      if (!visit) return say(`There's no visit ${number}.`);
      return /\bdoctor\b/.test(command) ? tellDoctor(visit, number) : openVisit(visit, number);
    }
    if (/\b(care ?plan|medicines?|medications?|diet)\b/.test(command)) return showCarePlan();
    if (/\b(my (profile|info|details|name|email)|who am i)\b/.test(command)) {
      go("Patient Profile");
      return say(`Name: ${user?.full_name}\nEmail: ${user?.email}\nRole: ${user?.role}`);
    }
    if (/\b(visits|appointments)\b/.test(command) && !/\b(start|new|book)\b/.test(command)) {
      go("My Visits");
      const visits = await listVisits();
      return say(visits.length ? listText(visits) : "You have no saved visits yet.");
    }
    const page = PAGES.find(([pattern]) => pattern.test(command))?.[1];
    if (page) { go(page); return say(`Opened ${page}.`); }
    say(/^(help|hi|hello)\b/.test(command) ? HELP : `Sorry, I didn't understand that.\n\n${HELP}`);
  };

  /** Carry out one action the model proposed. Anything that changes or deletes data waits for a yes. */
  const act = async (action: AssistantAction) => {
    switch (action.tool) {
      case "navigate": return go(action.page);
      case "get_care_plan": return showCarePlan();
      case "update_profile": return askToConfirmProfile(action.changes);
      case "start_visit": return beginVisit(action.mode);
      default: {
        const visits = await listVisits();
        const index = visits.findIndex((visit) => visit.id === action.visit_id);
        if (index < 0) return say("I couldn't find that visit any more. Say \"show my visits\" to see the current list.");
        if (action.tool === "open_visit") return openVisit(visits[index], index + 1);
        if (action.tool === "get_doctor") return tellDoctor(visits[index], index + 1);
        return askToConfirm(visits[index], index + 1);
      }
    }
  };

  // These actions say their own, more exact, message (or ask for confirmation), so the model's wording is skipped.
  const SELF_ANNOUNCING = ["open_visit", "get_doctor", "get_care_plan", "cancel_visit", "update_profile", "start_visit"];

  const respond = async (value: string, history: Message[]) => {
    const normalized = value.toLowerCase().replace(/’/g, "'").replace(/[.,!?#]+/g, " ").replace(/\s+/g, " ").trim();
    let current = pendingRef.current;
    // Yes/no answers to a confirmation are always read deterministically, never by the model.
    if (current?.kind === "confirm" || current?.kind === "profile") {
      const answer = yesNo(value);
      updatePending(null);
      if (answer === "yes") return current.kind === "confirm" ? remove(current.visit, current.label) : saveProfile(current.changes);
      if (answer === "no") return say(current.kind === "confirm" ? `Okay, ${current.label} is kept.` : "Okay, I didn't change your profile.");
      say("I didn't hear a clear yes, so nothing was changed.");
      current = null;
    }
    if (current?.kind === "choose" || current?.kind === "mode") return run(normalized, value, current);
    try {
      const turns = [...history, { from: "you" as const, text: value }].slice(-10)
        .map((message) => ({ role: message.from === "you" ? "user" as const : "assistant" as const, content: message.text.slice(0, 900) }));
      const result = await askAssistant(turns);
      expectsReplyRef.current = result.expects_reply;
      if (!result.action || !SELF_ANNOUNCING.includes(result.action.tool)) say(result.reply, "bot", result.choices);
      if (result.action) await act(result.action);
    } catch (error) {
      const unavailable = !(error instanceof ApiError) || error.status === 503;
      if (!unavailable) throw error;
      if (!offlineNoticeRef.current) {
        offlineNoticeRef.current = true;
        say("The AI assistant is offline right now, so I'll use simple commands.");
      }
      await run(normalized, value, current);
    }
  };

  const send = async (text: string, viaVoice = false) => {
    const value = text.trim();
    if (!value || busyRef.current) return;
    stopVoice();
    voiceTurnRef.current = viaVoice;
    busyRef.current = true;
    setBusy(true);
    setDraft("");
    setNotice("");
    const history = messages.slice(1);
    say(value, "you");
    try {
      await respond(value, history);
    } catch (error) {
      updatePending(null);
      say(error instanceof Error ? error.message : "Something went wrong. Check My Visits before trying again.");
    } finally {
      busyRef.current = false;
      setBusy(false);
      finishTurn();
    }
  };
  sendRef.current = send;

  const submit = (event: FormEvent) => { event.preventDefault(); void send(draft); };
  const close = () => { stopVoice(); setOpen(false); };
  const lastChoices = !busy && messages[messages.length - 1]?.from === "bot" ? messages[messages.length - 1].choices : undefined;
  const status = listening ? "Listening… speak now" : speaking ? "Speaking…" : busy ? "Thinking…" : notice;

  return <div className="patient-chatbot app-only">
    {open && <section className={`patient-chatbot__panel${showHistory ? " patient-chatbot__panel--history" : ""}`} role="dialog" aria-label="CARETAI assistant" onKeyDown={(event) => { if (event.key === "Escape") close(); }}>
      <header>
        <strong>CARETAI assistant</strong>
        <div className="patient-chatbot__tools">
          <select aria-label="Voice language" value={language} onChange={(event) => setLanguage(event.target.value as AssistantLanguage)}>
            <option value="en">English</option>
            <option value="bn">বাংলা</option>
          </select>
          <button type="button" aria-pressed={speakReplies} aria-label={speakReplies ? "Mute spoken replies" : "Turn on spoken replies"} title={speakReplies ? "Spoken replies on" : "Spoken replies off"} onClick={() => { if (speakReplies) stopSpeaking(); setSpeaking(false); setSpeakReplies(!speakReplies); }}>{speakReplies ? "🔊" : "🔇"}</button>
          <button type="button" aria-label="Close assistant" onClick={close}>×</button>
        </div>
      </header>
      <div className="patient-chatbot__history-toggle">
        <button type="button" aria-expanded={showHistory} onClick={() => setShowHistory((visible) => !visible)}>{showHistory ? "Back to chat" : "Change history"}</button>
      </div>
      {showHistory ? <div className="patient-chatbot__history" aria-label="Change history">
        <h2>Change history</h2>
        <p>Successful changes made through Ask CARETAI after history was enabled. Personal values and conversation text are not shown.</p>
        {historyError && <p role="alert">{historyError}</p>}
        {historyLoading && <p role="status">Loading changes…</p>}
        {historyOwner === user?.id && historyItems.length > 0 && <table>
          <thead><tr><th scope="col">When</th><th scope="col">Action</th><th scope="col">Record</th><th scope="col">Details</th></tr></thead>
          <tbody>{historyItems.map((entry) => <tr key={entry.id}>
            <td>{new Date(entry.occurred_at).toLocaleString()}</td><td>{entry.action}</td>
            <td>{entry.record_type === "profile" ? "Profile" : `Visit ${entry.record_ref}`}</td>
            <td>{entry.details.replace(/_/g, " ")}</td>
          </tr>)}</tbody>
        </table>}
        {!historyLoading && !historyError && historyOwner === user?.id && historyItems.length === 0 && <p>No changes yet.</p>}
        {historyOwner === user?.id && historyNext !== null && <button type="button" disabled={historyLoading} onClick={() => void loadMoreHistory()}>Load more</button>}
      </div> : <>
      <div className="patient-chatbot__log" ref={logRef} role="log" aria-live="polite">
        {messages.map((message, index) => <p key={index} className={`patient-chatbot__${message.from}`}>{message.text}</p>)}
      </div>
      <p className="patient-chatbot__status" role="status">{status}</p>
      {lastChoices && lastChoices.length > 0 && (!pending || pending.kind === "mode") && <div className="patient-chatbot__confirm">
        {lastChoices.map((choice) => <button type="button" key={choice} onClick={() => void send(choice)}>{choice}</button>)}
      </div>}
      {(pending?.kind === "confirm" || pending?.kind === "profile") && <div className="patient-chatbot__confirm">
        <button type="button" disabled={busy} onClick={() => void send("yes")}>{pending.kind === "confirm" ? "Yes, delete it" : "Yes, change it"}</button>
        <button type="button" disabled={busy} onClick={() => void send("no")}>{pending.kind === "confirm" ? "No, keep it" : "No, leave it"}</button>
      </div>}
      <form onSubmit={submit}>
        <button type="button" className={`patient-chatbot__mic${listening ? " patient-chatbot__mic--live" : ""}`} aria-label={listening ? "Stop listening" : "Speak to the assistant"} aria-pressed={listening} title={micBlocked ? "The assistant microphone is paused during a voice visit" : "Speak"} disabled={micBlocked || (busy && !listening)} onClick={toggleMic}><Icon name="mic" size={16} /></button>
        <input autoFocus aria-label="Message the assistant" placeholder="Type, or tap the mic and speak" value={draft} onChange={(event) => setDraft(event.target.value)} />
        <button type="submit" disabled={busy || !draft.trim()}>Send</button>
      </form>
      </>}
    </section>}
    {!open && <button type="button" className="patient-chatbot__launcher" onClick={() => setOpen(true)}>Ask CARETAI</button>}
  </div>;
}
