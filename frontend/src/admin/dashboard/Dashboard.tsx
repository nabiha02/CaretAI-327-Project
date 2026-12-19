import { useEffect, useState } from "react";
import { getAdminDashboard, type AdminDashboard } from "../data/api";
import { StatCard } from "../components/StatCard";

export function Dashboard({ navigate }: { navigate: (route: string) => void }) {
  const [data, setData] = useState<AdminDashboard | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { getAdminDashboard().then(setData).catch((e: unknown) => setError(e instanceof Error ? e.message : "Could not load dashboard")); }, []);
  return <div className="admin-dashboard">
    <section className="admin-page-intro"><div><span>Administration workspace</span><h1>Admin overview</h1><p>Account activity from the local administrator database.</p></div><div className="admin-demo-pill">Local database · Prototype</div></section>
    {error && <p role="alert">{error}</p>}{!data && !error && <p aria-live="polite">Loading dashboard…</p>}
    {data && <section className="admin-stats-grid" aria-label="Account summary">
      <StatCard label="Doctors" value={data.doctors} detail="Local database accounts" icon="doctors" onClick={() => navigate("/admin/doctors")} />
      <StatCard label="Patients" value={data.patients} detail="Local database accounts" icon="users" onClick={() => navigate("/admin/users")} />
      <StatCard label="Caregivers" value={data.caregivers} detail="Local database accounts" icon="users" onClick={() => navigate("/admin/users")} />
      <StatCard label="Active accounts" value={data.active} detail={`${data.audit_events} audit events`} icon="check" onClick={() => navigate("/admin/audit-logs")} />
    </section>}
    <section className="admin-panel admin-local-note"><h2>Local workspace</h2><p>These database accounts are separate from this branch’s patient and doctor demo sign-ins. Doctor verification remains a browser-only demo.</p></section>
  </div>;
}
