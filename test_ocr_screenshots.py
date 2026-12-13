import json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import ocr_screenshots

class OCRTests(unittest.TestCase):
    def test_tesseract_stdin_output(self):
        class Result:
            returncode=0; stdout=b"Visible label\n"; stderr=b""
        with patch("ocr_screenshots.subprocess.run", return_value=Result()) as run:
            self.assertEqual(ocr_screenshots.run_tesseract(b"bytes", "tesseract"), "Visible label")
            self.assertEqual(run.call_args.kwargs["input"], b"bytes")
    def test_state_save_is_resumable(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"state.json"
            ocr_screenshots.save_state({"results":{"u":{"ocr_text":"x"}},"failures":{},"unreadable":{}}, path)
            self.assertEqual(json.loads(path.read_text())["results"]["u"]["ocr_text"], "x")

    def test_failed_replace_preserves_last_checkpoint_and_retries(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            path.write_text('{"results":{"old":true}}\n', encoding="utf-8")
            real_replace = os.replace
            calls = []

            def flaky_replace(source, destination):
                calls.append((Path(source), Path(destination)))
                if len(calls) < 3:
                    error = PermissionError(5, "access denied")
                    error.winerror = 5
                    raise error
                return real_replace(source, destination)

            with patch("ocr_screenshots.os.replace", side_effect=flaky_replace), patch("ocr_screenshots.time.sleep"):
                ocr_screenshots.save_state({"results": {"new": True}}, path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["results"], {"new": True})
            self.assertEqual(len(calls), 3)
            self.assertTrue(all(source.parent == path.parent for source, _ in calls))

    def test_non_transient_replace_failure_preserves_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            original = '{"results":{"old":true}}\n'
            path.write_text(original, encoding="utf-8")
            error = OSError("disk failure")
            with patch("ocr_screenshots.os.replace", side_effect=error):
                with self.assertRaisesRegex(RuntimeError, "Could not save checkpoint"):
                    ocr_screenshots.save_state({"results": {"new": True}}, path)
            self.assertEqual(path.read_text(encoding="utf-8"), original)

if __name__ == '__main__': unittest.main()
