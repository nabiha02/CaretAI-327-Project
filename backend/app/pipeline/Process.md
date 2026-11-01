# Local adaptive chat pipeline

The FastAPI intake persists interview state in the existing SQLite store. It does not call Supabase. Complaint-aware domains guide each turn, but neither a fixed question sequence nor a target question count controls the interview. Completion depends on complaint-specific core coverage, known facts, unknown answers, and the deterministic safety screen.

- `intake_state.py` persists answered count, asked question IDs, covered fact IDs, completion, and safety stop across requests.
- `question_selection.py` uses the question bank as a clinical reference and deterministic fallback; valid AI-generated questions remain primary. Covered facts and prior IDs are skipped, with semantic-history validation preventing paraphrased repeats.
- `fact_extraction.py` links an answer only to the current prompt. Explicit unknowns remain visible but do not count as covered facts. Before asking, it skips only a small whitelist of explicit phrases (such as “for a few days” or “no known allergies”); uncertain wording is not treated as fact. It does not infer unrelated facts from free text.
- `safety_checks.py` recognizes a small set of urgent phrases. If detected, it gives emergency guidance, stops routine prompts immediately, and saves a doctor-review draft. It is not clinical triage.
- `question_deduplication.py` associates persisted question IDs with original question text and patient answers, then checks clinical domains rather than relying on literal keyword overlap.
- `clinical_facts.py` extracts Main Concern from the initial patient statement and renders the full eleven-section summary while distinguishing positive, negative, uncertain, and unknown information.
- `draft_generation.py` keeps the transcript, exact answers, unknowns, and unasked details visible for clinician review.
- `orchestration.py` coordinates the modules and persists state in SQLite without changing existing visit/API field names.

The SQLite upgrade adds only local `visits` columns for asked IDs, covered facts, and the safety-stop flag; existing rows receive safe defaults. The existing `/conversations` endpoints use this pipeline. Run backend regression tests from `backend/` with `python -m unittest discover -s tests`.

## CraftX-assisted intake

`services/ai_service.py` is a backend-only, asynchronous OpenAI-compatible CraftX adapter. It reads `CRAFTX_API_KEY` and optional `CRAFTX_MODEL` / `CRAFTX_API_URL` from the backend environment; defaults are model `Gemini 2.5 Flash` and endpoint `https://api.craftx.corecraftsolutions.com/api/v1/chat/completions`, as shown in the signed-in CraftX Integration Guide. Keys and patient text are never logged or sent by the browser. `services/ai_intake.py` gives the model the Main Concern, extracted facts, domain coverage, and paired prior questions/answers, and accepts only an eligible complaint-specific question that passes semantic duplicate checks. Completion is gated by clinical coverage, not an answer-count threshold. If the key, provider, or response is unavailable or invalid, the deterministic adaptive fallback continues the interview.

The deterministic safety screen runs before every model interview call and remains authoritative. AI report organization is limited to selecting IDs of existing patient/caregiver messages; the backend renders exact stored wording, retains unknowns and the complete transcript, and ignores any model-authored clinical claims. Drafts remain subject to patient confirmation and doctor review. Local automated API tests disable outbound AI calls; adapter behavior is tested with fictional fixtures and mocked HTTP responses. Use fictional conversations only until CraftX privacy and retention controls are independently verified.
