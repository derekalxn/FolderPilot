"""Keep corrupt visual input outside model image payloads."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from folderpilot.smart import smart_preview


class VisualModel:
    vision_requested = True
    supports_vision = True

    def __init__(self):
        self.images = []

    def check(self):
        pass

    def suggest_batch(self, context, *, images=()):
        self.images.extend(images)
        return {'decisions': [
            {'id': item['id'], 'action': 'keep', 'folder': '', 'stem': '',
             'reason': 'Fixture has an uncertain category'} for item in context['files']
        ]}


class VisualGuardTests(unittest.TestCase):
    def test_invalid_image_and_pdf_procure_no_model_image_and_remain_intact(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            originals = {'corrupt.png': b'invalid PNG', 'pretend.pdf': b'invalid PDF'}
            for name, data in originals.items():
                (folder / name).write_bytes(data)
            model = VisualModel()
            result = smart_preview(folder, model=model)
            self.assertEqual(model.images, [])
            self.assertEqual(result.ai_suggestions, len(originals))
            for name, data in originals.items():
                self.assertEqual((folder / name).read_bytes(), data)
                self.assertTrue(any(name in warning and 'visual preview unavailable' in warning
                                    for warning in result.warnings))

    def test_pdf_with_extractable_text_never_prepares_a_thumbnail(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'manual.pdf').write_bytes(b'synthetic PDF stand-in')
            model = VisualModel()
            with patch('folderpilot.smart.read_excerpt', return_value='Available text layer'), \
                 patch('folderpilot.visual.visual_input') as render:
                smart_preview(folder, model=model)
            render.assert_not_called()
            self.assertEqual(model.images, [])
