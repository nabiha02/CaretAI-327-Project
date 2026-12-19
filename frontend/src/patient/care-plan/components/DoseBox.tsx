import { Fragment } from "react";
import { doseLabel } from "../types";

interface Props {
  morning: number;
  noon: number;
  night: number;
  small?: boolean;
}

export default function DoseBox({ morning, noon, night, small }: Props) {
  const slots = [
    ["Morning", morning],
    ["Noon", noon],
    ["Night", night],
  ] as const;
  return (
    <div className={small ? "dosebox small" : "dosebox"} role="group"
      aria-label={`Morning ${doseLabel(morning)}, noon ${doseLabel(noon)}, night ${doseLabel(night)}`}>
      {slots.map(([label, value], i) => (
        <Fragment key={label}>
          {i > 0 && <span className="plus" aria-hidden="true">+</span>}
          <div className="dose">
            <b>{doseLabel(value)}</b>
            <span>{label}</span>
          </div>
        </Fragment>
      ))}
    </div>
  );
}
