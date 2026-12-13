import unittest
from index_ocr import useful_ocr, redact_contact, sanitize_ocr, relevant_ocr

class OCRIndexTests(unittest.TestCase):
    def test_accepts_ui_text(self):
        self.assertTrue(useful_ocr("Edit Widget Save Changes Widget Name Bootstrap Theme Member Verified Badge"))
    def test_rejects_contact_details_and_garbled_text(self):
        self.assertFalse(useful_ocr("Call 555-123-4567 or email help@example.com for support"))
        self.assertFalse(useful_ocr("Dashboard � Save Changes Widget Name"))
        self.assertFalse(useful_ocr("Dorhboard � %% x"))

    def test_local_redaction_removes_contact_tokens_before_review(self):
        cleaned = redact_contact("Edit Widget Save Changes Widget Name Bootstrap Theme Member Verified Badge; email help@example.com; call 555-123-4567")
        self.assertNotIn("help@example.com", cleaned)
        self.assertNotIn("555-123-4567", cleaned)
        self.assertTrue(useful_ocr(cleaned))

    def test_sanitize_removes_urls_and_private_field_values(self):
        cleaned = sanitize_ocr("Edit Widget Save Changes Email: help@example.com Password: 123123 https://example.com/path")
        self.assertNotIn("help@example.com", cleaned)
        self.assertNotIn("123123", cleaned)
        self.assertNotIn("https://example.com", cleaned)
        self.assertTrue(useful_ocr(cleaned))

    def test_relevance_requires_ui_labels_and_article_anchor(self):
        self.assertTrue(relevant_ocr("Edit Widget Save Changes Widget Name", "How to edit a widget", "Edit Widget"))
        self.assertFalse(relevant_ocr("Edit Widget Save Changes Widget Name", "Unrelated article", "Introduction"))

if __name__ == "__main__": unittest.main()
