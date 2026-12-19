import { useEffect, useState } from "react";
import { getAuditLogs, type AuditEvent } from "../data/api";

export function AuditLogs() {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => { getAuditLogs().then(setEvents).catch((e: unknown) => setError(e instanceof Error ? e.message : "Could not load audit logs")).finally(() => setLoading(false)); }, []);
  return <div className="admin-dashboard"><section className="admin-page-intro"><div><span>Accountability</span><h1>Audit logs</h1><p>Most recent 200 account changes. Sensitive values are not recorded.</p></div></section>
    <section className="admin-panel admin-local-table">{error && <p role="alert">{error}</p>}{loading ? <p>Loading audit logs…</p> : !events.length ? <p>No account changes recorded yet.</p> : <div className="admin-table-scroll"><table><thead><tr><th>Time</th><th>Administrator</th><th>Action</th><th>Account ID</th><th>Fields</th></tr></thead><tbody>{events.map((event) => <tr key={event.id}><td>{new Date(event.created_at).toLocaleString()}</td><td>{event.actor_name}</td><td>{event.action}</td><td>{event.target_id}</td><td>{event.details.fields.join(", ")}</td></tr>)}</tbody></table></div>}</section>
  </div>;
}
