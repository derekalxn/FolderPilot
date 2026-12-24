import http.client
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import unittest
from unittest.mock import patch

from folderpilot.duplicates import ScanCancelled
from folderpilot.smart import Ollama


class OllamaTransportTests(unittest.TestCase):
    def test_cancel_interrupts_a_stalled_response(self):
        waiting = Event()
        stopped = Event()

        def response():
            waiting.set()
            if not stopped.wait(4):
                raise AssertionError('Cancellation did not interrupt response')
            raise http.client.RemoteDisconnected()

        with patch('folderpilot.smart.http.client.HTTPConnection') as factory:
            transport = factory.return_value
            transport.sock.shutdown.side_effect = lambda how: stopped.set()
            transport.getresponse.side_effect = response
            model = Ollama('local-test')
            with ThreadPoolExecutor(max_workers=1) as pool:
                request = pool.submit(model.suggest_batch, {})
                self.assertTrue(waiting.wait(2))
                model.cancel()
                with self.assertRaises(ScanCancelled):
                    request.result(timeout=2)
            transport.sock.shutdown.assert_called_once()
            transport.close.assert_called_once()

    def test_cancelled_model_does_not_connect_again(self):
        model = Ollama('local-test')
        model.cancel()
        with patch('folderpilot.smart.http.client.HTTPConnection') as factory, self.assertRaises(ScanCancelled):
            model.check()
        factory.return_value.connect.assert_not_called()
