import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { getCarePlan } from "../api";
import { MEAL_INSTRUCTION, dayLabel, doseSummary, type CarePlan as Plan } from "../types";
import { dateOnly, downloadText, initials, isRecent, longDate, planToText } from "../format";
import DoseBox from "../components/DoseBox";
import Icon, { type IconName } from "../components/Icon";
import Records from "../components/Records";

function SectionHead({ icon, title, subtitle, badge }: { icon: IconName; title: string; subtitle: string; badge?: string }) {
  return (
    <div className="sec-head">
      <span className="tile"><Icon name={icon} size={20} /></span>
      <div>
        <h2>{title}</h2>
        <p className="sub">{subtitle}</p>
      </div>
      {badge && <span className="pill warn push">{badge}</span>}
    </div>
  );
}

function DownloadMenu({ plan }: { plan: Plan }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  return (
    <div className="menu no-print" ref={ref}>
      <button type="button" className="pbtn outline" aria-haspopup="true" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name="download" size={16} /> Download Care Plan <Icon name="chevron" size={14} />
      </button>
      {open && (
        <div className="menu-list" role="menu">
          <button type="button" role="menuitem" onClick={() => { setOpen(false); window.print(); }}>
            Print or save as PDF
          </button>
          <button type="button" role="menuitem" onClick={() => {
            setOpen(false);
            downloadText(`care-plan-${plan.patient_name.trim().replace(/\s+/g, "-").toLowerCase()}.txt`, planToText(plan));
          }}>
            Download as text file
          </button>
        </div>
      )}
    </div>
  );
}

type State = "loading" | "ready" | "empty" | "error";

export default function CarePlan() {
  const navigate = useNavigate();
  const [plan, setPlan] = useState<Plan | null>(null);
  const [state, setState] = useState<State>("loading");
  const [error, setError] = useState("");

  useEffect(() => {
    getCarePlan()
      .then((p) => {
        setPlan(p);
        setState(p ? "ready" : "empty");
      })
      .catch((e: Error) => {
        setError(e.message);
        setState("error");
      });
  }, []);

  const recent = plan ? isRecent(plan.updated_at) : false;

  return (
    <main className="p-content">
      <header className="p-head">
        <p className="eyebrow teal">Doctor recommendations</p>
        <h1>Care Plan</h1>
        <p className="lead">View your current recommendations and instructions from your doctor.</p>
      </header>

      {state === "loading" && <p className="p-note" role="status">Loading your care plan…</p>}
      {state === "error" && <p className="p-note err" role="alert">{error}</p>}
      {state === "empty" && <p className="p-note">Your doctor hasn't shared a care plan yet. It will appear here once they do.</p>}

      {state === "ready" && plan && (
        <>
          <section className="pcard pbar">
            <span className="avatar lg">{initials(plan.patient_name)}</span>
            <div>
              <p className="eyebrow teal">Current patient</p>
              <p className="pname">{plan.patient_name}</p>
              {plan.age !== null && (
                <p className="sub">{plan.age} years old <span aria-hidden="true">•</span> {plan.age < 18 ? "Child" : "Adult"}</p>
              )}
            </div>
            <div className="pbar-right">
              {recent && <span className="pill warn">Updated recently</span>}
              <div>
                <p className="tiny">Last updated</p>
                <p className="strong">{longDate(plan.updated_at)}</p>
              </div>
              <div>
                <p className="tiny">Updated by</p>
                <p className="strong">{plan.updated_by}</p>
              </div>
              <DownloadMenu plan={plan} />
            </div>
          </section>

          <div className="p-grid">
            <section className="pcard">
              <SectionHead icon="pill" title="Medications" subtitle="Doctor-prescribed medications" badge={recent ? "New" : undefined} />
              <div className="two">
                {plan.medicines.map((m, i) => (
                  <article className="inner" key={i}>
                    <div className="inner-top">
                      <div>
                        <p className="eyebrow teal tiny-e">Doctor's recommendation</p>
                        <h3>{m.name}</h3>
                      </div>
                      <span className="shield" role="img" aria-label="Provided by your doctor"><Icon name="shield" size={16} /></span>
                    </div>
                    <DoseBox morning={m.morning} noon={m.noon} night={m.night} />
                    <div className="kv"><span>Dose</span><b>{doseSummary(m)}</b></div>
                    <div className="kv"><span>Duration</span><b>{dayLabel(m.days)}</b></div>
                    <div className="kv"><span>Instruction</span><b>{MEAL_INSTRUCTION[m.meal]}</b></div>
                  </article>
                ))}
              </div>
            </section>

            <div className="p-col">
              <section className="pcard">
                <SectionHead icon="leaf" title="Diet & Food" subtitle="Food-related instructions from your doctor." />
                {plan.diet.length === 0 ? (
                  <p className="sub">No diet instructions were added.</p>
                ) : (
                  <div className="two">
                    {plan.diet.map((d, i) => (
                      <article className="inner" key={i}>
                        <h3>{d.name}</h3>
                        <p className="tiny">{d.note || "Include as recommended."}</p>
                        <DoseBox morning={d.morning} noon={d.noon} night={d.night} small />
                      </article>
                    ))}
                  </div>
                )}
              </section>

              <section className="pcard">
                <SectionHead icon="flask" title="Recommended Tests" subtitle="Tests requested for clinical review" />
                {plan.tests.length === 0 ? (
                  <p className="sub">No tests were recommended.</p>
                ) : (
                  <div className="tests">
                    {plan.tests.map((t, i) => (
                      <article className="inner test-row" key={i}>
                        <div>
                          <h3>{t.name}</h3>
                          <p className="tiny">{t.note || "Follow the test instructions provided by your doctor."}</p>
                        </div>
                        <span className="pill">Recommended</span>
                      </article>
                    ))}
                  </div>
                )}
              </section>
            </div>

            <section className="pcard instr">
              <span className="tile"><Icon name="pulse" size={20} /></span>
              <div>
                <p className="eyebrow teal">Doctor's instructions</p>
                <p className="quote">{plan.notes ? `“${plan.notes}”` : "No additional instructions."}</p>
                <p className="tiny">Added by {plan.updated_by} · {longDate(plan.updated_at)}</p>
              </div>
            </section>

            <section className="pcard follow">
              <div>
                <p className="eyebrow teal">Follow-up</p>
                <p className="tiny">Recommended follow-up</p>
                <p className="fdate">{plan.follow_up_date ? dateOnly(plan.follow_up_date) : "Not scheduled"}</p>
                <p className="tiny">Return for follow-up or start a new visit if further information needs to be reported.</p>
              </div>
              <button type="button" className="pbtn primary no-print" onClick={() => navigate("/patient/start-visit")}>
                Start a Follow-up Visit <Icon name="arrow" size={16} />
              </button>
            </section>
          </div>

          <footer className="p-foot">
            <p><Icon name="shield" size={14} /> Recommendations shown here were provided by a doctor and cannot be edited by the patient.</p>
            <p>This tool collects information for a doctor; it does not provide a diagnosis.</p>
          </footer>
        </>
      )}
      <Records patient="" />
    </main>
  );
}
