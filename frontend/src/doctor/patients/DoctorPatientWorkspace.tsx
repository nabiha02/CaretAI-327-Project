import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import {
  completeVisitReview, createVisitRequest, getDoctorConversation, getVisitCare, saveVisitCare, visitAttachmentUrl,
  type ApiMessage, type CareMedication, type CareRequest, type DoctorPatientSummary, type VisitCare,
} from "../../app/api";
import MedicationDetails from "../../app/MedicationDetails";
import { SubmittedVisits } from "./DoctorPatientDirectory";

type Tab = "overview" | "history" | "details" | "care";
type EditableMedication = Required<CareMedication>;
type EditablePlan = { revision: number; instructions: string; diet: string; medications: EditableMedication[] };
const emptyMedication = (): EditableMedication => ({ name: "", instructions: "", dose_size: "", dose_unit: "", morning: "", noon: "", night: "" });
const decimalText = /^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$/;

function editorPlan(care: VisitCare): EditablePlan {
  return care.plan ? { revision: care.plan.revision, instructions: care.plan.instructions, diet: care.plan.diet, medications: care.plan.medications.map((item) => ({ ...emptyMedication(), ...item })) }
    : { revision: 0, instructions: "", diet: "", medications: [] };
}

function VisitCarePanel({ visitId, onDraftOpen }: { visitId: string; onDraftOpen: (open: boolean) => void }) {
  const [care, setCare] = useState<VisitCare | null>(null);
  const [draft, setDraft] = useState<EditablePlan | null>(null);
  const [editing, setEditing] = useState(false);
  const [kind, setKind] = useState<CareRequest["kind"] | null>(null);
  const [title, setTitle] = useState("");
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => { onDraftOpen(editing || kind !== null || busy); return () => onDraftOpen(false); }, [editing, kind, busy, onDraftOpen]);
  const load = () => getVisitCare(visitId).then((data) => { setCare(data); setDraft(editorPlan(data)); });
  useEffect(() => {
    let active = true;
    getVisitCare(visitId).then((data) => { if (active) { setCare(data); setDraft(editorPlan(data)); } })
      .catch(() => { if (active) setError("Could not load this visit's care plan."); });
    return () => { active = false; };
  }, [visitId]);

  const updateMedication = (index: number, update: Partial<EditableMedication>) => {
    setDraft((current) => current && { ...current, medications: current.medications.map((med, i) => i === index ? { ...med, ...update } : med) });
  };
  const save = async () => {
    if (!draft || busy) return;
    if (draft.medications.some((item) => !item.name.trim())) { setError("Enter a name for every medication recommendation."); return; }
    for (const item of draft.medications) {
      const size = item.dose_size.trim(), unit = item.dose_unit.trim();
      const times = [item.morning.trim(), item.noon.trim(), item.night.trim()];
      if (Boolean(size) !== Boolean(unit) || (size && (!decimalText.test(size) || Number(size) <= 0))) { setError("Enter a positive dose size and its unit together, or leave both blank."); return; }
      if ((times.some(Boolean) && !times.every(Boolean)) || times.some((value) => value && !decimalText.test(value))) { setError("Enter a non-negative quantity for each time, using 0 for none, or leave all three blank."); return; }
    }
    setBusy(true); setError(""); setNotice("");
    try { const data = await saveVisitCare(visitId, draft); setCare(data); setDraft(editorPlan(data)); setEditing(false); setNotice("Care plan saved for this visit."); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Could not save the care plan."); }
    finally { setBusy(false); }
  };
  const addRequest = async () => {
    if (!kind || !title.trim() || !instructions.trim() || busy) return;
    setBusy(true); setError(""); setNotice("");
    try { const data = await createVisitRequest(visitId, { kind, title, instructions }); setCare(data); setTitle(""); setInstructions(""); setKind(null); setNotice("Request saved for the patient to see in this visit's care plan."); }
    catch (reason) { setError(`${reason instanceof Error ? reason.message : "Could not save the request."} Reload the saved plan before retrying to avoid a duplicate request.`); }
    finally { setBusy(false); }
  };
  return <div className="doctor-workspace-card">
    <div className="doctor-workspace-heading"><div><h2>Doctor-authored care plan</h2><p>Recommendations are specific to this visit.</p></div>{care && !editing && <button type="button" onClick={() => setEditing(true)}>Edit recommendations</button>}</div>
    {error && <p role="alert">{error} {care && <button type="button" onClick={() => { setError(""); void load().then(() => setEditing(false)).catch(() => setError("Could not reload this care plan.")); }}>Reload saved plan</button>}</p>}
    {notice && <p role="status">{notice}</p>}
    {!care || !draft ? !error && <p role="status">Loading care plan…</p> : editing ? <div className="doctor-care-editor">
      <label>Doctor’s instructions<textarea value={draft.instructions} maxLength={5000} onChange={(event) => setDraft({ ...draft, instructions: event.target.value })} /></label>
      <label>Diet guidance<textarea value={draft.diet} maxLength={5000} onChange={(event) => setDraft({ ...draft, diet: event.target.value })} /></label>
      <h3>Medication recommendations</h3>
      {draft.medications.map((item, index) => <fieldset key={index}>
        <legend>Medication {index + 1}</legend>
        <label>Medication name<input maxLength={200} value={item.name} onChange={(event) => updateMedication(index, { name: event.target.value })} /></label>
        <div className="doctor-medication-fields">
          <label>Dose size / strength<input inputMode="decimal" maxLength={24} value={item.dose_size} onChange={(event) => updateMedication(index, { dose_size: event.target.value })} /></label>
          <label>Dose unit<input maxLength={40} placeholder="e.g. mg, mL" value={item.dose_unit} onChange={(event) => updateMedication(index, { dose_unit: event.target.value })} /></label>
        </div>
        <div><strong>Morning / noon / night quantities</strong><p>Enter the quantity taken at each time; use 0 for none. Specify what the quantities mean (for example, tablets) in Instructions. Leave all blank if not specified.</p></div>
        <div className="doctor-medication-fields doctor-medication-fields--times">
          {(["morning", "noon", "night"] as const).map((time) => <label key={time}>{time[0].toUpperCase() + time.slice(1)}<input inputMode="decimal" maxLength={24} value={item[time]} onChange={(event) => updateMedication(index, { [time]: event.target.value })} /></label>)}
        </div>
        <button type="button" onClick={() => updateMedication(index, { morning: "1", noon: "1", night: "1" })}>Set 1 + 1 + 1</button>
        <label>Instructions<textarea maxLength={2000} value={item.instructions} onChange={(event) => updateMedication(index, { instructions: event.target.value })} /></label>
        <button type="button" onClick={() => { if (window.confirm(`Remove ${item.name || "this medication"} from the draft? Save recommendations to apply the change.`)) setDraft({ ...draft, medications: draft.medications.filter((_, i) => i !== index) }); }}>Remove from draft</button>
      </fieldset>)}
      <button type="button" disabled={draft.medications.length >= 50} onClick={() => setDraft({ ...draft, medications: [...draft.medications, emptyMedication()] })}>Add medication</button>
      <div className="doctor-workspace-actions"><button type="button" disabled={busy} onClick={() => void save()}>{busy ? "Saving…" : "Save recommendations"}</button><button type="button" disabled={busy} onClick={() => { setDraft(editorPlan(care)); setEditing(false); setError(""); }}>Cancel</button></div>
    </div> : <div className="doctor-care-content">
      {care.plan ? <><p>Updated by {care.plan.updated_by} · {care.plan.updated_at}</p><h3>Medications</h3>{care.plan.medications.length ? care.plan.medications.map((item, index) => <article key={index}><strong>{item.name}</strong><MedicationDetails medication={item} /></article>) : <p>No medication recommendations.</p>}<h3>Diet guidance</h3><p>{care.plan.diet || "No diet guidance added."}</p><h3>Doctor’s instructions</h3><p>{care.plan.instructions || "No instructions added."}</p></> : <p>No care plan has been saved for this visit.</p>}
    </div>}
    {care && <><div className="doctor-care-request-form"><h3>Add to this care plan</h3><p>Request a report or test result for the patient to attach, or add a medication recommendation.</p>
      <div className="doctor-workspace-actions"><button type="button" aria-pressed={kind === "report"} onClick={() => setKind("report")}>Add Report</button><button type="button" aria-pressed={kind === "test"} onClick={() => setKind("test")}>Add Test</button><button type="button" disabled={!draft || draft.medications.length >= 50} onClick={() => { if (draft) { setDraft({ ...draft, medications: [...draft.medications, emptyMedication()] }); setEditing(true); } }}>Add Medication</button><button type="button" aria-pressed={kind === "comment"} onClick={() => setKind("comment")}>Add Comment</button></div>
      {kind && <><h4>{kind === "test" ? "Request a test" : kind === "report" ? "Request a report" : "Ask the patient"}</h4><label>{kind === "test" ? "Test name" : kind === "report" ? "Report type" : "Subject"}<input value={title} maxLength={200} onChange={(event) => setTitle(event.target.value)} /></label>
      <label>Instructions or question<textarea value={instructions} maxLength={5000} onChange={(event) => setInstructions(event.target.value)} /></label>
      <div className="doctor-workspace-actions"><button type="button" disabled={busy || !title.trim() || !instructions.trim()} onClick={() => void addRequest()}>{kind === "test" ? "Add test request" : kind === "report" ? "Request report" : "Add patient comment"}</button><button type="button" disabled={busy} onClick={() => { setKind(null); setTitle(""); setInstructions(""); }}>Cancel request</button></div></>}
    </div><div className="doctor-care-content"><h3>Tests, reports and comments</h3>{care.requests.length ? care.requests.map((request) => <article key={request.id}><strong>{request.title}</strong><span> · {request.kind} · {request.response !== null || request.attachments.length ? "Patient submitted" : "Awaiting patient response"}</span><p>{request.instructions}</p>{request.response !== null && <p><strong>Patient response:</strong> {request.response}</p>}{request.attachments.length > 0 && <div><strong>Patient attachments</strong><ul>{request.attachments.map((attachment) => <li key={attachment.id}><a href={visitAttachmentUrl(visitId, request.id, attachment.id)} download>{attachment.filename}</a> ({Math.ceil(attachment.size / 1024)} KB)</li>)}</ul><small>Attachments are not malware-scanned. Open them with care.</small></div>}<small>By {request.doctor_name} · {request.created_at}</small></article>) : <p>No requests or comments for this visit.</p>}</div></>}
  </div>;
}

