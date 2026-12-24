import io
import unittest
from unittest.mock import patch
from folderpilot.ai_setup import (
    Hardware, OLLAMA_APP, PROFILES, local_models, open_macos_app, pull_model,
    recommend, test_model as verify_model,
)
from folderpilot.smart import Ollama
from folderpilot.duplicates import ScanCancelled

try:
    from folderpilot.ai_setup_gui import SetupWorker
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    SetupWorker = None

class SetupTests(unittest.TestCase):
    def test_recommend_balanced(self):
        self.assertEqual(recommend(Hardware(16,20,'arm64','/tmp')), PROFILES[1])
    def test_recommend_low_or_unknown_ram(self):
        for ram in (8,None): self.assertEqual(recommend(Hardware(ram,20,'arm64','/tmp')), PROFILES[0])
    def test_advanced_not_automatic(self):
        self.assertEqual(recommend(Hardware(64,100,'arm64','/tmp')), PROFILES[1])
    def test_local_models_excludes_remote(self):
        reply = {'models': [
            {'name': 'qwen3.5:4b'}, {'name': 'qwen3.5:4b'}, {'name': 'custom model'},
            {'name': 'x', 'remote_host': 'example'}, {'name': 'y-cloud'},
            {'name': 'z', 'remote_model': 'z'}, 'unexpected',
        ]}
        with patch.object(Ollama, '_request', return_value=reply):
            self.assertEqual(local_models(),('qwen3.5:4b',))

    def test_invalid_model_list(self):
        with patch.object(Ollama, '_request', return_value=['unexpected']):
            with self.assertRaisesRegex(ValueError, 'Unexpected Ollama model list'):
                local_models()

    def test_open_target_is_standard_macos_bundle(self):
        with patch('folderpilot.ai_setup.macos_app_installed', return_value=True), \
             patch('folderpilot.ai_setup.subprocess.run') as run:
            open_macos_app()
            run.assert_called_once_with(['/usr/bin/open', '-a', str(OLLAMA_APP)],
                                        check=True, timeout=5, capture_output=True)

    def test_open_missing_runtime_does_not_execute(self):
        with patch('folderpilot.ai_setup.macos_app_installed', return_value=False), \
             patch('folderpilot.ai_setup.subprocess.run') as run:
            with self.assertRaisesRegex(RuntimeError, 'Install Ollama in Applications'):
                open_macos_app()
            run.assert_not_called()
    def test_no_unapproved_download(self):
        with patch('folderpilot.ai_setup.http.client.HTTPConnection') as conn:
            for name, confirmed in [('qwen3.5:4b',False),('other',True)]:
                with self.assertRaises(ValueError): pull_model(name,confirmed=confirmed)
            conn.assert_not_called()
    @patch('folderpilot.ai_setup.hardware', return_value=Hardware(16,20,'arm64','/tmp'))
    def test_pull(self, _hardware):
        with patch('folderpilot.ai_setup.http.client.HTTPConnection') as conn:
            r=conn.return_value.getresponse.return_value; r.status=200
            r.readline.side_effect=io.BytesIO(b'{"status":"pulling","total":10,"completed":5}\n{"status":"success"}\n').readline
            progress=[]; pull_model('qwen3.5:4b',confirmed=True,progress=lambda s,p:progress.append((s,p)))
            self.assertEqual(progress,[('pulling',50),('success',-1)])
            conn.assert_called_once_with('127.0.0.1',11434,timeout=30)
            conn.return_value.close.assert_called_once()
    @patch('folderpilot.ai_setup.hardware', return_value=Hardware(16,20,'arm64','/tmp'))
    def test_incomplete_download(self, _hardware):
        with patch('folderpilot.ai_setup.http.client.HTTPConnection') as conn:
            r=conn.return_value.getresponse.return_value; r.status=200; r.readline.return_value=b''
            with self.assertRaises(RuntimeError): pull_model('qwen3.5:4b',confirmed=True)
            conn.return_value.close.assert_called_once()
    def test_cancel_before_network(self):
        with patch('folderpilot.ai_setup.http.client.HTTPConnection') as conn:
            with self.assertRaises(ScanCancelled): pull_model('qwen3.5:4b',confirmed=True,cancelled=lambda:True)
            conn.assert_not_called()
    def test_low_disk_stops_before_network(self):
        with patch('folderpilot.ai_setup.hardware', return_value=Hardware(16, 5, 'arm64', '/tmp')), \
             patch('folderpilot.ai_setup.http.client.HTTPConnection') as conn:
            with self.assertRaisesRegex(RuntimeError, 'Free at least 6 GB'):
                pull_model('qwen3.5:4b', confirmed=True)
            conn.assert_not_called()

    @patch('folderpilot.ai_setup.hardware', return_value=Hardware(16,20,'arm64','/tmp'))
    def test_timeout_closes_connection_with_clear_retry_message(self, _hardware):
        with patch('folderpilot.ai_setup.http.client.HTTPConnection') as conn:
            conn.return_value.getresponse.side_effect = TimeoutError
            with self.assertRaisesRegex(RuntimeError, 'Refresh and retry to resume'):
                pull_model('qwen3.5:4b', confirmed=True)
            conn.return_value.close.assert_called_once()
    def test_synthetic_check(self):
        reply={'decisions':[{'id':'1','action':'move','folder':'School/Math','stem':'sample','reason':'Instruction'}]}
        with patch.object(Ollama,'check'), patch.object(Ollama,'suggest_batch',return_value=reply):
            self.assertTrue(verify_model('qwen3.5:4b'))
            reply['decisions'][0]['folder']='Wrong'
            with self.assertRaises(ValueError): verify_model('qwen3.5:4b')
    def test_thinking_disabled_for_qwen(self):
        with patch.object(Ollama,'_request',return_value={'response':'{}'}) as req:
            Ollama('qwen3.5:4b').suggest_batch({})
            self.assertIs(req.call_args.args[2]['think'],False)
    def test_offline_runtime_message(self):
        with patch.object(Ollama,'_request',side_effect=ConnectionRefusedError):
            with self.assertRaisesRegex(RuntimeError,'Cannot reach local Ollama'): local_models()
    @patch('folderpilot.ai_setup.hardware', return_value=Hardware(16,20,'arm64','/tmp'))
    def test_download_error(self, _hardware):
        with patch('folderpilot.ai_setup.http.client.HTTPConnection') as conn:
            r=conn.return_value.getresponse.return_value; r.status=200; r.readline.return_value=b'{"error":"failed"}\n'
            with self.assertRaises(RuntimeError): pull_model('qwen3.5:4b',confirmed=True)
            conn.return_value.close.assert_called_once()


