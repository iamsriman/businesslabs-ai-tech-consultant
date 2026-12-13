import unittest
from urllib.error import HTTPError
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import app
from knowledge import passages, stable_id


class LookupTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.doc = {"id": "one", "title": "Example", "url": "https://example.test/article", "section": "Setup", "text": "Select Protect Page."}

    @patch("reviews.create", return_value=1)
    @patch("app.answer_model")
    @patch("app.index")
    def test_cites_only_retrieved_documents(self, index, model, create):
        index.return_value.search.return_value = [self.doc]
        model.return_value = {"status": "answered", "answer": "Select Protect Page.", "source_ids": ["one"]}
        response = self.client.post("/lookup", json={"question": "Where is Protect Page?"})
        self.assertEqual(response.json()["sources"][0]["url"], "https://example.test/article")
        model.return_value["source_ids"] = ["invented"]
        self.assertEqual(self.client.post("/lookup", json={"question": "Where is Protect Page?"}).json()["status"], "needs_expert")

    @patch("reviews.create", return_value=1)
    @patch("app.answer_model")
    @patch("app.index")
    def test_no_evidence_does_not_call_model(self, index, model, create):
        index.return_value.search.return_value = []
        result = self.client.post("/lookup", json={"question": "Unrelated question"}).json()
        self.assertEqual(result["status"], "needs_expert")
        self.assertEqual(result["sources"], [])
        model.assert_not_called()

    @patch("reviews.create", return_value=2)
    @patch("app.answer_model", side_effect=HTTPError("https://provider.invalid", 403, "forbidden", {}, None))
    @patch("app.index")
    def test_provider_failure_is_distinct_from_missing_evidence(self, index, model, create):
        index.return_value.search.return_value = [self.doc]
        with self.assertLogs("app", level="ERROR") as logs:
            result = self.client.post("/lookup", json={"question": "Where is Protect Page?"}).json()
        self.assertEqual(result["status"], "needs_expert")
        self.assertEqual(result["ticket_id"], 2)
        self.assertTrue(any("provider failure" in line and "HTTPError" in line and "status=403" in line for line in logs.output))

    @patch("reviews.create", return_value=3)
    @patch("app.answer_model", side_effect=RuntimeError("Answer model is not configured"))
    @patch("app.index")
    def test_model_configuration_failure_is_logged_separately(self, index, model, create):
        index.return_value.search.return_value = [self.doc]
        with self.assertLogs("app", level="ERROR") as logs:
            result = self.client.post("/lookup", json={"question": "Where is Protect Page?"}).json()
        self.assertEqual(result["status"], "needs_expert")
        self.assertTrue(any("model configuration failure" in line for line in logs.output))

    def test_sections_preserve_short_list_and_stable_ids(self):
        chunks = passages("<p>Setup:</p><ol><li>One</li><li>Two</li></ol>")
        self.assertEqual(len(chunks), 1)
        self.assertIn("One", chunks[0])
        self.assertIn("Two", chunks[0])
        self.assertEqual(stable_id("article", "heading", chunks[0]), stable_id("article", "heading", chunks[0]))


if __name__ == "__main__":
    unittest.main()
