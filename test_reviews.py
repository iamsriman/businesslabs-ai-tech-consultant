import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient
import app
import knowledge
import reviews


class FakeEncoder:
    def encode(self, texts, **kwargs):
        return np.array([[1.0, 0.0] for _ in texts], dtype=np.float32)


class ReviewTests(unittest.TestCase):
    def test_pending_draft_excluded_approved_retrievable_after_restart(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(reviews, 'DB', Path(directory) / 'reviews.sqlite3'), patch.object(knowledge, 'DB', Path(directory) / 'index.sqlite3'), patch.object(knowledge, 'embedding_model', return_value=FakeEncoder()), patch.object(knowledge, 'SentenceTransformer', return_value=FakeEncoder()), patch.dict(os.environ, {'REVIEW_TOKEN': 'test-token'}):
            with closing(sqlite3.connect(knowledge.DB)) as db, db:
                db.execute('CREATE TABLE metadata (key TEXT PRIMARY KEY,value TEXT)')
                db.execute('INSERT INTO metadata VALUES (?,?)', ('model', knowledge.MODEL))
                db.execute('CREATE TABLE passages (id TEXT PRIMARY KEY,document TEXT,vector BLOB)')
                doc = {'id': 'base', 'title': 'Base', 'url': 'https://example.test/base', 'section': 'Other', 'text': 'unrelated'}
                db.execute('INSERT INTO passages VALUES (?,?,?)', ('base', json.dumps(doc), np.array([0,1], dtype=np.float32).tobytes()))
            client = TestClient(app.app)
            ticket = reviews.create('How do I enable a special setting?')
            headers = {'X-Review-Token': 'test-token'}
            self.assertEqual(client.post(f'/tickets/{ticket}/approve', headers=headers).status_code, 409)
            payload = {'answer': 'Open Special Setting and select Enable.', 'source_title': 'Expert guide', 'source_url': 'https://example.test/guide', 'reviewer': 'Reviewer A'}
            self.assertEqual(client.put(f'/tickets/{ticket}/draft', headers=headers, json=payload).status_code, 200)
            self.assertFalse(any(d.get('kind') == 'expert_answer' for d in knowledge.Index().docs))
            self.assertEqual(client.post(f'/tickets/{ticket}/approve', headers=headers).status_code, 200)
            result = knowledge.Index().search('How can I turn on the special setting?')
            self.assertEqual(result[0]['ticket_id'], ticket)
            self.assertEqual(result[0]['reviewer'], 'Reviewer A')
            self.assertEqual(client.put(f'/tickets/{ticket}/draft', headers=headers, json=payload).status_code, 409)
            self.assertEqual(client.get('/tickets').status_code, 403)

    def test_unsupported_lookup_creates_durable_ticket(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(reviews, 'DB', Path(directory) / 'reviews.sqlite3'), patch('app.index') as index:
            index.return_value.search.return_value = []
            result = TestClient(app.app).post('/lookup', json={'question': 'How does this unsupported thing work?'}).json()
            self.assertEqual(result['status'], 'needs_expert')
            self.assertEqual(reviews.listing()[0]['id'], result['ticket_id'])


if __name__ == '__main__':
    unittest.main()
