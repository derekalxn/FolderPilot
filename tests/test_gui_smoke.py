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
    from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMessageBox
    from folderpilot.duplicate_gui import DuplicateDialog
    from folderpilot.gui import Window
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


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

    def show_gemini(self):
        """Rebuild the window as a later release with Gemini turned on."""
        flag = patch('folderpilot.gui.GEMINI_AVAILABLE', True)
        flag.start()
        self.addCleanup(flag.stop)
        selected, path = self.window.selected_root, self.window.history.path
        self.window.close()
        self.window = Window(path)
        self.addCleanup(self.window.close)
        self.window.selected_root = selected

    def test_gemini_is_hidden_and_inactive_even_if_it_was_enabled(self):
        from folderpilot.gemini import GeminiSettings
        store = self.window.gemini_store
        store.save(GeminiSettings(True, 'gemini-test', 'names', store.consent_now()))
        path = self.window.history.path
        root = self.window.selected_root
        self.window.close()
        self.window = Window(path)
        self.addCleanup(self.window.close)
        self.window.selected_root = root
        self.window.show()
        self.window.settings_button.setChecked(True)
        self.app.processEvents()
        self.assertFalse(self.window.gemini_button.isVisible())
        self.assertFalse(self.window.gemini_panel.isVisible())
        self.assertEqual(self.window.ai_engine.findData('gemini'), -1)
        self.assertFalse(self.window.ai_settings.isChecked())
        with patch('folderpilot.gui.Gemini') as adapter:
            self.window.organize_smart()
            with self.assertRaises(ValueError):
                self.window.gemini_model()
        adapter.assert_not_called()
        self.assertIsNotNone(self.window.plan)

    def test_gemini_requires_setup_before_any_request(self):
        self.show_gemini()
        self.window.ai_settings.setChecked(True)
        self.window.ai_engine.setCurrentIndex(self.window.ai_engine.findData('gemini'))
        self.assertIn('Gemini', self.window.engine_label.text())
        with patch('folderpilot.gui.Gemini') as adapter, patch.object(self.window, 'error') as error:
            self.window.organize_smart()
        adapter.assert_not_called()
        self.assertIn('Set up Gemini', str(error.call_args[0][0]))
        self.assertIsNone(self.window.plan)

    def test_gemini_uses_keychain_key_and_saved_scope(self):
        self.show_gemini()
        from folderpilot.gemini import GeminiSettings
        from folderpilot.keystore import MemoryKeyStore
        from folderpilot.smart import smart_preview
        key = 'AIzaFAKE0000000000000000000000000000000'
        self.window.keystore = MemoryKeyStore(key)
        store = self.window.gemini_store
        store.save(GeminiSettings(True, 'gemini-test', 'names', store.consent_now()))
        self.window.ai_settings.setChecked(True)
        self.window.ai_engine.setCurrentIndex(self.window.ai_engine.findData('gemini'))
        fallback = smart_preview(self.root)
        with patch('folderpilot.gui.Gemini') as adapter, \
             patch('folderpilot.gui.smart_preview', return_value=fallback):
            self.window.organize_smart()
        adapter.assert_called_once_with(key, 'gemini-test', scope='names')
        self.assertIn('Google Gemini', self.window.smart_summary.text())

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
