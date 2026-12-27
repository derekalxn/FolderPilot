"""Gemini adapter and key storage with mocks only. No network, no real key."""
import json
import sqlite3
from pathlib import Path
import subprocess
import tempfile
import unittest

from folderpilot.duplicates import ScanCancelled
from folderpilot.gemini import (Gemini, GeminiError, GeminiSettings, GeminiSettingsStore,
                                minimize, validate_model, DEFAULT_MODEL)
from folderpilot.keystore import MacKeychain, MemoryKeyStore, KeyStoreUnavailable, validate_api_key
from folderpilot.smart import smart_preview

FAKE_KEY = 'AIzaFAKE0000000000000000000000000000000'


class FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self.body = (payload if isinstance(payload, str) else json.dumps(payload)).encode()

    def read(self, limit):
        return self.body[:limit]


class FakeConnection:
    """Records requests and replays canned responses in order."""
    def __init__(self, responses, log):
        self.responses, self.log, self.sock = responses, log, None

    def request(self, method, path, body, headers):
        self.log.append((method, path, json.loads(body) if body else None, headers))

    def getresponse(self):
        return self.responses.pop(0)

    def close(self):
        pass


def adapter(responses, **kwargs):
    log = []
    model = Gemini(FAKE_KEY, connect=lambda: FakeConnection(responses, log), **kwargs)
    return model, log


def candidate_reply(payload):
    return FakeResponse(200, {'candidates': [{'finishReason': 'STOP',
                                              'content': {'parts': [{'text': json.dumps(payload)}]}}]})


class KeyTests(unittest.TestCase):
    def test_key_format(self):
        self.assertEqual(validate_api_key('  ' + FAKE_KEY + '\n'), FAKE_KEY)
        self.assertEqual(validate_api_key('AQ.Fake_key-' + '0' * 80), 'AQ.Fake_key-' + '0' * 80)
        for bad in ('', 'short', FAKE_KEY + ' x', FAKE_KEY + '"', FAKE_KEY + ';rm', 12):
            with self.assertRaises(ValueError):
                validate_api_key(bad)

    def test_memory_store(self):
        store = MemoryKeyStore()
        self.assertIsNone(store.get())
        store.set(FAKE_KEY)
        self.assertEqual(store.get(), FAKE_KEY)
        store.delete()
        self.assertIsNone(store.get())
        self.assertFalse(store.persistent)

    def test_keychain_never_puts_key_in_arguments(self):
        calls, saved = [], {}

        def run(args, input=None, **kwargs):
            calls.append((args, input))
            if args[1] == '-i':
                saved['key'] = input.split(' -w ')[1].strip()
                return subprocess.CompletedProcess(args, 0, '', '')
            if args[1] == 'find-generic-password':
                return subprocess.CompletedProcess(args, 0, saved.get('key', '') + '\n', '')
            return subprocess.CompletedProcess(args, 0, '', '')

        keychain = MacKeychain(run=run)
        keychain.set(FAKE_KEY)
        self.assertEqual(keychain.get(), FAKE_KEY)
        self.assertTrue(all(FAKE_KEY not in ' '.join(args) for args, _ in calls))
        self.assertIn('-U', calls[0][1])

    def test_keychain_missing_and_failure(self):
        missing = MacKeychain(run=lambda args, **k: subprocess.CompletedProcess(args, 44, '', ''))
        self.assertIsNone(missing.get())
        missing.delete()
        broken = MacKeychain(run=lambda args, **k: subprocess.CompletedProcess(args, 1, '', 'error'))
        with self.assertRaises(KeyStoreUnavailable):
            broken.get()
        with self.assertRaises(KeyStoreUnavailable):
            broken.set(FAKE_KEY)


