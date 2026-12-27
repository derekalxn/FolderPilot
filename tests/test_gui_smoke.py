"""Optional offscreen Qt smoke tests; native desktop review is still required."""
import os
from pathlib import Path
from hashlib import sha256
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QLabel, QInputDialog, QMessageBox
    from folderpilot.duplicate_gui import DuplicateDialog
    from folderpilot.gui import Window
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None

FAKE_KEY = 'AIzaFAKE0000000000000000000000000000000'


@unittest.skipIf(QApplication is None, 'PySide6 not installed')
class GuiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root = base / 'files'; self.root.mkdir()
        (self.root / 'notes.txt').write_text('Example title\nExample body.')
        self.window = Window(base / 'history.sqlite3')
        self.addCleanup(self.window.close)
        self.window.selected_root = str(self.root)

    def test_failed_reanalysis_clears_old_preview(self):
        self.window.organize_smart()
        self.assertTrue(self.window.execute.isEnabled())
        with patch('folderpilot.gui.smart_preview', side_effect=ValueError('Example failure')), \
             patch.object(self.window, 'error') as error:
            self.window.organize_smart()
            error.assert_called_once()
        self.assertIsNone(self.window.plan)
        self.assertIsNone(self.window.smart_report)
        self.assertFalse(self.window.execute.isEnabled())
        self.assertEqual(self.window.table.rowCount(), 0)
        self.assertTrue((self.root/'notes.txt').exists())

    def test_visual_analysis_is_explicitly_enabled(self):
        from folderpilot.smart import smart_preview

        self.assertFalse(self.window.vision_enabled.isChecked())
        self.window.ai_settings.setChecked(True)
        self.window.ai_engine.setCurrentIndex(self.window.ai_engine.findData('ollama'))
        self.window.model_name.setText('local-test')
        self.window.vision_enabled.setChecked(True)
        fallback = smart_preview(self.root)
        with patch('folderpilot.gui.Ollama') as adapter, \
             patch('folderpilot.gui.smart_preview', return_value=fallback):
            self.window.organize_smart()
        adapter.assert_called_once_with('local-test', vision=True)
        self.assertIsNotNone(self.window.plan)

    def test_apply_requires_fresh_preview(self):
        self.window.organize_smart()
        with patch('folderpilot.gui.confirm', return_value=True), \
             patch.object(QMessageBox, 'information'):
            self.window.apply_plan()
        self.assertIsNone(self.window.plan)
        self.assertFalse(self.window.execute.isEnabled())
        self.assertEqual(self.window.history.rows()[0]['state'], 'moved')

    def test_empty_state_until_a_plan_exists(self):
        self.assertIs(self.window.results.currentWidget(), self.window.empty_state)
        self.window.organize_smart()
        self.assertIs(self.window.results.currentWidget(), self.window.table)
        self.assertEqual(self.window.engine_label.text(), 'AI off · local heuristics')

    def enable_gemini(self, **options):
        from folderpilot.gemini import GeminiSettings
        from folderpilot.keystore import MemoryKeyStore
        self.window.keystore = MemoryKeyStore(FAKE_KEY)
        store = self.window.gemini_store
        store.save(GeminiSettings(True, 'gemini-test', 'names', store.consent_now(), adult_confirmed=True, **options))

    def analyze_with_mock_gemini(self):
        from folderpilot.smart import smart_preview
        fallback = smart_preview(self.root)
        with patch('folderpilot.gui.Gemini') as adapter, \
             patch('folderpilot.gui.smart_preview', return_value=fallback):
            self.window.organize_smart()
        return adapter

    def test_instructions_use_gemini_by_default(self):
        self.enable_gemini()
        self.assertFalse(self.window.ai_settings.isChecked())
        self.analyze_with_mock_gemini().assert_not_called()  # no instructions, nothing leaves the Mac
        self.window.instructions.setText('Group by project')
        self.assertIn('Google Gemini', self.window.engine_label.text())
        self.analyze_with_mock_gemini().assert_called_once_with(FAKE_KEY, 'gemini-test', scope='names')
        self.assertIn('Google Gemini', self.window.smart_summary.text())
        self.window.instructions.clear()
        self.assertIn('AI off', self.window.engine_label.text())

    def test_saved_local_model_still_wins_over_gemini(self):
        self.enable_gemini()
        self.window.memory.save_model('local-test')
        path = self.window.history.path
        self.window.close()
        self.window = Window(path)
        self.addCleanup(self.window.close)
        self.window.instructions.setText('Group by project')
        self.assertEqual(self.window.engine(), 'ollama')

    def test_instructions_open_gemini_setup_and_cancel_sends_nothing(self):
        from folderpilot.gemini_gui import GeminiDialog
        self.window.instructions.setText('Group by project')
        with patch.object(GeminiDialog, 'exec', return_value=0) as setup, \
             patch('folderpilot.gui.Gemini') as adapter, patch.object(self.window, 'error') as error:
            self.window.organize_smart()
        setup.assert_called_once()
        adapter.assert_not_called()
        error.assert_not_called()
        self.assertIsNone(self.window.plan)
        self.assertIn('Nothing was analyzed or sent', self.window.smart_summary.text())

    def test_always_use_gemini_is_a_saved_choice(self):
        self.enable_gemini()
        self.window.ai_settings.setChecked(True)
        self.assertEqual(self.window.engine(), 'gemini')
        self.window.save_ai_choice()
        self.assertTrue(self.window.gemini_store.load().always)
        path = self.window.history.path
        self.window.close()
        self.window = Window(path)
        self.addCleanup(self.window.close)
        self.assertEqual(self.window.engine(), 'gemini')

    def test_gemini_dialog_needs_consent_and_keeps_key_out_of_database(self):
        from folderpilot.gemini_gui import GeminiDialog
        from folderpilot.keystore import MemoryKeyStore
        key = 'AIzaFAKE0000000000000000000000000000000'
        keystore = MemoryKeyStore()
        dialog = GeminiDialog(self.window.history.path, self.window, keystore=keystore,
                              adapter=lambda *a, **k: self.fail('no network in this test'))
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.save.isEnabled())
        dialog.key.setText(key)
        self.assertTrue(dialog.test.isEnabled())
        self.assertFalse(dialog.save.isEnabled())
        dialog.consent.setChecked(True)
        self.assertFalse(dialog.save.isEnabled())  # 18 or older is a separate confirmation
        dialog.adult.setChecked(True)
        self.assertTrue(dialog.save.isEnabled())
        self.assertTrue(dialog.scope_names.isChecked())
        dialog.save_settings()
        self.assertTrue(dialog.saved)
        self.assertEqual(keystore.get(), key)
        settings = self.window.gemini_store.load()
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.scope, 'names')
        self.assertNotIn(key.encode(), self.window.history.path.read_bytes())

    def test_gemini_test_connection_sends_names_only(self):
        from folderpilot.gemini_gui import GeminiDialog
        from folderpilot.keystore import MemoryKeyStore
        calls = []

        class Adapter:
            def __init__(self, *args, **kwargs):
                calls.append((args, kwargs))
            def check(self):
                return True

        dialog = GeminiDialog(self.window.history.path, self.window, keystore=MemoryKeyStore(), adapter=Adapter)
        self.addCleanup(dialog.close)
        dialog.key.setText('AIzaFAKE0000000000000000000000000000000')
        dialog.scope_excerpts.setChecked(True)
        dialog.test_connection()
        self.assertEqual(calls[0][1]['scope'], 'names')
        self.assertIn('No file data was sent', dialog.feedback.text())

    def test_window_shows_the_logo(self):
        logos = [label for label in self.window.findChildren(QLabel) if not label.pixmap().isNull()]
        self.assertEqual(len(logos), 1)

    def test_logo_follows_light_and_dark(self):
        from folderpilot.theme import apply_theme
        def square():
            image = self.window.logo.pixmap().toImage()
            return image.pixelColor(image.width() // 2, image.height() // 8).name()
        try:
            apply_theme(self.app, dark=True)
            self.app.processEvents()
            self.assertEqual(square(), '#26254a')
        finally:
            apply_theme(self.app, dark=False)
            self.app.processEvents()
        self.assertEqual(square(), '#4f46e5')

    def test_text_uses_the_bundled_inter_weights(self):
        from PySide6.QtGui import QRawFont
        self.window.ensurePolished()
        title = next(label for label in self.window.findChildren(QLabel) if label.objectName() == 'title')
        for widget, style in ((title, 'ExtraBold'), (self.window.smart_button, 'SemiBold'),
                              (self.window.choose, 'Medium'), (self.window.path, 'Regular')):
            widget.ensurePolished()
            font = QRawFont.fromFont(widget.font())
            self.assertEqual((font.familyName(), font.styleName()), ('Inter', style))

    def test_theme_follows_light_and_dark(self):
        from folderpilot.theme import apply_theme, LIGHT, DARK
        try:
            self.assertIs(apply_theme(self.app, dark=True), DARK)
            self.assertIn(DARK.window, self.app.styleSheet())
        finally:
            self.assertIs(apply_theme(self.app, dark=False), LIGHT)
        self.assertEqual(self.window.smart_button.objectName(), 'primary')

    def test_duplicate_review_requires_approval_and_undo_restores_originals(self):
        keeper = self.root / 'copy.txt'
        redundant = self.root / 'copy-second.txt'
        keeper.write_bytes(b'identical synthetic copy')
        redundant.write_bytes(keeper.read_bytes())

        def snapshot():
            return {p.relative_to(self.root): sha256(p.read_bytes()).hexdigest()
                    for p in self.root.rglob('*') if p.is_file()}

        def stage_review(dialog):
            action, choice = dialog.editors[0]
            action.setCurrentIndex(action.findData('review'))
            choice.setCurrentIndex(choice.findData(keeper.name))
            dialog.apply_decisions()
            return QDialog.DialogCode.Accepted

        error = patch.object(self.window, 'error', side_effect=AssertionError)
        error.start()
        self.addCleanup(error.stop)
        before = snapshot()
        self.window.organize_smart()
        with patch.object(DuplicateDialog, 'exec', stage_review):
            self.window.review_smart_duplicates()
        self.assertEqual(snapshot(), before)
        self.assertIn('1 copy kept in place', self.window.status.text())
        self.assertIn('1 to Review Folder', self.window.status.text())
        reopened = DuplicateDialog(self.root, self.window.history, self.window,
                                   report=self.window.smart_report.duplicates,
                                   staged=self.window.duplicate_decisions)
        self.assertEqual(reopened.editors[0][1].currentData(), keeper.name)
        reopened.close()
        with patch('folderpilot.gui.confirm', return_value=False) as approval:
            self.window.apply_plan()
        approval.assert_called_once()
        self.assertEqual(snapshot(), before)
        self.assertEqual(self.window.history.rows(), [])

        with patch('folderpilot.gui.confirm', return_value=True), \
             patch.object(QMessageBox, 'information'):
            self.window.apply_plan()
        rows = self.window.history.rows()
        self.assertEqual(len({row['batch'] for row in rows}), 1)
        self.assertEqual(len(rows), 2)
        self.assertIn(Path(keeper.name), snapshot())
        self.assertNotIn(Path(redundant.name), snapshot())

        def choose_batch(_parent, _title, _label, choices, *_):
            return choices[0], True

        native_exec = QMessageBox.exec

        def click_undo(dialog):
            self.assertIn('2 eligible for Undo', dialog.text())
            self.assertEqual(dialog.defaultButton().text().replace('&', ''), 'Close')
            button = next(button for button in dialog.buttons() if button.text() == 'Undo eligible moves')
            QTimer.singleShot(0, button.click)
            return native_exec(dialog)

        with patch.object(QInputDialog, 'getItem', side_effect=choose_batch), \
             patch.object(QMessageBox, 'exec', click_undo), \
             patch.object(QMessageBox, 'information') as results:
            self.window.history_dialog()
        self.assertIn('Removed 2 empty folders created by this batch.', results.call_args.args[2])
        self.assertEqual([p for p in self.root.iterdir() if p.is_dir()], [])
        self.assertEqual(snapshot(), before)
        self.assertEqual({row['state'] for row in self.window.history.rows()}, {'undone'})


if __name__ == '__main__':
    unittest.main()
