import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import evaluation_runner


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode('utf-8')

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, _limit):
        return self.payload


class EvaluationRunnerOfflineTests(unittest.TestCase):
    def test_matrix_is_gemini_and_nvidia_openrouter_and_44_calls(self):
        self.assertEqual(
            evaluation_runner.MODEL_MATRIX,
            (
                ('gemini', 'gemini-3.1-flash-lite-preview'),
                ('openrouter', 'nvidia/nemotron-3.5-lightning:free'),
            ),
        )
        self.assertEqual(evaluation_runner.EXPECTED_CALL_COUNT, 44)
        self.assertEqual({provider for provider, _ in evaluation_runner.MODEL_MATRIX}, {'gemini', 'openrouter'})
        models = {model for _, model in evaluation_runner.MODEL_MATRIX}
        self.assertEqual(len(models), 2)
        self.assertTrue(all('groq' not in model.lower() and 'qwen' not in model.lower() for model in models))

    def test_openrouter_body_pins_exact_model_and_shared_instruction(self):
        with patch.dict(os.environ, {'OPENROUTER_API_KEY': 'offline-test-key'}, clear=False):
            url, headers, body = evaluation_runner._request_body(
                'openrouter', evaluation_runner.MODEL_MATRIX[1][1], 'public question', [])
        self.assertEqual(url, evaluation_runner.OPENROUTER_URL)
        self.assertEqual(body['model'], 'nvidia/nemotron-3.5-lightning:free')
        self.assertEqual(body['messages'][0]['content'], evaluation_runner.ANSWER_INSTRUCTION)
        self.assertNotIn('fallback', json.dumps(body).lower())
        self.assertNotIn('groq', json.dumps(body).lower())

    def test_openrouter_rejects_a_different_reported_model(self):
        payload = {'model': 'some-other-model', 'choices': [{'message': {'content': '{"status":"needs_expert","answer":"x","source_ids":[]}'}}], 'usage': {}}
        with patch.dict(os.environ, {'OPENROUTER_API_KEY': 'offline-test-key'}, clear=False), patch('evaluation_runner.urlopen', return_value=FakeResponse(payload)):
            with self.assertRaisesRegex(RuntimeError, 'different model'):
                evaluation_runner._call_model('openrouter', 'nvidia/nemotron-3.5-lightning:free', 'q', [], require_exact_model=True)

    def test_run_requires_authorization_before_importing_app_or_calling_network(self):
        with tempfile.TemporaryDirectory() as folder:
            old_packet, old_auth = evaluation_runner.PACKET, evaluation_runner.AUTH
            try:
                evaluation_runner.PACKET = Path(folder) / 'packet.json'
                evaluation_runner.AUTH = Path(folder) / 'missing-auth.json'
                evaluation_runner.PACKET.write_text(json.dumps([]), encoding='utf-8')
                with patch.dict('os.environ', {'GEMINI_API_KEY': 'offline-test-key', 'OPENROUTER_API_KEY': 'offline-test-key'}, clear=False), self.assertRaises(SystemExit) as raised:
                    evaluation_runner.run()
                self.assertIn('missing evaluation_authorization.json', str(raised.exception))
            finally:
                evaluation_runner.PACKET, evaluation_runner.AUTH = old_packet, old_auth

    def test_current_packet_has_no_obvious_email_or_phone_tokens(self):
        cases = json.loads(Path('evaluation_packet.json').read_text(encoding='utf-8'))
        evaluation_runner.validate_public_packet(cases)


if __name__ == '__main__':
    unittest.main()
