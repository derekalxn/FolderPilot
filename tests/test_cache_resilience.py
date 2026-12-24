import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from folderpilot.analysis_cache import AnalysisCache
from folderpilot.core import signature
from folderpilot.visual import visual_input


class CacheResilienceTests(unittest.TestCase):
    def test_missing_revision_rebuilds_cache_without_touching_history(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = AnalysisCache(Path(folder) / 'history.sqlite3')
            old = cache.revision()
            cache.put('old', {'answer': 'old'}, revision=old)
            with cache.db.connect() as db:
                db.execute('DELETE FROM ai_cache_state')
                db.execute("INSERT INTO operations (batch, root, root_identity, source, category, name, "
                           "fingerprint, state) VALUES ('batch', '/example', '[]', 'original', 'destination', "
                           "'name', '[]', 'pending')")
            recovered = cache.revision()
            self.assertNotEqual(old, recovered)
            self.assertIsNone(cache.get('old', revision=recovered))
            cache.put('old', {'answer': 'late'}, revision=old)
            self.assertIsNone(cache.get('old', revision=recovered))
            cache.put('new', {'answer': 'new'}, revision=recovered)
            self.assertEqual(cache.get('new', revision=recovered), {'answer': 'new'})
            self.assertEqual(cache.db.rows()[0]['source'], 'original')

    def test_visual_previews_recheck_bytes_and_stay_in_memory(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / 'files'
            root.mkdir()
            file = root / 'picture.png'
            file.write_bytes(b'original')
            before = file.stat()
            cache = AnalysisCache(base / 'history.sqlite3')

            with patch('folderpilot.visual._jpeg', side_effect=lambda data, ext: data) as encode:
                original = visual_input(root, file.name, signature(before), has_text=False, cache=cache)
                self.assertEqual(visual_input(root, file.name, signature(before), has_text=False, cache=cache), original)
                self.assertEqual(encode.call_count, 1)
                file.write_bytes(b'updating')
                os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
                self.assertEqual(signature(file.stat()), signature(before))
                updated = visual_input(root, file.name, signature(before), has_text=False, cache=cache)
                self.assertNotEqual(updated, original)
                self.assertEqual(encode.call_count, 2)
                cache.clear()
                self.assertEqual(visual_input(root, file.name, signature(before), has_text=False, cache=cache), updated)
                self.assertEqual(encode.call_count, 3)

            self.assertNotIn(updated[1].encode('ascii'), cache.db.path.read_bytes())
