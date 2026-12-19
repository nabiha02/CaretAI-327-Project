import { useEffect, useState } from "react";
import { ApiError, getVisitCare, listVisits, respondVisitRequest, uploadVisitAttachment, visitAttachmentUrl, type ApiVisitSummary, type VisitCare } from "../../app/api";
import { Icon } from "./Icon";

type VisitEntry = { visit: ApiVisitSummary; care: VisitCare };

function displayDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" });
}

export default function PatientCarePlans({ patientName, onPrint }: { patientName: string; onPrint: () => void }) {
  const [entries, setEntries] = useState<VisitEntry[] | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [files, setFiles] = useState<Record<string, File | undefined>>({});
  const [fileFeedback, setFileFeedback] = useState<Record<string, { kind: "status" | "error"; text: string } | undefined>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [loadFailed, setLoadFailed] = useState(false);
  useEffect(() => {
    let active = true;
    setError(""); setLoadFailed(false);
    listVisits().then(async (visits) => {
      const confirmed = visits.filter((visit) => (visit.status === "Confirmed" || visit.status === "Reviewed") && visit.review?.patientConfirmed === true);
      const results = await Promise.allSettled(confirmed.map(async (visit) => ({ visit, care: await getVisitCare(visit.id) })));
      if (!active) return;
      setEntries(results.flatMap((result) => result.status === "fulfilled" ? [result.value] : []));
      if (results.some((result) => result.status === "rejected")) { setLoadFailed(true); setError("Some visit care plans could not be loaded. Please try again later."); }
    }).catch(() => { if (active) { setEntries([]); setLoadFailed(true); setError("Could not load your care plans. Please try again later."); } });
    return () => { active = false; };
  }, [loadAttempt]);
  const submit = async (visitId: string, requestId: string) => {
    const response = drafts[requestId]?.trim();
    if (!response || busy) return;
    setBusy(requestId); setError(""); setNotice("");
    try {
      const care = await respondVisitRequest(visitId, requestId, response);
      setEntries((current) => current?.map((entry) => entry.visit.id === visitId ? { ...entry, care } : entry) ?? null);
      setDrafts((current) => ({ ...current, [requestId]: "" }));
      setNotice("Your response was saved for your doctor.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not save your response."); }
    finally { setBusy(null); }
  };
  const selectFile = (requestId: string, file: File | undefined) => {
    let message = "";
    if (file && (!/\.(pdf|png|jpe?g)$/i.test(file.name) || file.size > 5 * 1024 * 1024 || file.size === 0)) message = "Choose a non-empty PDF, PNG or JPEG no larger than 5 MB.";
    else if (file && (file.name.length > 128 || file.name.trim() !== file.name || /[\x00-\x1f\x7f/\\]/.test(file.name))) message = "Choose a file with a valid name of at most 128 characters.";
    setFiles((current) => ({ ...current, [requestId]: message ? undefined : file }));
    setFileFeedback((current) => ({ ...current, [requestId]: message ? { kind: "error", text: message } : undefined }));
    return !message;
  };
  const upload = async (visitId: string, requestId: string) => {
    const file = files[requestId];
    if (!file || busy) return;
    setBusy(requestId); setError(""); setNotice("");
    setFileFeedback((current) => ({ ...current, [requestId]: { kind: "status", text: `Uploading ${file.name}…` } }));
    try {
      const care = await uploadVisitAttachment(visitId, requestId, file);
      setEntries((current) => current?.map((entry) => entry.visit.id === visitId ? { ...entry, care } : entry) ?? null);
      setFiles((current) => ({ ...current, [requestId]: undefined }));
      setFileFeedback((current) => ({ ...current, [requestId]: { kind: "status", text: `${file.name} was saved and shared with your doctor.` } }));
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Could not save your attachment.";
      const retryHint = reason instanceof ApiError && reason.status < 500 ? "" : " If the upload may have completed, reload and check My records before retrying.";
      setFileFeedback((current) => ({ ...current, [requestId]: { kind: "error", text: `${message}${retryHint}` } }));
    } finally { setBusy(null); }
  };
  const visible = entries?.filter(({ care }) => care.plan || care.requests.length) ?? [];
  const latestPlan = visible.map(({ care }) => care.plan).filter((plan): plan is NonNullable<VisitCare["plan"]> => plan !== null).sort((a, b) => b.updated_at.localeCompare(a.updated_at))[0];
  const initials = patientName.split(/\s+/).filter(Boolean).slice(0, 2).map((part) => Array.from(part)[0]).join("").toUpperCase();
  return <section className="patient-visit-care" aria-label="Care plans and requests">
    <div className="care-patient-strip">
      <div className="care-patient-identity"><span className="care-patient-avatar" aria-hidden="true">{initials || "?"}</span><div><small>Current patient</small><strong>{patientName}</strong></div></div>
      <div className="care-patient-meta">{latestPlan && <><div><small>Last updated</small><strong>{displayDate(latestPlan.updated_at)}</strong></div><div><small>Updated by</small><strong>{latestPlan.updated_by}</strong></div></>}{visible.length > 0 && <button className="app-only" type="button" onClick={onPrint}><Icon name="download" size={16} /> Print or save as PDF</button>}</div>
    </div>
    {error && <p className="care-feedback care-feedback--error" role="alert">{error} {loadFailed && <button type="button" onClick={() => setLoadAttempt((attempt) => attempt + 1)}>Retry loading care plans</button>}</p>}{notice && <p className="care-feedback" role="status">{notice}</p>}
    {!entries ? <p role="status">Loading your care plans…</p> : !visible.length && !error ? <p className="care-empty">No doctor recommendations or requests have been saved for your visits yet.</p> : visible.map(({ visit, care }) => <article className="care-visit" key={visit.id}>
      <div className="care-visit-heading"><div><h2>{visit.mode} visit · {visit.date}</h2><p>{visit.mainConcern || "Concern not reported"}</p></div><span>{visit.review?.status || visit.status}</span></div>
      <div className="care-reference-grid">
        <section className="care-panel care-panel--medications"><div className="care-panel-heading"><span className="care-panel-icon"><Icon name="pill" size={20} /></span><div><h3>Medications</h3><p>Recommendations from your doctor</p></div></div>
          {care.plan?.medications.length ? <div className="care-medication-grid">{care.plan.medications.map((med, index) => {
            const hasTiming = [med.morning, med.noon, med.night].every((value) => value !== undefined && value !== "");
            return <div className="care-medication-card" key={index}><small>Doctor’s recommendation</small><h4>{med.name}</h4>
              {hasTiming ? <div className="care-dose-times" aria-label={`Morning ${med.morning}, noon ${med.noon}, night ${med.night}`}><div><strong>{med.morning}</strong><span>Morning</span></div><b aria-hidden="true">+</b><div><strong>{med.noon}</strong><span>Noon</span></div><b aria-hidden="true">+</b><div><strong>{med.night}</strong><span>Night</span></div></div> : <p className="care-unspecified">Schedule not specified.</p>}
              <dl><div><dt>Dose size</dt><dd>{med.dose_size && med.dose_unit ? `${med.dose_size} ${med.dose_unit}` : "Not specified"}</dd></div><div><dt>Instructions</dt><dd>{med.instructions || "No instructions entered."}</dd></div></dl>
            </div>;
          })}</div> : <p className="care-unspecified">No medications added.</p>}
        </section>
        <div className="care-right-column"><section className="care-panel"><div className="care-panel-heading"><span className="care-panel-icon"><Icon name="leaf" size={20} /></span><div><h3>Diet &amp; Food</h3><p>Food-related guidance from your doctor</p></div></div><p className="care-panel-copy">{care.plan?.diet || "No diet guidance added."}</p></section>
          <section className="care-panel"><div className="care-panel-heading"><span className="care-panel-icon"><Icon name="test" size={20} /></span><div><h3>Tests, reports &amp; messages</h3><p>Requests from your doctor</p></div></div>
            {care.requests.length ? care.requests.map((request) => <details className="care-request patient-care-item" key={request.id}><summary><div><strong>{request.title}</strong><p>{request.instructions}</p><small>{request.kind} · {request.doctor_name}</small></div><span className="care-request-status">{request.response !== null || request.attachments.length ? "Patient response submitted" : "Awaiting your response"}</span><span className="care-request-action">{request.kind === "comment" ? "Respond" : "Attach result or respond"} ▾</span></summary>
              <div className="care-request-body">{request.attachments.length > 0 && <div><strong>Attached files</strong><ul>{request.attachments.map((attachment) => <li key={attachment.id}><a href={visitAttachmentUrl(visit.id, request.id, attachment.id)} download>{attachment.filename}</a></li>)}</ul></div>}
                {request.kind !== "comment" && request.attachments.length < 5 && <div className="patient-attachment-form"><strong>Attach a report or test result</strong><small>PDF, PNG or JPEG, up to 5 MB each; maximum five files.</small><div className="patient-file-row"><label className="patient-file-control"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4m-4 4 4-4 4 4M5 15v4h14v-4" /></svg><span>Choose file</span><input key={request.attachments.length} aria-label="Choose file to attach" type="file" accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg" disabled={Boolean(busy)} onChange={(event) => { const selected = event.target.files?.[0]; if (!selectFile(request.id, selected)) event.target.value = ""; }} /></label><span className="patient-file-name">{files[request.id]?.name || "No file selected"}</span></div><p className="patient-file-hint">Choose a file first, then select Upload attachment.</p><button type="button" disabled={Boolean(busy) || !files[request.id]} onClick={() => void upload(visit.id, request.id)}>{busy === request.id ? "Uploading…" : "Upload attachment"}</button></div>}
                {fileFeedback[request.id] && <p className={`patient-file-feedback ${fileFeedback[request.id]?.kind === "error" ? "is-error" : ""}`} role={fileFeedback[request.id]?.kind === "error" ? "alert" : "status"}>{fileFeedback[request.id]?.text}</p>}
                {request.response !== null ? <p><strong>Your submitted response:</strong> {request.response}</p> : <><label htmlFor={`response-${request.id}`}>Your response (optional for attachments)</label><textarea id={`response-${request.id}`} maxLength={10000} value={drafts[request.id] ?? ""} onChange={(event) => setDrafts((current) => ({ ...current, [request.id]: event.target.value }))} /><button type="button" disabled={Boolean(busy) || !(drafts[request.id] ?? "").trim()} onClick={() => void submit(visit.id, request.id)}>{busy === request.id ? "Submitting…" : "Submit response"}</button></>}
              </div></details>) : <p className="care-unspecified">No requests for this visit.</p>}
          </section>
        </div>
        <section className="care-panel care-instructions"><div className="care-panel-heading"><span className="care-panel-icon"><Icon name="care" size={20} /></span><div><h3>Doctor’s instructions</h3><p>Additional guidance for this visit</p></div></div><p className="care-panel-copy">{care.plan?.instructions || "No instructions added."}</p>{care.plan && <small>Added by {care.plan.updated_by} · {displayDate(care.plan.updated_at)}</small>}</section>
        <section className="care-panel care-next-steps"><div className="care-panel-heading"><span className="care-panel-icon"><Icon name="clipboard" size={20} /></span><div><h3>Next steps</h3><p>Care plan requests</p></div></div><p className="care-panel-copy">{care.requests.some((request) => request.response === null && !request.attachments.length) ? "Open a request above to attach a result or send your response." : "No requests are awaiting your response."}</p></section>
      </div>
      <section className="care-panel care-records"><div className="care-panel-heading"><span className="care-panel-icon"><Icon name="download" size={20} /></span><div><h3>My records</h3><p>Files attached to requests for this visit</p></div></div>
        {care.requests.some((request) => request.attachments.length) ? care.requests.flatMap((request) => request.attachments.map((attachment) => <div className="care-record-row" key={attachment.id}><div><strong>{attachment.filename}</strong><small>{request.title} · {Math.ceil(attachment.size / 1024)} KB</small></div><a href={visitAttachmentUrl(visit.id, request.id, attachment.id)} download>Download</a></div>)) : <p className="care-unspecified">No files attached for this visit yet. Open a test or report request above to attach a result.</p>}
      </section>
    </article>)}
  </section>;
}
