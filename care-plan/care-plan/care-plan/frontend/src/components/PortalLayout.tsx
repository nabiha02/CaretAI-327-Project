import type { ReactNode } from "react";
import Icon from "./Icon";

// Placeholder signed-in user (there is no login in this build).
const USER = { name: "SK Nazmus Sadat", role: "Patient", initials: "SN" };

export default function PortalLayout({ children }: { children: ReactNode }) {
  return (
    <div className="portal">
      <aside className="p-side no-print">
        <div className="p-brand">
          <span className="p-logo"><Icon name="logo" size={22} /></span>
          CARETAI
        </div>
        <nav className="p-nav" aria-label="Patient portal">
          <button type="button" className="p-nav-item on" aria-current="page">
            <Icon name="care" size={20} />
            Care Plan
          </button>
        </nav>
        <div className="p-user">
          <span className="avatar">{USER.initials}</span>
          <div>
            <p className="p-user-name">{USER.name}</p>
            <p className="p-user-role">{USER.role}</p>
          </div>
          <button type="button" className="p-logout" aria-label="Log out"><Icon name="logout" size={18} /></button>
        </div>
      </aside>

      <div className="p-main">
        <div className="p-top no-print">
          <div>
            <p className="eyebrow">Patient portal</p>
            <p className="p-crumb">Care Plan</p>
          </div>
          <div className="p-top-right">
            <button type="button" className="p-bell" aria-label="Notifications"><Icon name="bell" size={20} /></button>
            <span className="avatar">{USER.initials}</span>
          </div>
        </div>
        {children}
      </div>
    </div>
  );
}