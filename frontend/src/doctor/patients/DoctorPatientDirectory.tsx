import { useEffect, useState } from "react";
import { getVisitCare, visitAttachmentUrl, type CareRequest, type DoctorPatientSummary, type DoctorVisit } from "../../app/api";

export function patientUpdateLabel(visit: DoctorVisit) {
  const parts = [];
  if (visit.patient_response_count) parts.push(`${visit.patient_response_count} response${visit.patient_response_count === 1 ? "" : "s"}`);
  if (visit.patient_attachment_count) parts.push(`${visit.patient_attachment_count} file${visit.patient_attachment_count === 1 ? "" : "s"}`);
  return parts.length ? `Patient update · ${parts.join(" · ")}` : "";
}

function waitingTime(submittedAt: string | null): string {
  if (!submittedAt) return "Waiting time unavailable";
  const submitted = Date.parse(submittedAt);
  const minutes = Math.floor((Date.now() - submitted) / 60000);
  if (!Number.isFinite(minutes) || minutes < 0) return "Waiting time unavailable";
  if (minutes < 1) return "Waiting less than a minute";
  if (minutes < 60) return `Waiting ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `Waiting ${hours} hr`;
  const days = Math.floor(hours / 24);
  return `Waiting ${days} day${days === 1 ? "" : "s"}`;
}

export function SubmittedVisits({ patients, openDetails = false }: { patients: DoctorPatientSummary[]; openDetails?: boolean }) {
  const visits = patients.flatMap((patient) => patient.visits.map((visit) => ({ patient, visit })))
    .sort((a, b) => {
      const pendingDifference = Number(b.visit.review_status === "Waiting for doctor review") - Number(a.visit.review_status === "Waiting for doctor review");
      if (pendingDifference) return pendingDifference;
      const aTime = a.visit.submitted_at ? Date.parse(a.visit.submitted_at) : NaN;
      const bTime = b.visit.submitted_at ? Date.parse(b.visit.submitted_at) : NaN;
      return (Number.isFinite(aTime) ? aTime : Infinity) - (Number.isFinite(bTime) ? bTime : Infinity) || b.visit.recorded_at.localeCompare(a.visit.recorded_at);
    });
  if (!visits.length) return <div className="doctor-submitted-visits__empty"><strong>No visits to review yet</strong><p>No submitted visits for these assigned patients.</p></div>;
  return <div className="doctor-submitted-visits">{visits.map(({ patient, visit }) => {
    const initials = patient.name?.trim().split(/\s+/).slice(0, 2).map((part) => Array.from(part)[0].toLocaleUpperCase()).join("") || "?";
    const visitUrl = `/doctor/patients/${encodeURIComponent(patient.id)}/visits/${encodeURIComponent(visit.id)}`;
    const card = <>
        <span className="doctor-submitted-visit__identity">
          <span className="doctor-submitted-visit__avatar" aria-hidden="true">{initials}</span>
          <span className="doctor-submitted-visit__name"><small>Patient</small><strong>{patient.name || "Patient name unavailable"}</strong><span className="doctor-submitted-visit__context">{visit.mode} · {visit.date}</span></span>
        </span>
        <span className="doctor-submitted-visit__concern"><small>Patient-reported concern</small><strong>{visit.main_concern || "Not reported"}</strong></span>
        <span className="doctor-submitted-visit__waiting"><small>Time waiting</small><strong><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><circle cx="12" cy="12" r="8.5" /><path d="M12 7v5l3.5 2" /></svg>{visit.review_status === "Waiting for doctor review" ? waitingTime(visit.submitted_at) : "Review completed"}</strong></span>
        <span className="doctor-submitted-visit__action">
          <span className={`doctor-submitted-visit__status ${visit.review_status === "Reviewed" ? "is-reviewed" : "is-pending"}`}><i aria-hidden="true" />{visit.review_status}</span>
          {patientUpdateLabel(visit) && <span className="doctor-submitted-visit__update">{patientUpdateLabel(visit)}</span>}
          {!openDetails && <span className="doctor-submitted-visit__toggle">Open visit details <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg></span>}
        </span>
    </>;
    if (!openDetails) return <div className="doctor-submitted-visit" key={visit.id}><a className="doctor-submitted-visit__summary doctor-submitted-visit__link" href={visitUrl}>{card}</a></div>;
    return <div className="doctor-submitted-visit" key={visit.id}>
      <div className="doctor-submitted-visit__summary">{card}</div>
      <div className="doctor-submitted-visit__details">
        <section className="doctor-submitted-visit__detail doctor-confirmed-summary">
          <h3>Visit summary</h3>
          {visit.confirmed_summary ? <>
            <p>Organized from this visit’s saved record and patient review. Extracted facts may include later updates; verify details with the patient.</p>
            {Object.entries(visit.confirmed_summary.reviewed_fields).some(([, value]) => value.trim()) && <div className="doctor-confirmed-summary__group">
              <h4>Patient-reviewed fields</h4>
              <p>These are the patient’s saved review entries; use them to clarify any conflicting extracted facts below.</p>
              <dl>{Object.entries(visit.confirmed_summary.reviewed_fields).filter(([, value]) => value.trim()).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
            </div>}
            {([
              ["chief_complaint", "Main concern"],
              ["history_of_present_illness", "History of present illness"],
              ["clinical_findings", "Clinical findings"],
              ["medical_background", "Medical background"],
              ["other", "Additional information"],
            ] as const).map(([category, title]) => {
              const facts = visit.confirmed_summary!.facts.filter((fact) => category === "other" ? !["chief_complaint", "history_of_present_illness", "clinical_findings", "medical_background"].includes(fact.category) : fact.category === category);
              return facts.length ? <div className="doctor-confirmed-summary__group" key={category}><h4>{title}</h4><dl>{facts.map((fact, index) => <div key={`${fact.label}-${index}`}><dt>{fact.label} <span>· {fact.status.replace(/_/g, " ")}</span></dt><dd>{fact.value}</dd></div>)}</dl></div> : null;
            })}
          </> : <p>No patient-confirmed summary is available for this visit.</p>}
        </section>
        <section className="doctor-submitted-visit__detail doctor-submitted-visit__detail--report"><h3>Generated visit report</h3><p>{visit.report_summary || "No draft report available for this visit."}</p></section>
        <p className="doctor-submitted-visit__disclaimer">Patient-reported information and generated summaries are not a diagnosis.</p>
      </div>
    </div>;
  })}</div>;
}

export function PatientCards({ patients, onOpen }: { patients: DoctorPatientSummary[]; onOpen: (id: string) => void }) {
  const ordered = [...patients].sort((a, b) => Number(b.pending_reviews > 0) - Number(a.pending_reviews > 0) || (a.name || "").localeCompare(b.name || ""));
  return <div className="doctor-patient-grid">{ordered.map((patient) => {
    const name = patient.name || "Patient name unavailable";
    const initials = patient.name?.split(/\s+/).filter(Boolean).slice(0, 2).map((part) => Array.from(part)[0].toLocaleUpperCase()).join("") || "?";
    return <button className="doctor-patient-card doctor-patient-card--clickable" type="button" key={patient.id} aria-label={`Open patient summary for ${name}`} onClick={() => onOpen(patient.id)}>
      <span className="doctor-patient-card__top"><span className="doctor-patient-avatar">{initials}</span><span><strong>{name}</strong><p>{patient.latest_visit ? `Latest submitted visit: ${patient.latest_visit.date}` : "No submitted visits"}</p></span></span>
      <span className="doctor-visit-meta"><span>{patient.pending_reviews} visit{patient.pending_reviews === 1 ? "" : "s"} awaiting review</span></span>
    </button>;
  })}</div>;
}

type ReportEntry = { patient: DoctorPatientSummary; visit: DoctorVisit; requests: CareRequest[] };

export function DoctorReports({ patients }: { patients: DoctorPatientSummary[] }) {
  const [entries, setEntries] = useState<ReportEntry[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setEntries(null); setFailed(false);
    const jobs = patients.flatMap((patient) => patient.visits.filter((visit) => visit.patient_attachment_count > 0).map(async (visit) => {
      const care = await getVisitCare(visit.id);
      return { patient, visit, requests: care.requests.filter((request) => request.attachments.length > 0) };
    }));
    Promise.allSettled(jobs).then((results) => {
      if (!active) return;
      setEntries(results.flatMap((result) => result.status === "fulfilled" && result.value.requests.length ? [result.value] : []));
      setFailed(results.some((result) => result.status === "rejected"));
    });
    return () => { active = false; };
  }, [patients, attempt]);
  return <div className="doctor-section-page doctor-reports-page"><h1>Reports</h1><p>Files submitted by your assigned patients, grouped by patient and visit. Files are not malware-scanned; open with care.</p>
    {failed && <p role="alert">Some patient files could not be loaded. <button type="button" onClick={() => setAttempt((value) => value + 1)}>Retry</button></p>}
    {!entries ? <p role="status">Loading patient reports…</p> : !entries.length && !failed ? <p>No patient-uploaded files are available yet.</p> : patients.map((patient) => {
      const visits = entries.filter((entry) => entry.patient.id === patient.id);
      if (!visits.length) return null;
      return <section className="doctor-workspace-card doctor-reports-patient" key={patient.id}><div className="doctor-workspace-heading"><h2>{patient.name || "Patient name unavailable"}</h2><a href={`/doctor/patients/${encodeURIComponent(patient.id)}`}>Patient details</a></div>
        {visits.map(({ visit, requests }) => <div className="doctor-reports-visit" key={visit.id}><h3>{visit.mode} visit · {visit.date}</h3><a href={`/doctor/patients/${encodeURIComponent(patient.id)}/visits/${encodeURIComponent(visit.id)}`}>Open related visit</a>
          {requests.map((request) => <div key={request.id}><h4>{request.title} · {request.kind}</h4>{request.attachments.map((file) => <div className="doctor-report-file" key={file.id}><span><strong>{file.filename}</strong><small>{Math.ceil(file.size / 1024)} KB · {file.created_at}</small></span><span><a href={visitAttachmentUrl(visit.id, request.id, file.id, true)} target="_blank" rel="noopener noreferrer">Open report</a> <a href={visitAttachmentUrl(visit.id, request.id, file.id)} download>Download</a></span></div>)}</div>)}
        </div>)}
      </section>;
    })}
  </div>;
}

export default function DoctorPatientDirectory({ patients, loading, error, onOpen }: { patients: DoctorPatientSummary[]; loading: boolean; error: string; onOpen: (id: string) => void }) {
  return <div className="doctor-patients-directory">
    <section className="doctor-intro"><div><span>Patient directory</span><h1>Patients</h1><p>Patient accounts explicitly assigned to your doctor account.</p></div>{!loading && !error && <div><strong>{patients.length}</strong><span>Assigned patients</span></div>}</section>
    {loading ? <div className="doctor-empty-state" role="status">Loading assigned patients…</div> : error ? <div className="doctor-empty-state" role="alert"><strong>Patient directory unavailable</strong><p>{error}</p></div> : patients.length ? <PatientCards patients={patients} onOpen={onOpen} /> : <div className="doctor-empty-state"><strong>No patients assigned</strong><p>No patient accounts are currently assigned to this doctor. Existing patient records have not been deleted.</p></div>}
  </div>;
}
