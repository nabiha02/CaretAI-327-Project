import { useEffect, useState, type FormEvent } from "react";
import { createAdminAccount, getAdminAccounts, updateAdminAccount, type AdminAccount } from "../data/api";

type Role = "doctor" | "patient" | "caregiver";
export function AccountManagement({ doctors }: { doctors: boolean }) {
  const [accounts, setAccounts] = useState<AdminAccount[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<AdminAccount | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<Role>(doctors ? "doctor" : "patient");
  const load = async () => { setAccounts(await getAdminAccounts()); };
  useEffect(() => { setLoading(true); setError(""); setShowForm(false); setEditing(null); setRole(doctors ? "doctor" : "patient"); getAdminAccounts().then(setAccounts).catch((e: unknown) => setError(e instanceof Error ? e.message : "Could not load accounts")).finally(() => setLoading(false)); }, [doctors]);
  const filtered = accounts.filter((a) => (doctors ? a.role === "doctor" : a.role !== "doctor") && `${a.full_name} ${a.email}`.toLowerCase().includes(search.toLowerCase()));
  const reset = () => { setName(""); setEmail(""); setPassword(""); setEditing(null); setRole(doctors ? "doctor" : "patient"); setShowForm(false); };
  const edit = (account: AdminAccount) => { setEditing(account); setName(account.full_name); setEmail(account.email); setPassword(""); setShowForm(true); setError(""); };
  const save = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError("");
    try { if (editing) await updateAdminAccount(editing.id, { full_name: name, email }); else await createAdminAccount({ full_name: name, email, password, role }); reset(); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not save account"); }
    finally { setBusy(false); }
  };
  const toggle = async (account: AdminAccount) => {
    if (!window.confirm(`${account.is_active ? "Deactivate" : "Reactivate"} ${account.full_name}?${account.is_active ? " Existing local API sessions will be signed out." : ""}`)) return;
    setBusy(true); setError("");
    try { await updateAdminAccount(account.id, { is_active: !account.is_active }); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not update account"); }
    finally { setBusy(false); }
  };
  return <div className="admin-dashboard">
    <section className="admin-page-intro"><div><span>Account management</span><h1>{doctors ? "Doctors" : "Patients & caregivers"}</h1><p>Manage database accounts; existing demo sign-ins are separate.</p></div><button className="admin-primary-button" onClick={() => { reset(); setShowForm(true); }} type="button">Add account</button></section>
    {error && <p className="admin-form-error" role="alert">{error}</p>}
    {showForm && <form className="admin-panel admin-account-form" onSubmit={save}>
      <h2>{editing ? "Edit account" : "Create account"}</h2>
      <label>Full name<input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label>Email<input required type="email" maxLength={320} value={email} onChange={(e) => setEmail(e.target.value)} /></label>
      {!editing && <><label>Role<select value={role} onChange={(e) => setRole(e.target.value as Role)}>{doctors ? <option value="doctor">Doctor</option> : <><option value="patient">Patient</option><option value="caregiver">Caregiver</option></>}</select></label><label>Initial password<input required type="password" minLength={8} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} /><small>Use at least 8 characters with a letter and a number.</small></label></>}
      <div className="admin-form-actions"><button className="admin-primary-button" disabled={busy} type="submit">{busy ? "Saving…" : "Save account"}</button><button type="button" disabled={busy} onClick={reset}>Cancel</button></div>
    </form>}
    <section className="admin-panel admin-local-table"><label>Search accounts <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Name or email" /></label>
      {loading ? <p>Loading accounts…</p> : filtered.length === 0 ? <p>No matching accounts.</p> : <div className="admin-table-scroll"><table><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th>Actions</th></tr></thead><tbody>{filtered.map((account) => <tr key={account.id}><td>{account.full_name}</td><td>{account.email}</td><td>{account.role}</td><td>{account.is_active ? "Active" : "Inactive"}</td><td><button type="button" disabled={busy} onClick={() => edit(account)}>Edit</button>{" · "}<button type="button" disabled={busy} onClick={() => void toggle(account)}>{account.is_active ? "Deactivate" : "Reactivate"}</button></td></tr>)}</tbody></table></div>}
    </section>
  </div>;
}
