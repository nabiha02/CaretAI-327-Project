import type { CareMedication } from "./api";

/** Display only doctor-entered values; older plans may not have structured fields. */
export default function MedicationDetails({ medication }: { medication: CareMedication }) {
  const { dose_size, dose_unit, morning, noon, night, instructions } = medication;
  const hasTiming = morning !== undefined && morning !== "" && noon !== undefined && noon !== "" && night !== undefined && night !== "";
  return <>
    {dose_size && dose_unit && <p><strong>Dose size:</strong> {dose_size} {dose_unit}</p>}
    {hasTiming && <p><strong>Quantities (morning / noon / night):</strong> {morning} + {noon} + {night}</p>}
    <p><strong>Instructions:</strong> {instructions || "No instructions entered."}</p>
  </>;
}
