import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { adminSignIn, adminSignOut } from "../data/api";
import "../styles/admin.css";

export default function AdminAccessPage() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const user = await adminSignIn(email, password);
      if (user.role !== "admin") { await adminSignOut(); throw new Error("Administrator access required."); }
      navigate("/admin/dashboard");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not sign in."); }
    finally { setBusy(false); }
  };
  return <main className="admin-access"><section className="admin-access__card">
    <span className="admin-access__label">CARETAI administration</span><h1>Administrator sign in</h1>
    <p>Use an administrator account provisioned locally. This sign-in is separate from the patient and doctor demos.</p>
    <form className="admin-account-form admin-access-form" onSubmit={submit}>
      <label>Email<input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
      <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></label>
      {error && <p className="admin-form-error" role="alert">{error}</p>}
      <button className="admin-primary-button" type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
    </form><Link className="admin-text-button" to="/">Return to CARETAI home</Link>
  </section></main>;
}
