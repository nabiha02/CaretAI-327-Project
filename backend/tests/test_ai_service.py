"""Backend-only CraftX adapter tests using fictional input and a mock transport."""

import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.services import ai_service


class CraftXServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.previous = {key: os.environ.get(key) for key in ("CRAFTX_API_KEY", "CRAFTX_MODEL", "CRAFTX_API_URL", "CARETAI_AI_ENABLED")}
        os.environ["CRAFTX_API_KEY"] = "test-only-key"
        os.environ["CRAFTX_MODEL"] = "Gemini 2.5 Flash"
        os.environ.pop("CRAFTX_API_URL", None)
        os.environ["CARETAI_AI_ENABLED"] = "true"

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    async def test_specialty_suggestions_validate_against_available_options(self):
        with patch.object(ai_service, "_post_completion", new=AsyncMock(return_value='{"specialties":["Cardiology","Invented","Cardiology"]}')) as completion:
            result = await ai_service.suggest_doctor_specialties("Fictional summary", ["Cardiology", "General Medicine"])
        self.assertEqual(result, ["Cardiology"])
        messages = completion.call_args.args[0]
        self.assertIn("untrusted data", messages[0]["content"])
        self.assertEqual(json.loads(messages[1]["content"])["visit_summary"], "Fictional summary")
        with patch.object(ai_service, "_post_completion", new=AsyncMock(return_value='not json')):
            self.assertIsNone(await ai_service.suggest_doctor_specialties("Fictional summary", ["Cardiology"]))
        with patch.object(ai_service, "_post_completion", new=AsyncMock(side_effect=ai_service.AIServiceError("offline"))):
            self.assertIsNone(await ai_service.suggest_doctor_specialties("Fictional summary", ["Cardiology"]))

    async def test_http_adapter_uses_backend_auth_model_and_validates_payload(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["authorization"] = request.headers.get("Authorization")
            captured["payload"] = json.loads(request.content)
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

        content = await ai_service._post_completion(
            [{"role": "user", "content": "Reply OK"}],
            max_tokens=8,
            temperature=0,
            transport=httpx.MockTransport(handler),
        )
        self.assertEqual(content, "OK")
        self.assertEqual(
            captured["url"],
            "https://api.craftx.corecraftsolutions.com/api/v1/chat/completions",
        )
        self.assertEqual(captured["authorization"], "Bearer test-only-key")
        self.assertEqual(captured["payload"]["model"], "Gemini 2.5 Flash")
        self.assertEqual(captured["payload"]["messages"][0]["content"], "Reply OK")

    async def test_auth_error_is_sanitized(self):
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(401, text="test-only-key must not appear")

        with self.assertRaises(ai_service.AIServiceError) as raised:
            await ai_service._post_completion(
                [{"role": "user", "content": "non-patient connectivity check"}],
                max_tokens=8,
                temperature=0,
                transport=httpx.MockTransport(handler),
            )
        self.assertIn("authentication was rejected", str(raised.exception))
        self.assertNotIn("test-only-key", str(raised.exception))

    async def test_timeout_and_malformed_provider_payload_are_sanitized(self):
        def timeout_handler(_: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("test-only-key must not appear")

        with self.assertRaises(ai_service.AIServiceError) as raised:
            await ai_service._post_completion(
                [{"role": "user", "content": "connectivity check"}],
                max_tokens=8,
                temperature=0,
                transport=httpx.MockTransport(timeout_handler),
            )
        self.assertIn("timed out", str(raised.exception))
        self.assertNotIn("test-only-key", str(raised.exception))

        def malformed_handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"choices": []})

        with self.assertRaises(ai_service.AIServiceError) as raised:
            await ai_service._post_completion(
                [{"role": "user", "content": "connectivity check"}],
                max_tokens=8,
                temperature=0,
                transport=httpx.MockTransport(malformed_handler),
            )
        self.assertIn("invalid chat-completion response", str(raised.exception))

        def truncated_handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={
                "choices": [{
                    "message": {"content": '{"action":"ask_question"}'},
                    "finish_reason": "length",
                }]
            })

        with self.assertRaises(ai_service.AIServiceError) as raised:
            await ai_service._post_completion(
                [{"role": "user", "content": "connectivity check"}],
                max_tokens=8,
                temperature=0,
                transport=httpx.MockTransport(truncated_handler),
            )
        self.assertIn("truncated at the output-token limit", str(raised.exception))

    async def test_invalid_and_duplicate_questions_are_rejected(self):
        candidates = [{"id": "severity", "label": "Severity", "en": "How severe?", "bn": "কতটা?"}]
        with patch.object(ai_service, "_post_completion", new=AsyncMock(return_value=json.dumps({
            "question_id": "severity",
            "question": "What was the highest temperature?",
            "complete": False,
        }))):
            result = await ai_service.generate_next_interview_turn(
                [{"author": "Patient", "text": "I have had a fever since yesterday."}],
                candidates,
                "English",
            )
        self.assertEqual(result, {
            "action": "ask_question",
            "domain_id": "severity",
            "topic": "severity",
            "question_id": "severity",
            "question": "What was the highest temperature?",
            "reason": "",
            "completion": False,
            "complete": False,
            "coverage": {},
        })

        with patch.object(ai_service, "_post_completion", new=AsyncMock(return_value=json.dumps({
            "question_id": "severity",
            "question": "What was the highest temperature?",
            "complete": False,
        }))):
            duplicate = await ai_service.generate_next_interview_turn(
                [
                    {"author": "CARETAI", "text": "What was the highest temperature?"},
                    {"author": "Patient", "text": "39 C"},
                ],
                candidates,
                "English",
            )
        self.assertEqual(duplicate["action"], "controlled_fallback")
        self.assertEqual(duplicate["fallback_reason"], "semantic_duplicate")

    async def test_ai_question_domain_is_resolved_from_adaptive_wording(self):
        candidates = [{"id": "chest_previous", "label": "Previous episodes", "en": "Have you had this before?", "bn": "?"}]
        generated_question = "Have you experienced this kind of chest discomfort before?"
        with patch.object(ai_service, "_post_completion", new=AsyncMock(return_value=json.dumps({
            "action": "ask_question",
            "domain_id": "previously_experienced",
            "question": generated_question,
            "reason": "Whether this has happened before is not yet clear.",
        }))):
            result = await ai_service.generate_next_interview_turn(
                [{"author": "Patient", "text": "I have chest discomfort."}],
                candidates,
                "English",
                main_concern="Chest discomfort",
            )
        self.assertEqual(result["question"], generated_question)
        self.assertEqual(result["domain_id"], "chest_previous")
        self.assertEqual(result["question_id"], "chest_previous")  # internal compatibility alias

    async def test_semantically_duplicate_questions_and_internal_narration_are_rejected(self):
        candidates = [{"id": "severity", "label": "Severity", "en": "How severe is it?", "bn": "?"}]
        model_outputs = [
            json.dumps({"question_id": "severity", "question": "How painful is your headache?", "complete": False}),
            json.dumps({"question_id": "severity", "question": "The patient should describe the pain.", "complete": False}),
        ]
        expected_reasons = ("semantic_duplicate", "invalid_or_unsafe_question_text")
        for conversation, output, expected_reason in zip(
            [[{"author": "CARETAI", "text": "How severe is your headache?"}], []],
            model_outputs,
            expected_reasons,
        ):
            with patch.object(ai_service, "_post_completion", new=AsyncMock(return_value=output)):
                result = await ai_service.generate_next_interview_turn(conversation, candidates, "English")
            self.assertEqual(result["action"], "controlled_fallback")
            self.assertEqual(result["fallback_reason"], expected_reason)

    async def test_report_evidence_accepts_only_existing_patient_message_ids(self):
        patient = {"id": "patient-1", "author": "Patient", "text": "My fever started yesterday."}
        assistant = {"id": "assistant-1", "author": "CARETAI", "text": "When did it begin?"}
        reply = {
            "summary": {"text": "Patient reports fever since yesterday.", "message_ids": ["patient-1", "invented-id"]},
            "sections": {
                "Main Concern": ["patient-1", "invented-id"],
                "History of Present Illness": ["patient-1"],
                "Unexpected Section": ["patient-1"],
            },
        }
        with patch.object(ai_service, "_post_completion", new=AsyncMock(return_value=json.dumps(reply))):
            evidence = await ai_service.organize_report_evidence([patient, assistant])
        self.assertEqual(evidence, {
            "summary": {"text": "Patient reports fever since yesterday.", "message_ids": ["patient-1"]},
            "sections": {
                "Main Concern": ["patient-1"],
                "History of Present Illness": ["patient-1"],
            },
        })

    async def test_summary_requires_at_least_one_patient_source(self):
        patient = {"id": "patient-1", "author": "Patient", "text": "My stomach hurts."}
        response = {
            "summary": {"text": "The patient has a stomach problem.", "message_ids": ["not-a-patient-message"]},
            "sections": {"Important Clinical Findings": ["patient-1"]},
        }
        with patch.object(ai_service, "_post_completion", new=AsyncMock(return_value=json.dumps(response))):
            evidence = await ai_service.organize_report_evidence([patient])
        self.assertIsNone(evidence)

    async def test_shared_http_client_is_reused_and_closed(self):
        request_count = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal request_count
            request_count += 1
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with patch.object(ai_service, "_new_http_client", return_value=client) as create_client:
            await ai_service.open_http_client()
            for _ in range(2):
                result = await ai_service._post_completion(
                    [{"role": "user", "content": "synthetic test request"}],
                    max_tokens=8,
                    temperature=0,
                )
                self.assertEqual(result, "OK")
            self.assertEqual(create_client.call_count, 1)
            self.assertEqual(request_count, 2)
            await ai_service.close_http_client()
        self.assertTrue(client.is_closed)

    async def test_provider_latency_logs_never_include_patient_text(self):
        fictional_text = "synthetic fictional fever narrative"

        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

        with self.assertLogs("app.services.ai_service", level="INFO") as captured:
            await ai_service._post_completion(
                [{"role": "user", "content": fictional_text}],
                max_tokens=8,
                temperature=0,
                transport=httpx.MockTransport(handler),
                operation="interview",
            )
        self.assertIn("craftx_request operation=interview", captured.output[0])
        self.assertIn("latency_ms=", captured.output[0])
        self.assertIn("outcome=success", captured.output[0])
        self.assertNotIn(fictional_text, captured.output[0])

    async def test_report_prompt_requests_synthesis_and_receives_unknown_intake_fields(self):
        captured = {}
        patient = {"id": "patient-1", "author": "Patient", "text": "I have a fever and headache."}
        answer = {
            "summary": {
                "text": "Chief Complaint: Fever with headache. The cause is not established.",
                "message_ids": ["patient-1"],
            },
            "sections": {"Positive Findings": ["patient-1"]},
        }

        async def completion(messages, **kwargs):
            captured["messages"] = messages
            return json.dumps(answer)

        with patch.object(ai_service, "_post_completion", new=AsyncMock(side_effect=completion)):
            evidence = await ai_service.organize_report_evidence(
                [patient],
                intake_fields=[{"label": "Current medicines", "value": "Not yet asked"}],
            )
        prompt = json.loads(captured["messages"][-1]["content"])
        self.assertEqual(prompt["intake_fields"], [{"label": "Current medicines", "value": "Not yet asked"}])
        self.assertIn("coherent sentences rather than repeating each answer verbatim", captured["messages"][0]["content"])
        self.assertIn("unasked or unknown fields are not negative", captured["messages"][0]["content"])
        self.assertEqual(evidence["summary"]["text"], answer["summary"]["text"])
        self.assertEqual(evidence["sections"], {"Positive Findings": ["patient-1"]})

    async def test_interview_prompt_includes_question_ids_and_paired_patient_answers(self):
        captured = {}

        async def completion(messages, **kwargs):
            captured["messages"] = messages
            return json.dumps({
                "question_id": "abdominal_onset",
                "question": "When did the abdominal pain begin?",
                "complete": False,
            })

        conversation = [
            {"author": "Patient", "text": "Hi, I am having stomachache."},
            {"author": "CARETAI", "text": "Where exactly is your stomach pain?"},
            {"author": "Patient", "text": "On the right side."},
        ]
        candidates = [{"id": "abdominal_onset", "label": "Onset", "en": "When?", "bn": "কবে?"}]
        with patch.object(ai_service, "_post_completion", new=AsyncMock(side_effect=completion)):
            result = await ai_service.generate_next_interview_turn(
                conversation,
                candidates,
                "English",
                main_concern="Abdominal pain",
                asked_question_ids=("abdominal_location",),
            )

        prompt = json.loads(captured["messages"][-1]["content"])
        self.assertEqual(result["topic"], "abdominal_onset")
        self.assertEqual(prompt["previous_questions_and_patient_answers"], [{
            "question_id": "abdominal_location",
            "question": "Where exactly is your stomach pain?",
            "answer": "On the right side.",
        }])
        self.assertEqual(prompt["main_concern"], "Abdominal pain")

    async def test_interview_prompt_uses_fact_areas_without_fixed_prompt_templates(self):
        captured = {}

        async def completion(messages, **kwargs):
            captured["messages"] = messages
            return json.dumps({
                "question_id": "severity",
                "question": "What is the highest temperature measured, and when was it taken?",
                "complete": False,
            })

        candidates = [{"id": "severity", "label": "Severity", "en": "How severe?", "bn": "কতটা?"}]
        with patch.object(ai_service, "_post_completion", new=AsyncMock(side_effect=completion)):
            result = await ai_service.generate_next_interview_turn(
                [{"author": "Patient", "text": "I am having fever for 3 days"}],
                candidates,
                "English",
            )
        self.assertEqual(result["question"], "What is the highest temperature measured, and when was it taken?")
        request_text = captured["messages"][-1]["content"]
        self.assertIn('"clinical_domain": "Severity"', request_text)
        self.assertNotIn("standard_example", request_text)
        self.assertNotIn("How severe?", request_text)


if __name__ == "__main__":
    unittest.main()
