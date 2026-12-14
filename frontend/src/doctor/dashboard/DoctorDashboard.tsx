import { useMemo, type ReactNode } from "react";
import type { DoctorPatientSummary } from "../../app/api";
import { PatientCards, SubmittedVisits } from "../patients/DoctorPatientDirectory";

type DashboardIconName = "visits" | "patients" | "reports" | "care" | "info" | "calendar" | "arrow" | "user";

function DashboardIcon({ name, size = 16 }: { name: DashboardIconName; size?: number }) {
  const paths: Record<DashboardIconName, ReactNode> = {
    visits: <><rect x="4" y="5" width="16" height="15" rx="2" /><path d="M8 3v4M16 3v4M4 10h16M8 14h8M8 17h5" /></>,
    patients: <><circle cx="9" cy="8" r="3" /><path d="M3.5 19c.5-3.2 2.5-5 5.5-5s5 1.8 5.5 5M16 7.5a2.5 2.5 0 0 1 0 5M16.5 15c2.3.2 3.7 1.6 4 4" /></>,
    reports: <><path d="M6 3h9l3 3v15H6Z" /><path d="M15 3v4h4M9 11h6M9 15h6M9 18h4" /></>,
    care: <><path d="M12 20s-7.5-4.4-7.5-10.2A4.3 4.3 0 0 1 12 6.9a4.3 4.3 0 0 1 7.5 2.9C19.5 15.6 12 20 12 20Z" /><path d="M8.5 12h2l1-2.2 1.3 4.1 1-1.9h1.7" /></>,
    info: <><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" /></>,
    calendar: <><rect x="3.5" y="5" width="17" height="16" rx="2" /><path d="M8 3v4M16 3v4M3.5 10h17" /></>,
    arrow: <path d="M5 12h13M14 8l4 4-4 4" />,
    user: <><circle cx="12" cy="8" r="3.4" /><path d="M5.5 19c.6-3.4 2.9-5.2 6.5-5.2s5.9 1.8 6.5 5.2" /></>,
  };
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>;
}

const metrics: { key: string; icon: DashboardIconName; label: string }[] = [
  { key: "review", icon: "visits", label: "Visits awaiting review" },
  { key: "info", icon: "info", label: "Patients awaiting information" },
  { key: "followUp", icon: "calendar", label: "Follow-ups requiring attention" },
  { key: "carePlan", icon: "care", label: "Care-plan updates to review" },
];
const quickLinks: { label: string; hint: string; route: string; icon: DashboardIconName }[] = [
  { label: "Visit Reviews", hint: "Work through the visit review queue", route: "/doctor/visits", icon: "visits" },
  { label: "Patients", hint: "Open the patient directory", route: "/doctor/patients", icon: "patients" },
  { label: "Reports", hint: "Check report status for your patients", route: "/doctor/reports", icon: "reports" },
  { label: "Care Plans", hint: "Track doctor-approved plan items", route: "/doctor/care-plans", icon: "care" },
];

