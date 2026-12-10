"""Business-relevant controls; no network or API keys required."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from src.llm import ProviderError, validate_advice
from src.workflow import ROOT, ValidationError, render_reports, run_workflow, write_results


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.request = json.loads((ROOT / "examples/customer_request.json").read_text(encoding="utf-8"))
        self.catalog = json.loads((ROOT / "data/catalog.json").read_text(encoding="utf-8"))

    def test_base_case_arithmetic_and_approval(self):
        state = run_workflow(self.request, self.catalog)
        finance = state["stages"]["finance"]
        self.assertEqual(finance["subtotal_krw"], 8300000)
        self.assertEqual(finance["total_krw"], 8300000)
        self.assertEqual(finance["contribution_krw"], 2600000)
        self.assertEqual(state["status"], "ready_for_human_review")
        self.assertEqual(state["human_approval"], "pending")
        self.assertFalse(state["llm_called"])
        self.assertFalse(state["external_send"])

    def test_quantity_change_propagates(self):
        self.request["quantity"] = 20
        state = run_workflow(self.request, self.catalog)
        self.assertEqual(state["stages"]["finance"]["subtotal_krw"], 13600000)
        self.assertFalse(state["stages"]["finance"]["within_budget"])
        self.assertEqual(state["status"], "needs_revision")
        self.assertEqual(state["stages"]["proposal"]["quote_subtotal_krw"], 13600000)

    def test_missing_budget_blocks_quote(self):
        del self.request["budget_krw"]
        state = run_workflow(self.request, self.catalog)
        self.assertEqual(state["status"], "needs_information")
        self.assertIn("budget_krw", state["stages"]["intake"]["missing_fields"])
        self.assertNotIn("subtotal_krw", state["stages"]["finance"])

    def test_indoor_request_is_not_sold_gnss_solution(self):
        self.request["environment"] = "indoor"
        state = run_workflow(self.request, self.catalog)
        self.assertEqual(state["stages"]["technical"]["status"], "blocked")
        self.assertEqual(state["status"], "needs_revision")

    def test_mixed_environment_adds_imu(self):
        self.request["environment"] = "mixed"
        state = run_workflow(self.request, self.catalog)
        self.assertIn("DEMO-IMU", [item["product_id"] for item in state["stages"]["technical"]["items"]])
        self.assertEqual(state["stages"]["finance"]["subtotal_krw"], 9800000)

    def test_incompatible_interface_blocks(self):
        self.request.update(environment="mixed", interface="USB")
        state = run_workflow(self.request, self.catalog)
        self.assertEqual(state["stages"]["technical"]["status"], "blocked")

    def test_bad_quantity_rejected(self):
        for invalid in (0, -1, True, 1.5, "10"):
            with self.subTest(invalid=invalid):
                self.request["quantity"] = invalid
                with self.assertRaises(ValidationError):
                    run_workflow(self.request, self.catalog)

    def test_whitespace_identity_is_missing(self):
        self.request.update(customer="   ", project=" \t ")
        state = run_workflow(self.request, self.catalog)
        self.assertEqual(state["status"], "needs_information")
        self.assertEqual(state["stages"]["intake"]["missing_fields"], ["customer", "project"])

    def test_repeatable_and_does_not_mutate_input(self):
        before = deepcopy(self.request)
        self.assertEqual(run_workflow(self.request, self.catalog), run_workflow(self.request, self.catalog))
        self.assertEqual(self.request, before)

    def test_markdown_and_json_outputs(self):
        state = run_workflow(self.request, self.catalog)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            write_results(state, output)
            self.assertEqual(len(list(output.glob("*.md"))), 6)
            self.assertEqual(json.loads((output / "workflow.json").read_text(encoding="utf-8")), state)
            self.assertIn("pending", (output / "05_review.md").read_text(encoding="utf-8"))

    def test_live_mode_handoffs_with_fake_provider(self):
        class FakeProvider:
            def __init__(self):
                self.contexts = []
            def advise(self, role, instructions, context):
                self.contexts.append(context)
                return {"summary": "검토 의견", "findings": [], "questions": [], "source_refs": context["allowed_source_refs"][:1]}
        provider = FakeProvider()
        state = run_workflow(self.request, self.catalog, "openai", provider)
        self.assertEqual(len(provider.contexts), 5)
        self.assertEqual(state["llm_call_count"], 5)
        self.assertIn("ai_advice", provider.contexts[1]["previous_stages"]["intake"])
        self.assertEqual(state["stages"]["finance"]["subtotal_krw"], 8300000)
        self.assertEqual(state["human_approval"], "pending")

    def test_blocked_input_stops_ai_calls(self):
        class FailIfCalled:
            def advise(self, *args):
                raise AssertionError("누락된 입력에 AI를 호출하면 안 됩니다.")
        del self.request["budget_krw"]
        state = run_workflow(self.request, self.catalog, "openai", FailIfCalled())
        self.assertFalse(state["llm_called"])
        self.assertEqual(state["llm_call_count"], 0)
        self.assertTrue(all(stage["ai_status"] == "skipped" for stage in state["stages"].values()))
        self.assertEqual(state["status"], "needs_information")

    def test_technical_block_stops_downstream_ai_calls(self):
        class CountingProvider:
            def __init__(self):
                self.roles = []
            def advise(self, role, instructions, context):
                self.roles.append(role)
                return {"summary": "확인 의견", "findings": [], "questions": [], "source_refs": []}
        self.request["environment"] = "indoor"
        provider = CountingProvider()
        state = run_workflow(self.request, self.catalog, "openai", provider)
        self.assertEqual(provider.roles, ["intake"])
        self.assertEqual(state["llm_call_count"], 1)
        self.assertTrue(state["llm_called"])
        self.assertEqual(state["stages"]["technical"]["ai_status"], "skipped")
        self.assertEqual(state["stages"]["review"]["ai_status"], "skipped")

    def test_fabricated_evidence_is_rejected(self):
        class BadProvider:
            def advise(self, *args):
                return {"summary": "의견", "findings": [], "questions": [], "source_refs": ["invented.source"]}
        with self.assertRaises(ProviderError):
            run_workflow(self.request, self.catalog, "openai", BadProvider())

    def test_bad_ai_contract_rejected(self):
        with self.assertRaises(ProviderError):
            validate_advice({"summary": "가상 승인", "approved": True})


if __name__ == "__main__":
    unittest.main()
