import { useEffect, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router";
import { useAuth } from "../../auth/AuthContext";
import DoctorDashboard from "../dashboard/DoctorDashboard";
import DoctorPatientDirectory, { SubmittedVisits } from "../patients/DoctorPatientDirectory";
import DoctorPatientWorkspace from "../patients/DoctorPatientWorkspace";
import { DOCTOR_SPECIALTIES, listDoctorPatients, updateDoctorSpecialty, type DoctorPatientSummary } from "../../app/api";

type DoctorIconName = "brand" | "dashboard" | "patients" | "visits" | "reports" | "care" | "bell" | "settings" | "logout" | "menu";

function DoctorIcon({ name, size = 20 }: { name: DoctorIconName; size?: number }) {
  const paths: Record<DoctorIconName, ReactNode> = {
    brand: <><path d="M12 3.2c-2.8 0-5 2.1-5 4.7 0 1 .3 1.9.8 2.7C5.6 11.3 4 13.3 4 15.8c0 2.8 2.1 5 4.8 5 1.3 0 2.5-.5 3.3-1.4.8.9 2 1.4 3.3 1.4 2.7 0 4.8-2.2 4.8-5 0-2.5-1.6-4.5-3.8-5.2.5-.8.8-1.7.8-2.7 0-2.6-2.3-4.7-5.2-4.7Z" /><path d="M12 6.7v9.9M8.7 11.7h6.6" /></>,
    dashboard: <><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" /></>,
    patients: <><circle cx="9" cy="8" r="3" /><path d="M3.5 19c.5-3.2 2.5-5 5.5-5s5 1.8 5.5 5M16 7.5a2.5 2.5 0 0 1 0 5M16.5 15c2.3.2 3.7 1.6 4 4" /></>,
    visits: <><rect x="4" y="5" width="16" height="15" rx="2" /><path d="M8 3v4M16 3v4M4 10h16M8 14h8M8 17h5" /></>,
    reports: <><path d="M6 3h9l3 3v15H6Z" /><path d="M15 3v4h4M9 11h6M9 15h6M9 18h4" /></>,
    care: <><path d="M12 20s-7.5-4.4-7.5-10.2A4.3 4.3 0 0 1 12 6.9a4.3 4.3 0 0 1 7.5 2.9C19.5 15.6 12 20 12 20Z" /><path d="M8.5 12h2l1-2.2 1.3 4.1 1-1.9h1.7" /></>,
    bell: <><path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 8.5h18C21 16 18 16 18 9Z" /><path d="M10 21h4" /></>,
    settings: <><circle cx="12" cy="12" r="3" /><path d="M19 13.5a7.5 7.5 0 0 0 0-3l2-1.5-2-3.4-2.4 1a8 8 0 0 0-2.6-1.5L13.5 2h-4L9 5.1a8 8 0 0 0-2.6 1.5l-2.4-1L2 9l2 1.5a7.5 7.5 0 0 0 0 3L2 15l2 3.4 2.4-1A8 8 0 0 0 9 18.9l.5 3.1h4l.5-3.1a8 8 0 0 0 2.6-1.5l2.4 1 2-3.4Z" /></>,
    logout: <><path d="M10 4H5.5v16H10M14 8l4 4-4 4M8 12h10" /></>,
    menu: <path d="M4 7h16M4 12h16M4 17h16" />,
  };
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>;
}

const doctorNav: { label: string; route: string; icon: DoctorIconName }[] = [
  { label: "Dashboard", route: "/doctor/dashboard", icon: "dashboard" },
  { label: "Patients", route: "/doctor/patients", icon: "patients" },
  { label: "Visit Reviews", route: "/doctor/visits", icon: "visits" },
  { label: "Reports", route: "/doctor/reports", icon: "reports" },
  { label: "Care Plans", route: "/doctor/care-plans", icon: "care" },
  { label: "Notifications", route: "/doctor/notifications", icon: "bell" },
  { label: "Settings", route: "/doctor/settings", icon: "settings" },
];

export default function DoctorApp() {
  const { user, setUser } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [logoutOpen, setLogoutOpen] = useState(false);
  const [specialty, setSpecialty] = useState(user?.specialty ?? "");
  const [specialtyMessage, setSpecialtyMessage] = useState("");
  const [specialtySaving, setSpecialtySaving] = useState(false);
  const [patientResult, setPatientResult] = useState<{ doctorId: string; path: string; patients: DoctorPatientSummary[] | null; error: string } | null>(null);
  const currentResult = patientResult && patientResult.doctorId === user?.id && patientResult.path === location.pathname ? patientResult : null;
  const patients = currentResult?.patients ?? null;
  const patientsError = currentResult?.error ?? "";

  useEffect(() => {
    let active = true;
    if (user?.role === "doctor") {
      const doctorId = user.id;
      const path = location.pathname;
      const load = () => listDoctorPatients()
        .then((data) => { if (active) setPatientResult({ doctorId, path, patients: data, error: "" }); })
        .catch(() => { if (active) setPatientResult({ doctorId, path, patients: null, error: "Could not load assigned patients. Check your session and the CARETAI backend." }); });
      void load();
      const timer = window.setInterval(load, 30000);
      window.addEventListener("focus", load);
      return () => { active = false; window.clearInterval(timer); window.removeEventListener("focus", load); };
    }
    return () => { active = false; };
  }, [user?.id, user?.role, location.pathname]);

  useEffect(() => {
    if (location.pathname === "/doctor" || location.pathname === "/doctor/") navigate("/doctor/dashboard", { replace: true });
  }, [location.pathname, navigate]);

  const saveSpecialty = async () => {
    if (!specialty || specialtySaving) return;
    setSpecialtySaving(true);
    setSpecialtyMessage("");
    try {
      const updated = await updateDoctorSpecialty(specialty);
      setUser(updated);
      setSpecialtyMessage("Specialty saved.");
    } catch (error) {
      setSpecialtyMessage(error instanceof Error ? error.message : "Could not save specialty.");
    } finally { setSpecialtySaving(false); }
  };

  const name = user?.role === "doctor" ? user.full_name.trim() : "";
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map((part) => Array.from(part)[0].toLocaleUpperCase()).join("");
  const activeNav = doctorNav.find((item) => location.pathname === item.route || location.pathname.startsWith(`${item.route}/`))?.label ?? "Dashboard";
  const patientId = location.pathname.match(/^\/doctor\/patients\/([^/]+)(?:\/|$)/)?.[1];
  const visitId = location.pathname.match(/^\/doctor\/patients\/[^/]+\/visits\/([^/]+)(?:\/care)?\/?$/)?.[1];
  const patientTab = location.pathname.endsWith("/history") ? "history" : location.pathname.endsWith("/care") ? "care" : visitId ? "details" : "overview";
  const selectedPatient = patientId ? patients?.find((patient) => patient.id === patientId) : undefined;
  const markPatientVisitReviewed = (reviewedId: string) => {
    setPatientResult((current) => {
      if (!current?.patients) return current;
      const patients = current.patients.map((patient) => {
        if (!patient.visits.some((visit) => visit.id === reviewedId)) return patient;
        const visits = patient.visits.map((visit) => visit.id === reviewedId ? { ...visit, status: "Reviewed" as const, review_status: "Reviewed" as const } : visit);
        return { ...patient, visits, pending_reviews: visits.filter((visit) => visit.review_status === "Waiting for doctor review").length, latest_visit: visits.find((visit) => visit.id === patient.latest_visit?.id) ?? patient.latest_visit };
      });
      return { ...current, patients };
    });
  };
  const navigateDoctor = (route: string) => {
    navigate(route);
    setMobileNavOpen(false);
    setNotificationsOpen(false);
    setProfileOpen(false);
  };

  return (
    <div className="doctor-shell">
      <button className={`doctor-nav-backdrop ${mobileNavOpen ? "open" : ""}`} type="button" aria-label="Close navigation" onClick={() => setMobileNavOpen(false)} />
      <aside className={`doctor-sidebar ${mobileNavOpen ? "doctor-sidebar--open" : ""}`}>
        <div>
          <button className="doctor-brand" type="button" onClick={() => navigateDoctor("/doctor/dashboard")}>
            <span><DoctorIcon name="brand" size={24} /></span><div><strong>CARETAI</strong><small>Clinical review workspace</small></div>
          </button>
          <nav className="doctor-nav" aria-label="Doctor navigation">
            {doctorNav.map((item) => <button className={activeNav === item.label ? "active" : ""} type="button" key={item.label} onClick={() => navigateDoctor(item.route)}><DoctorIcon name={item.icon} size={18} /><span>{item.label}</span></button>)}
          </nav>
        </div>
        <div className="doctor-account"><div className="doctor-avatar" aria-hidden="true">{initials || "?"}</div><div><strong>{name || "Profile unavailable"}</strong><span>Doctor</span></div><button type="button" aria-label="Log out" onClick={() => setLogoutOpen(true)}><DoctorIcon name="logout" size={17} /></button></div>
      </aside>
      <main className="doctor-main">
        <header className="doctor-header">
          <div className="doctor-header__title"><button type="button" aria-label="Open navigation" onClick={() => setMobileNavOpen(true)}><DoctorIcon name="menu" size={19} /></button><div><strong>{activeNav === "Dashboard" ? "Doctor Dashboard" : activeNav}</strong><p>{activeNav === "Dashboard" ? "Review visits, follow up with patients, and manage care plans." : "CARETAI doctor workspace"}</p></div></div>
          <div className="doctor-header__actions">
            <div className="doctor-notification-control"><button className="doctor-icon-button" type="button" aria-label="Notifications" aria-expanded={notificationsOpen} onClick={() => setNotificationsOpen(!notificationsOpen)}><DoctorIcon name="bell" size={19} /></button>{notificationsOpen && <div className="doctor-notification-menu"><div><strong>Notifications</strong></div><p>Notifications are unavailable; the backend does not provide doctor notifications.</p></div>}</div>
            <div className="doctor-profile-control"><button className="doctor-avatar doctor-avatar--button" type="button" aria-label="Open doctor profile" aria-expanded={profileOpen} onClick={() => setProfileOpen(!profileOpen)}>{initials || "?"}</button>{profileOpen && <div className="doctor-profile-menu"><div><strong>{name || "Profile unavailable"}</strong><span>Doctor</span></div><button type="button" onClick={() => navigateDoctor("/doctor/settings")}><DoctorIcon name="settings" size={15} /> Settings</button><button type="button" onClick={() => setLogoutOpen(true)}><DoctorIcon name="logout" size={15} /> Log out</button></div>}</div>
          </div>
        </header>
        {location.pathname === "/doctor/dashboard" ? <DoctorDashboard doctorName={name} patients={patients} error={patientsError} onNavigate={navigateDoctor} /> : activeNav === "Patients" && !patientId ? (
          <DoctorPatientDirectory patients={patients ?? []} loading={!patients && !patientsError} error={patientsError} onOpen={(id) => navigateDoctor(`/doctor/patients/${encodeURIComponent(id)}`)} />
        ) : activeNav === "Patients" && patientId ? (
          patientsError ? <div className="doctor-section-page"><p role="alert">{patientsError}</p></div> : !patients ? <div className="doctor-section-page"><p role="status">Loading patient summary…</p></div> : !selectedPatient ? <div className="doctor-section-page"><h1>Patient unavailable</h1><p>This patient is not assigned to your account or is unavailable.</p></div> : <DoctorPatientWorkspace patient={selectedPatient} visitId={visitId} tab={patientTab} onReviewed={markPatientVisitReviewed} />
        ) : location.pathname === "/doctor/visits" ? (
          <div className="doctor-section-page"><h1>Visit Reviews</h1><p>Choose a patient-confirmed chat or voice visit to see its summary and report. Only your assigned patients are shown.</p>{patientsError ? <p role="alert">{patientsError}</p> : !patients ? <p role="status">Loading submitted sessions…</p> : <SubmittedVisits patients={patients} />}</div>
        ) : location.pathname === "/doctor/care-plans" ? (
          <div className="doctor-section-page"><h1>Care Plans</h1><p>Choose a patient and visit to add recommendations or request reports and test results.</p>{patientsError ? <p role="alert">{patientsError}</p> : !patients ? <p role="status">Loading assigned patients…</p> : patients.some((patient) => patient.visits.length) ? <section className="doctor-workspace-card">{patients.flatMap((patient) => patient.visits.map((visit) => <button className="doctor-workspace-visit" type="button" key={visit.id} onClick={() => navigateDoctor(`/doctor/patients/${encodeURIComponent(patient.id)}/visits/${encodeURIComponent(visit.id)}/care`)}><span><strong>{patient.name || "Patient name unavailable"}</strong><small>{visit.mode} · {visit.date} · {visit.main_concern || "Concern not reported"}</small></span><span>Open care plan →</span></button>))}</section> : <p>No submitted visits are available.</p>}</div>
        ) : location.pathname === "/doctor/settings" ? (
          <div className="doctor-section-page">
            <h1>Doctor settings</h1>
            <p>Choose the specialty patients can see when selecting a doctor.</p>
            <label htmlFor="doctor-settings-specialty">Specialty</label>{" "}
            <select id="doctor-settings-specialty" value={specialty} onChange={(event) => { setSpecialty(event.target.value); setSpecialtyMessage(""); }}>
              <option value="">Select your specialty</option>
              {DOCTOR_SPECIALTIES.map(([name, description]) => <option key={name} value={name}>{name} — {description}</option>)}
            </select>{" "}
            <button type="button" disabled={!specialty || specialtySaving} onClick={() => void saveSpecialty()}>{specialtySaving ? "Saving…" : "Save specialty"}</button>
            {specialtyMessage && <p role="status">{specialtyMessage}</p>}
          </div>
        ) : (
          <div className="doctor-section-page">
            <h1>{activeNav}</h1>
            <p>{activeNav === "Settings" ? "Doctor settings are not available yet." : activeNav === "Notifications" ? "Doctor notifications are not available from the backend yet." : "This doctor workflow is not available yet."}</p>
            <button type="button" onClick={() => navigateDoctor("/doctor/dashboard")}>Return to Dashboard</button>
          </div>
        )}
      </main>
      {logoutOpen && <div className="doctor-modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setLogoutOpen(false); }}><div className="doctor-logout-modal" role="dialog" aria-modal="true" aria-labelledby="doctor-logout-title"><span><DoctorIcon name="logout" size={21} /></span><h2 id="doctor-logout-title">Log out of CARETAI?</h2><p>Your clinical review session will end.</p><div><button type="button" onClick={() => setLogoutOpen(false)}>Cancel</button><button type="button" onClick={() => navigate("/logout")}>Log out</button></div></div></div>}
    </div>
  );
}