function PatientUploads({ visitId, count }: { visitId: string; count: number }) {
  const [care, setCare] = useState<VisitCare | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!count) { setCare(null); setError(""); return; }
    let active = true;
    setError("");
    getVisitCare(visitId).then((data) => { if (active) setCare(data); }).catch(() => { if (active) setError("Could not load the patient's files."); });
    return () => { active = false; };
  }, [visitId, count, attempt]);
  if (!count) return null;
  return <section className="doctor-workspace-card doctor-patient-uploads"><h2>Patient update · submitted files</h2><p>Files shared in response to this visit’s requests. Files are not malware-scanned; open with care.</p>
    {error ? <p role="alert">{error} <button type="button" onClick={() => setAttempt((value) => value + 1)}>Retry</button></p> : !care ? <p role="status">Loading patient files…</p> : care.requests.flatMap((request) => request.attachments.map((file) => <article key={file.id}><strong>{request.title}</strong><p>{file.filename} · {Math.ceil(file.size / 1024)} KB</p><div><a href={visitAttachmentUrl(visitId, request.id, file.id, true)} target="_blank" rel="noopener noreferrer">Open report</a><a href={visitAttachmentUrl(visitId, request.id, file.id)} download>Download</a><small>Submitted {file.created_at}</small></div></article>))}
  </section>;
}

