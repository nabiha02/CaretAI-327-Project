import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { AdminIcon } from "../components/AdminIcon";
import { AccountManagement } from "../components/AccountManagement";
import { AuditLogs } from "../components/AuditLogs";
import { PlaceholderPage } from "../components/PlaceholderPage";
import { Dashboard } from "../dashboard/Dashboard";
import { VerificationQueue } from "../doctor-verification/VerificationQueue";
import { ApplicationReview } from "../doctor-verification/ApplicationReview";
import { getDoctorVerificationApplications } from "../data/adminVerificationData";
import { adminSignOut, getAdminSession, type AdminUser } from "../data/api";
import { adminNav } from "./adminNav";
import "../styles/admin.css";

export default function AdminApp() {
  const location = useLocation();
  const navigate = useNavigate();
  const [user, setUser] = useState<AdminUser | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [verificationApplications, setVerificationApplications] = useState(getDoctorVerificationApplications);
  useEffect(() => { getAdminSession().then(setUser).catch(() => navigate("/admin/demo-access", { replace: true })); }, [navigate]);
  useEffect(() => { if (location.pathname === "/admin" || location.pathname === "/admin/") navigate("/admin/dashboard", { replace: true }); }, [location.pathname, navigate]);
  useEffect(() => {
    const sync = () => setVerificationApplications(getDoctorVerificationApplications());
    window.addEventListener("caretai-verifications-changed", sync);
    return () => window.removeEventListener("caretai-verifications-changed", sync);
  }, []);
  const activeItem = adminNav.find((item) => location.pathname.startsWith(item.route)) ?? adminNav[0];
  const goTo = (route: string) => { navigate(route); setMobileOpen(false); };
  const verification = location.pathname.startsWith("/admin/doctor-verification");
  return <div className={`admin-shell ${collapsed ? "admin-shell--collapsed" : ""}`}>
    <button className={`admin-sidebar-backdrop ${mobileOpen ? "is-open" : ""}`} type="button" aria-label="Close navigation" onClick={() => setMobileOpen(false)} />
    <aside className={`admin-sidebar ${mobileOpen ? "is-open" : ""}`}><div>
      <button className="admin-brand" type="button" onClick={() => goTo("/admin/dashboard")}><span className="admin-brand-mark"><AdminIcon name="brand" size={23} /></span><span className="admin-brand__copy"><strong>CARETAI</strong><small>Administration</small></span></button>
      <nav className="admin-nav" aria-label="Admin navigation">{adminNav.map((item) => <button className={activeItem.route === item.route ? "is-active" : ""} type="button" key={item.route} onClick={() => goTo(item.route)} title={collapsed ? item.label : undefined}><AdminIcon name={item.icon} size={18} /><span>{item.label}</span></button>)}</nav>
    </div><div className="admin-sidebar__bottom"><button className="admin-collapse" type="button" onClick={() => setCollapsed(!collapsed)}><AdminIcon name="collapse" size={16} /><span>{collapsed ? "Expand sidebar" : "Collapse sidebar"}</span></button><div className="admin-account"><span className="admin-avatar">{user?.full_name.slice(0, 1).toUpperCase()}</span><span className="admin-account__copy"><strong>{user?.full_name}</strong><small>Administrator</small></span><button type="button" aria-label="Sign out" onClick={() => void adminSignOut().catch(() => undefined).finally(() => navigate("/"))}><AdminIcon name="logout" size={17} /></button></div></div></aside>
    <main className="admin-main"><header className="admin-topbar"><button className="admin-menu-button" type="button" onClick={() => setMobileOpen(true)} aria-label="Open navigation"><AdminIcon name="menu" size={19} /></button><span className="admin-date">Local administration</span></header>
      {verification && <div className="admin-demo-warning" role="note">Demo only: doctor verification decisions are stored in this browser and do not verify or change database accounts.</div>}
      {location.pathname === "/admin/dashboard" ? <Dashboard navigate={goTo} />
        : location.pathname === "/admin/doctors" ? <AccountManagement doctors />
        : location.pathname === "/admin/users" ? <AccountManagement doctors={false} />
        : location.pathname === "/admin/audit-logs" ? <AuditLogs />
        : location.pathname === "/admin/doctor-verification" ? <VerificationQueue applications={verificationApplications} navigate={goTo} />
        : location.pathname.match(/^\/admin\/doctor-verification\/([^/]+)$/) ? <ApplicationReview application={verificationApplications.find((a) => a.id === location.pathname.split("/").pop())} reviewer={user?.full_name ?? "Administrator"} navigate={goTo} onApplicationsChange={setVerificationApplications} />
        : <PlaceholderPage navItem={activeItem} navigate={goTo} />}
    </main>
  </div>;
}
