import { useEffect, type ReactNode } from "react";
import { localDoctorDemo } from "./api";
import { createBrowserRouter, Navigate, useNavigate } from "react-router";
import AdminAccessPage from "../admin/access/AdminAccessPage";
import AdminApp from "../admin/layout/AdminApp";
import { getAdminSession } from "../admin/data/api";
import DoctorApp from "../doctor/layout/DoctorApp";
import DoctorRegistrationPage from "../auth/pages/DoctorRegistrationPage";
import DoctorVerificationPage from "../auth/pages/DoctorVerificationPage";
import { useAuth } from "../auth/AuthContext";
import LandingPage from "../landing/pages/LandingPage";
import PatientApp from "../patient/layout/PatientApp";
import PatientRegistrationPage from "../auth/pages/PatientRegistrationPage";
import SignInPage from "../auth/pages/SignInPage";
import SignUpRolePage from "../auth/pages/SignUpRolePage";

function ProtectedRoute({ area, children }: { area: "patient" | "doctor"; children: ReactNode }) {
  const { user, isLoading } = useAuth();
  if (isLoading) return <main aria-live="polite">Checking your secure session…</main>;
  if (!user) return <Navigate to="/auth/sign-in" replace />;
  if (area === "patient" && user.role !== "patient" && user.role !== "caregiver") {
    return <Navigate to="/" replace />;
  }
  if (area === "doctor" && user.role !== "doctor") return <Navigate to="/" replace />;
  if (area === "doctor" && !localDoctorDemo) return <Navigate to="/auth/doctor-verification" replace />;
  return children;
}

function ProtectedAdminRoute({ children }: { children: ReactNode }) {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  useEffect(() => { let active = true; getAdminSession().then((user) => { if (active) setAllowed(user.role === "admin"); }).catch(() => { if (active) setAllowed(false); }); return () => { active = false; }; }, []);
  if (allowed === null) return <main aria-live="polite">Checking administrator session…</main>;
  if (!allowed) return <Navigate to="/admin/demo-access" replace />;
  return children;
}

function DoctorVerificationRoute() {
  const { user, isLoading } = useAuth();
  if (isLoading) return <main aria-live="polite">Checking your secure session…</main>;
  if (user?.role !== "doctor") return <Navigate to="/auth/sign-in" replace />;
  return <DoctorVerificationPage />;
}

function LogoutRoute() {
  const navigate = useNavigate();
  const { signOut: clearSession } = useAuth();
  useEffect(() => {
    void clearSession().catch(() => undefined).finally(() => navigate("/", { replace: true }));
  }, [clearSession, navigate]);
  return <main aria-live="polite">Signing out…</main>;
}

export const router = createBrowserRouter([
  {
    path: "/",
    children: [
      { index: true, Component: LandingPage },
      { path: "auth/sign-in", Component: SignInPage },
      { path: "auth/sign-up", Component: SignUpRolePage },
      { path: "auth/sign-up/patient", Component: PatientRegistrationPage },
      { path: "auth/sign-up/doctor", Component: DoctorRegistrationPage },
      { path: "auth/doctor-verification", Component: DoctorVerificationRoute },
      { path: "admin/demo-access", Component: AdminAccessPage },
      { path: "admin/*", element: <ProtectedAdminRoute><AdminApp /></ProtectedAdminRoute> },
      { path: "patient/*", element: <ProtectedRoute area="patient"><PatientApp /></ProtectedRoute> },
      { path: "doctor/*", element: <ProtectedRoute area="doctor"><DoctorApp /></ProtectedRoute> },
      { path: "logout", element: <LogoutRoute /> },
      { path: "*", element: <Navigate to="/" replace /> },
    ],
  },
]);