class SettingsTests(unittest.TestCase):
    def test_defaults_and_consent(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = GeminiSettingsStore(Path(tmp) / 'db.sqlite3')
            self.assertFalse(store.load().enabled)
            self.assertEqual(store.load().scope, 'names')
            with self.assertRaises(ValueError):
                GeminiSettings(enabled=True)
            with self.assertRaises(ValueError):
                GeminiSettings(True, consented_at=store.consent_now())  # age not confirmed
            store.save(GeminiSettings(True, DEFAULT_MODEL, 'excerpts', store.consent_now(), adult_confirmed=True))
            loaded = store.load()
            self.assertTrue(loaded.enabled)
            self.assertEqual(loaded.scope, 'excerpts')
            text = (Path(tmp) / 'db.sqlite3').read_bytes()
            self.assertNotIn(FAKE_KEY.encode(), text)

    def test_consent_from_before_the_age_check_is_not_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'db.sqlite3'
            db = sqlite3.connect(path)
            db.execute('''CREATE TABLE gemini_setup (id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL,
                model TEXT NOT NULL, scope TEXT NOT NULL, consented_at TEXT NOT NULL)''')
            db.execute("INSERT INTO gemini_setup VALUES (1,1,?,'names','2026-12-20')", (DEFAULT_MODEL,))
            db.commit()
            db.close()
            self.assertFalse(GeminiSettingsStore(path).load().enabled)

    def test_model_names(self):
        self.assertEqual(validate_model('models/gemini-3.8-flash'), 'gemini-3.8-flash')
        for bad in ('', 'gpt-5', 'gemini/../x', 'gemini 3', 'https://x'):
            with self.assertRaises(ValueError):
                validate_model(bad)


class AdapterTests(unittest.TestCase):
    def test_repr_hides_key(self):
        model, _ = adapter([])
        self.assertNotIn(FAKE_KEY, repr(model))

    def test_check_sends_no_file_data(self):
        model, log = adapter([FakeResponse(200, {'name': 'models/x', 'version': '001',
                                                 'supportedGenerationMethods': ['generateContent']})])
        model.check()
        method, path, body, headers = log[0]
        self.assertEqual((method, body), ('GET', None))
        self.assertTrue(path.endswith(DEFAULT_MODEL))
        self.assertEqual(headers['x-goog-api-key'], FAKE_KEY)
        self.assertNotIn(FAKE_KEY, path)
        self.assertEqual(model.cache_identity[0], 'gemini')

    def test_errors_are_friendly_and_redacted(self):
        cases = ((400, {'error': {'status': 'INVALID_ARGUMENT', 'message': 'API_KEY_INVALID'}}, 'rejected the API key'),
                 (403, {'error': {'status': 'PERMISSION_DENIED'}}, 'rejected the API key'),
                 (404, {'error': {'status': 'NOT_FOUND'}}, 'not available'),
                 (429, {'error': {'status': 'RESOURCE_EXHAUSTED'}}, 'usage limit'),
                 (503, {'error': {'status': 'UNAVAILABLE'}}, 'temporarily unavailable'))
        for status, body, text in cases:
            model, _ = adapter([FakeResponse(status, body)])
            with self.assertRaises(GeminiError) as ctx:
                model.check()
            self.assertIn(text, str(ctx.exception))
            self.assertNotIn(FAKE_KEY, str(ctx.exception))

    def test_network_failure(self):
        class Offline(FakeConnection):
            def request(self, *a):
                raise OSError('offline')
        model = Gemini(FAKE_KEY, connect=lambda: Offline([], []))
        with self.assertRaises(GeminiError) as ctx:
            model.check()
        self.assertIn('internet', str(ctx.exception))

    def test_names_only_strips_contents(self):
        context = {'files': [{'id': 'f1', 'filename_untrusted': 'a.txt', 'excerpt_untrusted': 'secret body'}],
                   'user_instructions': 'group'}
        decisions = {'decisions': [{'id': 'f1', 'action': 'keep', 'folder': '', 'stem': '', 'reason': 'ok'}]}
        model, log = adapter([candidate_reply(decisions)])
        self.assertEqual(model.suggest_batch(context), decisions)
        sent = log[0][2]
        self.assertNotIn('secret body', json.dumps(sent))
        self.assertIn('a.txt', json.dumps(sent))
        self.assertEqual(sent['generationConfig']['temperature'], 0)
        self.assertIn('responseJsonSchema', sent['generationConfig'])
        self.assertEqual(context['files'][0]['excerpt_untrusted'], 'secret body')  # caller's data untouched
        self.assertEqual(minimize({'evidence': 'x'}, 'excerpts'), {'evidence': 'x'})
        self.assertEqual(minimize({'files': [{'evidence': 'x'}]}, 'names'), {'files': [{'evidence': ''}]})

    def test_excerpts_only_with_opt_in(self):
        context = {'files': [{'id': 'f1', 'excerpt_untrusted': 'body'}]}
        model, log = adapter([candidate_reply({'decisions': []})], scope='excerpts')
        model.suggest_batch(context)
        self.assertIn('body', json.dumps(log[0][2]))

    def test_images_never_sent(self):
        model, log = adapter([])
        with self.assertRaises(GeminiError):
            model.suggest_batch({}, images=['abc'])
        self.assertEqual(log, [])

    def test_schema_fallback_and_parse_errors(self):
        model, log = adapter([FakeResponse(400, {'error': {'status': 'INVALID_ARGUMENT', 'message': 'Unknown name responseJsonSchema'}}),
                              candidate_reply({'decisions': []})])
        self.assertEqual(model.suggest_batch({'files': []}), {'decisions': []})
        self.assertNotIn('responseJsonSchema', log[1][2]['generationConfig'])
        for body, error in (({'candidates': [{'finishReason': 'MAX_TOKENS', 'content': {'parts': []}}]}, ValueError),
                            ({'candidates': [{'content': {'parts': [{'text': 'not json'}]}}]}, ValueError),
                            ({'promptFeedback': {'blockReason': 'SAFETY'}}, GeminiError),
                            ({'candidates': []}, ValueError)):
            model, _ = adapter([FakeResponse(200, body)])
            with self.assertRaises(error):
                model.suggest_batch({'files': []})

    def test_cancel_before_request(self):
        model, log = adapter([])
        model.cancel()
        with self.assertRaises(ScanCancelled):
            model.check()
        self.assertEqual(log, [])


class PlannerIntegrationTests(unittest.TestCase):
    """The Gemini adapter plugs into the existing planner; proposals are still validated."""

    def test_unsafe_proposal_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'notes.txt').write_text('Lecture on algebra')
            check = FakeResponse(200, {'supportedGenerationMethods': ['generateContent']})

            def reply(folder):
                class Planner(FakeConnection):
                    def request(self, method, path, body, headers):
                        super().request(method, path, body, headers)
                        if body:
                            sent = json.loads(json.loads(body)['contents'][0]['parts'][0]['text'])
                            ident = sent['files'][0]['id']
                            self.responses.append(candidate_reply({'decisions': [{
                                'id': ident, 'action': 'move', 'folder': folder, 'stem': 'algebra notes',
                                'reason': 'Lecture notes'}]}))
                return Planner

            log = []
            safe = Gemini(FAKE_KEY, connect=lambda: reply('School/Math')([check] if not log else [], log))
            report = smart_preview(root, model=safe)
            move = report.plan.moves[0]
            self.assertEqual(move.category, 'School/Math')
            self.assertNotIn('Lecture on algebra', json.dumps([entry[2] for entry in log]))
            self.assertTrue((root / 'notes.txt').exists())

            log = []
            unsafe = Gemini(FAKE_KEY, connect=lambda: reply('../outside')([check] if not log else [], log))
            report = smart_preview(root, model=unsafe)
            self.assertNotEqual(report.plan.moves[0].category, '../outside')
            self.assertTrue(report.warnings)


if __name__ == '__main__':
    unittest.main()
