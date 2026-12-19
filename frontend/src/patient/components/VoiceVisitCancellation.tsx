import { useEffect, useRef, useState } from "react";
import { cancelVisit, type ApiVisitSummary } from "../../app/api";
import type { SpeechRecognitionConstructor, SpeechRecognitionInstance } from "../types";

// Positions are the visible, one-based My Visits order, never database IDs.
export function spokenVisitPosition(text: string): number | null {
  const words: Record<string, number> = { one: 1, first: 1, two: 2, second: 2, three: 3, third: 3, four: 4, fourth: 4, five: 5, fifth: 5, six: 6, sixth: 6, seven: 7, seventh: 7, eight: 8, eighth: 8, nine: 9, ninth: 9, ten: 10, tenth: 10 };
  const matches = text.toLowerCase().match(/\b(?:\d+|one|first|two|second|three|third|four|fourth|five|fifth|six|sixth|seven|seventh|eight|eighth|nine|ninth|ten|tenth)\b/g) ?? [];
  if (matches.length !== 1) return null;
  return words[matches[0]] ?? Number(matches[0]);
}

export default function VoiceVisitCancellation({ visits, onDeleted }: { visits: ApiVisitSummary[]; onDeleted: (id: string) => void }) {
  const [stage, setStage] = useState<"initial" | "choose" | "confirm">("initial");
  const [selected, setSelected] = useState<{ visit: ApiVisitSummary; position: number } | null>(null);
  const [message, setMessage] = useState("Say ‘cancel my appointment’ or ‘cancel visit one’.");
  const [listening, setListening] = useState(false);
  const [busy, setBusy] = useState(false);
  const recognitionRef = useRef<SpeechRecognitionInstance | null>(null);
  const alive = useRef(true);
  const busyRef = useRef(false);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      const recognition = recognitionRef.current;
      recognitionRef.current = null;
      if (recognition) { recognition.onresult = null; recognition.onerror = null; recognition.onend = null; recognition.stop(); }
    };
  }, []);

  const choose = (position: number) => {
    const visit = visits[position - 1];
    if (!visit) { setStage("choose"); setMessage("That position is not in the list. Choose a visit shown below."); return; }
    setSelected({ visit, position });
    setStage("confirm");
    setMessage("Check the visit details, then confirm or say ‘yes’. Say ‘no’ to keep it.");
  };

  const keep = () => { setSelected(null); setStage("initial"); setMessage("No visit was deleted."); };
  const remove = async () => {
    if (!selected || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      await cancelVisit(selected.visit.id);
      onDeleted(selected.visit.id);
      if (!alive.current) return;
      setSelected(null);
      setStage("initial");
      setMessage("The selected visit and its related records were permanently deleted.");
    } catch (error) {
      if (alive.current) setMessage(error instanceof Error ? `${error.message} The visit was not confirmed deleted; refresh My Visits before retrying.` : "Could not confirm deletion. Refresh My Visits before retrying.");
    } finally { busyRef.current = false; if (alive.current) setBusy(false); }
  };

  const handleSpeech = (text: string) => {
    const command = text.toLowerCase().trim().replace(/[.,!?]+$/g, "");
    if (stage === "confirm") {
      if (/^(yes|yes confirm|confirm|confirm cancellation|yes cancel it)$/.test(command)) void remove();
      else if (/^(no|no thanks|keep it|do not cancel|don't cancel)$/.test(command)) keep();
      else setMessage("Please say ‘yes’ to permanently delete this visit, or ‘no’ to keep it.");
      return;
    }
    if (stage === "initial" && (!/\bcancel\b/.test(command) || !/\b(appointment|visit)\b/.test(command) || /\b(not|don't|never)\b/.test(command))) {
      setMessage("Please say ‘cancel my appointment’ or ‘cancel visit one’.");
      return;
    }
    const position = spokenVisitPosition(command);
    if (position !== null) { choose(position); return; }
    // Multiple numbers or unrecognized specifics are never guessed.
    if (stage === "initial" && visits.length === 1 && /^(?:i want to |i would like to |please )?cancel (?:my |the )?(?:appointment|visit)$/.test(command)) { choose(1); return; }
    if (!visits.length) { setMessage("There are no visits to cancel."); return; }
    setStage("choose");
    setMessage("Which visit? Say its position, such as ‘visit one’, or choose it below.");
  };

  const listen = () => {
    if (busy || recognitionRef.current) return;
    const speechWindow = window as typeof window & { SpeechRecognition?: SpeechRecognitionConstructor; webkitSpeechRecognition?: SpeechRecognitionConstructor };
    const Recognition = speechWindow.SpeechRecognition || speechWindow.webkitSpeechRecognition;
    if (!Recognition) { setMessage("Voice recognition is unavailable in this browser. Choose a visit below instead."); setStage("choose"); return; }
    const recognition = new Recognition();
    recognitionRef.current = recognition;
    recognition.lang = "en-US";
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.onstart = () => { if (recognitionRef.current === recognition) setListening(true); };
    recognition.onresult = (event) => {
      if (recognitionRef.current !== recognition) return;
      const final = Array.from(event.results).filter((result) => result.isFinal).map((result) => result[0].transcript).join(" ");
      if (final) handleSpeech(final);
    };
    recognition.onerror = () => { if (recognitionRef.current === recognition) setMessage("Could not hear the command. Try again or choose a visit below."); };
    recognition.onend = () => { if (recognitionRef.current === recognition) { recognitionRef.current = null; setListening(false); } };
    try { recognition.start(); } catch { recognitionRef.current = null; setListening(false); setMessage("Microphone could not start. Check browser permission or choose a visit below."); }
  };

  return <section className="connected-card" aria-label="Cancel a visit by voice">
    <h2>Cancel a visit</h2>
    <p>Use the microphone to select a visit by its position in My Visits. Nothing is deleted until you confirm.</p>
    <p role="status" aria-live="polite">{message}</p>
    {stage === "confirm" && selected && <div role="group" aria-label="Confirm cancellation">
      <p><strong>Visit {selected.position}</strong> · {selected.visit.date} · {selected.visit.mode} · {selected.visit.status}<br />Reference: {selected.visit.id}</p>
      <p>Permanent deletion also removes this visit’s conversation, reports, doctor assignment, care plan, requests and attachments. It will disappear from the doctor’s view.</p>
      <button type="button" disabled={busy || listening} onClick={() => void remove()}>Permanently delete this visit</button>{" "}
      <button type="button" disabled={busy || listening} onClick={keep}>Keep visit</button>
    </div>}
    {stage !== "confirm" && visits.length > 0 && <div role="group" aria-label="Choose a visit to cancel">{visits.map((visit, index) => <button type="button" key={visit.id} disabled={busy || listening} onClick={() => choose(index + 1)}>Visit {index + 1} · {visit.date} · {visit.mode}</button>)}</div>}
    <button type="button" disabled={busy || listening} onClick={listen}>{listening ? "Listening…" : stage === "confirm" ? "Speak confirmation" : "Speak cancellation"}</button>
    <p><small>Voice commands are in English; microphone permission and a supported browser are required.</small></p>
  </section>;
}