export default function DoctorDashboard({ doctorName, patients, error, onNavigate }: { doctorName: string; patients: DoctorPatientSummary[] | null; error: string; onNavigate: (route: string) => void }) {
  const today = useMemo(() => new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" }).format(new Date()), []);
  const waiting = patients?.filter((patient) => patient.pending_reviews > 0) ?? [];
  const pending = waiting.reduce((sum, patient) => sum + patient.pending_reviews, 0);
  const recent = [...(patients ?? [])].filter((patient) => patient.latest_visit).sort((a, b) => (b.latest_visit?.recorded_at ?? "").localeCompare(a.latest_visit?.recorded_at ?? "")).slice(0, 5);
  const loading = !patients && !error;
  const openPatient = (id: string) => onNavigate(`/doctor/patients/${encodeURIComponent(id)}`);

  return (
    <div className="doctor-dashboard">
      <section className="doctor-dashboard__bar">
        <div className="doctor-dashboard__bar-main"><span className="doctor-dashboard__bar-label">Your work queue</span><strong>{loading ? "Loading work queue…" : error ? "Work queue unavailable" : `${pending} submitted visit${pending === 1 ? "" : "s"} awaiting review`}</strong><p>{error || (patients ? `${patients.length} patient account${patients.length === 1 ? "" : "s"} assigned to you` : "Loading assigned patients")}</p></div>
        <div className="doctor-dashboard__bar-meta"><span className="doctor-dashboard__greeting"><DashboardIcon name="user" size={13} /> {doctorName ? `Welcome back, ${doctorName}` : "Doctor profile unavailable"}</span><span className="doctor-dashboard__date"><DashboardIcon name="calendar" size={13} /> {today}</span></div>
      </section>
      <section className="doctor-metrics" aria-label="Work overview">
        {metrics.map((metric) => <div className={`doctor-metric doctor-metric--${metric.key}`} key={metric.key}><span className="doctor-metric__icon"><DashboardIcon name={metric.icon} size={17} /></span><span className="doctor-metric__body"><strong>{metric.key === "review" && patients && !error ? pending : "—"}</strong><span>{metric.label}</span><small>{metric.key === "review" && patients && !error ? "Submitted visits" : loading && metric.key === "review" ? "Loading" : "Unavailable"}</small></span></div>)}
      </section>
      <div className="doctor-dashboard-layout">
        <div>
          <section className="doctor-queue" aria-label="Needs your attention"><div className="doctor-section-heading"><div><h2>Needs Your Attention</h2><p>Submitted visits awaiting review</p></div></div>{loading ? <div className="doctor-queue-empty" role="status">Loading assigned patients…</div> : error ? <div className="doctor-queue-empty" role="alert"><strong>Work queue unavailable</strong><p>{error}</p></div> : waiting.length ? <PatientCards patients={waiting} onOpen={openPatient} /> : <div className="doctor-queue-empty"><strong>No submitted visits awaiting review</strong><p>This only reflects patients assigned to your account.</p></div>}</section>
          <section className="doctor-patient-section"><div className="doctor-section-heading"><div><h2>Submitted Sessions</h2><p>Patient-confirmed visits from your assigned patients</p></div></div>{loading ? <p role="status">Loading submitted sessions…</p> : error ? <p role="alert">Submitted sessions unavailable.</p> : <SubmittedVisits patients={patients ?? []} />}</section>
          <section className="doctor-patient-section"><div className="doctor-section-heading"><div><h2>Your Patients</h2><p>Patient accounts assigned to you</p></div></div>{loading ? <p role="status">Loading…</p> : error ? <p>Patient list unavailable.</p> : patients?.length ? <PatientCards patients={patients} onOpen={openPatient} /> : <div className="doctor-empty-state"><strong>No patients assigned</strong><p>No patient accounts are currently assigned to this doctor. Existing patient records have not been deleted.</p></div>}</section>
        </div>
        <aside className="doctor-side">
          <section className="doctor-side-card"><div className="doctor-side-card__head"><h3>Quick links</h3></div><div className="doctor-quicklinks">{quickLinks.map((link) => <button type="button" key={link.route} onClick={() => onNavigate(link.route)}><span><DashboardIcon name={link.icon} size={16} /></span><div><strong>{link.label}</strong><small>{link.hint}</small></div><DashboardIcon name="arrow" size={13} /></button>)}</div></section>
          <section className="doctor-side-card"><div className="doctor-side-card__head"><h3>Recently active</h3><span>By submitted visit</span></div>{loading ? <p>Loading…</p> : error ? <p>Recent activity unavailable.</p> : recent.length ? <div className="doctor-recent">{recent.map((patient) => <button className="doctor-recent-item" type="button" key={patient.id} onClick={() => openPatient(patient.id)}><span className="doctor-recent-item__body"><strong>{patient.name || "Patient name unavailable"}</strong><small>Submitted visit: {patient.latest_visit?.date}</small></span></button>)}</div> : <p>No submitted visits for assigned patients.</p>}<button className="doctor-side-link" type="button" onClick={() => onNavigate("/doctor/patients")}>View patients <DashboardIcon name="arrow" size={12} /></button></section>
        </aside>
      </div>
      <p className="doctor-dashboard__disclaimer"><DashboardIcon name="info" size={13} /> This tool collects information for a doctor; it does not provide a diagnosis.</p>
    </div>
  );
}