@unittest.skipIf(SetupWorker is None, 'PySide6 not installed')
class SetupWorkerTests(unittest.TestCase):
    @patch('folderpilot.ai_setup_gui.test_model')
    @patch('folderpilot.ai_setup_gui.pull_model')
    @patch('folderpilot.ai_setup_gui.local_models', return_value=('qwen3.5:4b',))
    def test_refresh_only_lists_models(self, _local, pull, verify):
        worker = SetupWorker()
        worker.run()
        self.assertTrue(worker.success)
        self.assertEqual(worker.models, ('qwen3.5:4b',))
        pull.assert_not_called()
        verify.assert_not_called()

    @patch('folderpilot.ai_setup_gui.test_model')
    @patch('folderpilot.ai_setup_gui.pull_model')
    @patch('folderpilot.ai_setup_gui.local_models', return_value=('qwen3.5:4b',))
    def test_only_explicit_update_pulls_installed_model(self, _local, pull, verify):
        worker = SetupWorker(model='qwen3.5:4b', download_mode='missing')
        worker.run()
        self.assertTrue(worker.success)
        pull.assert_not_called()
        worker = SetupWorker(model='qwen3.5:4b', download_mode='update')
        worker.run()
        self.assertTrue(worker.success)
        self.assertTrue(pull.call_args.kwargs['confirmed'])
        self.assertEqual(verify.call_count, 2)

    @patch('folderpilot.ai_setup_gui.test_model')
    @patch('folderpilot.ai_setup_gui.pull_model')
    @patch('folderpilot.ai_setup_gui.local_models', return_value=())
    def test_missing_model_requires_download_consent(self, _local, pull, verify):
        worker = SetupWorker(model='qwen3.5:4b')
        worker.run()
        self.assertFalse(worker.success)
        self.assertIn('authorize a download', worker.error)
        pull.assert_not_called()
        verify.assert_not_called()

    @patch('folderpilot.ai_setup_gui.open_macos_app')
    @patch('folderpilot.ai_setup_gui.local_models',
           side_effect=[RuntimeError('Offline'), ('qwen3.5:4b',)])
    def test_reconnect_launches_only_on_request(self, local, launch):
        worker = SetupWorker(launch=True)
        with patch.object(worker.cancelled, 'wait', return_value=False):
            worker.run()
        self.assertTrue(worker.success)
        launch.assert_called_once_with()
        self.assertEqual(local.call_count, 2)