function Conversation({ visitId }: { visitId: string }) {
  const [messages, setMessages] = useState<ApiMessage[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    getDoctorConversation(visitId).then((data) => { if (active) setMessages(data.messages); }).catch(() => { if (active) setError("Could not load this visit's conversation."); });
    return () => { active = false; };
  }, [visitId]);
  return <details className="doctor-workspace-card"><summary>View full conversation</summary>{error ? <p role="alert">{error}</p> : !messages ? <p role="status">Loading conversation…</p> : messages.length ? messages.map((message) => <article className="doctor-conversation-message" key={message.id}><strong>{message.author}</strong><small> · {message.created_at}</small><p>{message.text}</p></article>) : <p>No conversation was saved for this visit.</p>}</details>;
}

export default function DoctorPatientWorkspace({ patient, visitId, tab, onReviewed }: { patient: DoctorPatientSummary; visitId?: string; tab: Tab; onReviewed: (visitId: string) => void }) {
  const navigate = useNavigate();
  const [careDraftOpen, setCareDraftOpen] = useState(false);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewError, setReviewError] = useState("");
  const markReviewed = async () => {
    if (!visitId || reviewBusy || careDraftOpen) return;
    setReviewBusy(true); setReviewError("");
    try { await completeVisitReview(visitId); onReviewed(visitId); }
    catch (reason) { setReviewError(reason instanceof Error ? reason.message : "Could not mark this visit reviewed."); }
    finally { setReviewBusy(false); }
  };
  const base = `/doctor/patients/${encodeURIComponent(patient.id)}`;
  const visit = patient.visits.find((item) => item.id === visitId);
  const detailPath = visit ? `${base}/visits/${encodeURIComponent(visit.id)}` : "";
  const nav: { key: Tab; label: string; path: string }[] = [
    { key: "overview", label: "Overview", path: base }, { key: "history", label: "Visit History", path: `${base}/history` },
    { key: "details", label: "Visit Details", path: detailPath || `${base}/history` }, { key: "care", label: "Care Plan", path: detailPath ? `${detailPath}/care` : `${base}/care` },
  ];
  return <div className="doctor-section-page doctor-patient-workspace">
    <button type="button" className="doctor-workspace-back" onClick={() => navigate("/doctor/patients")}>← Patients</button>
    <h1>{patient.name || "Patient name unavailable"}</h1><p>{patient.pending_reviews} visit{patient.pending_reviews === 1 ? "" : "s"} awaiting review</p>
    <nav className="doctor-workspace-tabs" aria-label="Patient workspace">{nav.map((item) => <button type="button" key={item.key} aria-current={tab === item.key ? "page" : undefined} onClick={() => navigate(item.path)}>{item.label}{item.key === "history" ? ` (${patient.visits.length})` : ""}</button>)}</nav>
    {tab === "overview" && <section className="doctor-workspace-card"><h2>Overview</h2><dl><div><dt>Patient</dt><dd>{patient.name || "Name unavailable"}</dd></div><div><dt>Submitted visits</dt><dd>{patient.visits.length}</dd></div><div><dt>Awaiting review</dt><dd>{patient.pending_reviews}</dd></div></dl></section>}
    {(tab === "history" || (tab === "care" && !visitId)) && <section className="doctor-workspace-card"><h2>{tab === "history" ? "Visit history" : "Choose a visit for its care plan"}</h2><p>Only visits shared with your account are listed.</p>{patient.visits.length ? patient.visits.map((item) => <button className="doctor-workspace-visit" type="button" key={item.id} onClick={() => navigate(`${base}/visits/${encodeURIComponent(item.id)}${tab === "care" ? "/care" : ""}`)}><span><strong>{item.mode} · {item.date}</strong><small>{item.main_concern || "Concern not reported"} · {item.review_status}{item.patient_attachment_count > 0 ? ` · Patient update: ${item.patient_attachment_count} file${item.patient_attachment_count === 1 ? "" : "s"}` : ""}</small></span><span>Open →</span></button>) : <p>No submitted visits are available.</p>}</section>}
    {visitId && !visit && <section className="doctor-workspace-card"><h2>Visit unavailable</h2><p>This visit is not shared with your account or is unavailable.</p></section>}
    {visit && (tab === "details" || tab === "care") && <section className="doctor-workspace-card"><h2>Doctor review: {visit.review_status}</h2><p>Mark the review complete after saving recommendations. Test and report requests remain open for the patient.</p>{visit.review_status !== "Reviewed" && <button type="button" disabled={reviewBusy || careDraftOpen} onClick={() => void markReviewed()}>{reviewBusy ? "Saving…" : "Mark review done"}</button>}{careDraftOpen && <p>Save or cancel the open care-plan form before marking the review done.</p>}{reviewError && <p role="alert">{reviewError}</p>}</section>}
    {tab === "details" && visit && <><h2>Visit details · {visit.date}</h2><PatientUploads key={`${visit.id}-${visit.patient_attachment_count}`} visitId={visit.id} count={visit.patient_attachment_count} /><SubmittedVisits patients={[{ ...patient, visits: [visit] }]} openDetails /><Conversation key={visit.id} visitId={visit.id} /></>}
    {tab === "care" && visit && <><h2>Care plan · {visit.date}</h2><VisitCarePanel key={visit.id} visitId={visit.id} onDraftOpen={setCareDraftOpen} /></>}
  </div>;
}
