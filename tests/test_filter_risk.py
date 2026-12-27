"""File type filter, existing subfolders as destinations, and risky moves."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from folderpilot.core import allow_risk, change_filename, preview, send_all
from folderpilot.execution import apply, undo
from folderpilot.history import History
from folderpilot.organization import folder_tree
from folderpilot.smart import smart_preview

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMessageBox
    from folderpilot.gui import Window
    from folderpilot.risk_gui import RiskDialog
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / 'files'
        self.root.mkdir()
        self.db = self.base / 'history.sqlite3'

    def add(self, *names, text=None):
        for name in names:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text or f'sample {name}')

    def tree(self):
        return {str(p.relative_to(self.root)) for p in self.root.rglob('*') if p.is_file()}


class FilterTests(Base):
    def test_only_the_chosen_type_is_planned_and_moved(self):
        self.add('a.pdf', 'b.jpg', 'c.txt')
        plan = preview(self.root, types=['.pdf'])
        self.assertEqual([m.source for m in plan.moves], ['a.pdf'])
        self.assertEqual(plan.filtered, 2)
        apply(plan, History(self.db))
        self.assertEqual(self.tree(), {'Documents/a.pdf', 'b.jpg', 'c.txt'})
        self.assertEqual(len(preview(self.root, types=['images']).moves), 1)
        with self.assertRaises(ValueError):
            preview(self.root, types=['nonsense'])

    def test_existing_subfolder_is_suggested_only_when_filtering(self):
        self.add('trip.jpg', 'Personal/Photos/old.jpg')
        self.assertEqual(preview(self.root).moves[0].category, 'Images')
        move = preview(self.root, types=['Images']).moves[0]
        self.assertEqual(move.category, 'Personal/Photos')
        self.assertIn('Existing subfolder', move.explanation)

    def test_two_matching_subfolders_are_not_guessed(self):
        self.add('trip.jpg', 'Personal/Photos/old.jpg', 'Work/Photos/new.jpg')
        self.assertEqual(preview(self.root, types=['Images']).moves[0].category, 'Images')

    def test_send_all_to_an_existing_subfolder_and_undo(self):
        self.add('a.pdf', 'b.pdf', 'c.jpg', 'School/2026/Math/old.pdf')
        before = self.tree()
        plan = send_all(preview(self.root, types=['.pdf']), 'School/2026/Math')
        history = History(self.db)
        batch = apply(plan, history)
        self.assertEqual(self.tree(), {'c.jpg', 'School/2026/Math/a.pdf', 'School/2026/Math/b.pdf', 'School/2026/Math/old.pdf'})
        undo(batch, history)
        self.assertEqual(self.tree(), before)

    def test_send_all_reports_a_taken_name(self):
        self.add('a.pdf', 'School/A.pdf')
        self.assertEqual(send_all(preview(self.root), 'School').moves[0].status, 'conflict')
        with self.assertRaises(ValueError):
            send_all(preview(self.root), '../outside')

    def test_folder_tree_skips_what_cannot_receive_files(self):
        self.add('A/B/x.txt', '.hidden/x.txt', 'Tool.app/x.txt', 'A/.git/x.txt')
        (self.root / 'link').symlink_to(self.base)
        self.assertEqual(folder_tree(self.root), ('A', 'A/B'))
        self.assertEqual(folder_tree(self.root, limit=1), ('A',))

    def test_smart_plan_reads_and_compares_only_that_type(self):
        self.add('a.txt', 'b.txt', 'c.md', 'd.md', text='same')
        report = smart_preview(self.root, types=['.md'])
        self.assertEqual({m.source for m in report.plan.moves}, {'c.md', 'd.md'})
        self.assertEqual([sorted(map(str, g.files)) for g in report.duplicates.groups], [['c.md', 'd.md']])

    def test_ai_sees_existing_subfolders_but_not_other_types(self):
        self.add('a.txt', 'secret.jpg', 'School/Math/old.txt')
        seen = []

        class Model:
            def check(self):
                pass

            def suggest_batch(self, context, *, images=()):
                seen.append(context)
                return {'decisions': [{'id': f['id'], 'action': 'move', 'folder': 'School/Math', 'stem': 'a',
                                       'reason': 'Existing folder'} for f in context['files']]}

        report = smart_preview(self.root, model=Model(), types=['.txt'])
        self.assertIn('School/Math', seen[0]['existing_folders_untrusted'])
        self.assertNotIn('secret.jpg', str(seen))
        self.assertEqual(report.plan.moves[0].category, 'School/Math')
        self.assertIsNotNone(report.plan.moves[0].destination_identity)


class RiskTests(Base):
    def risks(self):
        return {m.source: m.risk for m in preview(self.root).moves if m.risk}

    def test_ordinary_files_are_not_risky(self):
        self.add('notes.txt', 'photo.jpg', 'page.html', 'archive.zip', 'script.py')
        self.assertEqual(self.risks(), {})

    def test_recognized_risks(self):
        self.add('movie.crdownload', 'data.sqlite', 'letter.docx', '~$letter.docx', 'web.html', 'web_files/a.png', 'fine.txt')
        (self.root / 'shortcut').symlink_to('fine.txt')
        self.assertEqual(set(self.risks()), {'movie.crdownload', 'data.sqlite', 'letter.docx', '~$letter.docx', 'web.html', 'fine.txt'})

    def test_projects(self):
        self.add('edit.prproj', 'clip.mov', 'notes.txt')
        self.assertEqual(set(self.risks()), {'edit.prproj', 'clip.mov'})
        self.add('.git/HEAD')
        self.assertEqual(set(self.risks()), {'edit.prproj', 'clip.mov', 'notes.txt'})

    def test_system_folder(self):
        with patch('folderpilot.risk.Path.home', return_value=self.base):
            library = self.base / 'Library' / 'Fonts'
            library.mkdir(parents=True)
            (library / 'a.txt').write_text('x')
            self.assertTrue(preview(library).moves[0].held)
            cloud = self.base / 'Library' / 'CloudStorage' / 'Drive'
            cloud.mkdir(parents=True)
            (cloud / 'a.txt').write_text('x')
            self.assertFalse(preview(cloud).moves[0].held)

    def test_engine_never_moves_a_risky_file_without_permission(self):
        self.add('data.sqlite', 'notes.txt')
        history = History(self.db)
        plan = preview(self.root)
        index = next(i for i, m in enumerate(plan.moves) if m.source == 'data.sqlite')
        plan = change_filename(send_all(plan, 'Kept'), index, 'renamed.sqlite')  # edits do not grant permission
        apply(plan, history)
        self.assertEqual(self.tree(), {'data.sqlite', 'Kept/notes.txt'})
        apply(allow_risk(preview(self.root), ['data.sqlite']), history)
        self.assertEqual(self.tree(), {'Other/data.sqlite', 'Kept/notes.txt'})


@unittest.skipIf(QApplication is None, 'PySide6 not installed')
class WindowTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.add('a.pdf', 'b.pdf', 'c.jpg', 'data.sqlite', 'School/Math/old.pdf')
        self.window = Window(self.db)
        self.addCleanup(self.window.close)
        self.window.selected_root = str(self.root)
        error = patch.object(self.window, 'error', side_effect=AssertionError)
        error.start()
        self.addCleanup(error.stop)

    def pick(self, combo, value):
        index = combo.findData(value)
        self.assertGreaterEqual(index, 0)
        combo.setCurrentIndex(index)
        combo.activated.emit(index)

    def test_filter_and_send_to_existing_subfolder(self):
        self.window.organize_smart()
        self.assertFalse(self.window.send_to.isEnabled())
        self.pick(self.window.type_filter, '.pdf')
        self.assertIsNone(self.window.plan)  # an old plan never survives a new filter
        self.assertTrue(self.window.send_to.isEnabled())
        self.pick(self.window.send_to, 'School/Math')
        self.window.organize_smart()
        self.assertEqual({(m.source, m.category) for m in self.window.plan.moves},
                         {('a.pdf', 'School/Math'), ('b.pdf', 'School/Math')})
        self.assertIn('2 of other types left out', self.window.status.text())
        self.pick(self.window.type_filter, '')
        self.assertFalse(self.window.send_to.isEnabled())
        self.assertEqual(self.window.send_to.currentData(), '')

    def test_send_to_changes_an_existing_plan(self):
        self.pick(self.window.type_filter, 'Documents')
        self.window.organize_smart()
        self.pick(self.window.send_to, 'School')
        self.assertEqual({m.category for m in self.window.plan.moves}, {'School'})

    def test_choosing_the_folder_again_clears_the_filter_and_its_destination(self):
        self.window.load_choices()
        self.pick(self.window.type_filter, '.pdf')
        self.pick(self.window.send_to, 'School/Math')
        with patch('folderpilot.gui.QFileDialog.getExistingDirectory', return_value=str(self.root)):
            self.window.select_folder()
        self.assertEqual(self.window.type_filter.currentData(), '')
        self.assertEqual(self.window.send_to.currentData(), '')
        self.assertFalse(self.window.send_to.isEnabled())

    def test_ai_can_be_saved_as_off_while_instructions_are_typed(self):
        self.window.memory.save_model('local-test')
        self.window.instructions.setText('Group by project')
        self.window.ai_settings.setChecked(False)
        self.window.save_ai_choice()  # must not demand a Gemini setup
        self.assertEqual(self.window.memory.model(), '')
        self.assertIn('Gemini', self.window.smart_summary.text())

    def test_change_destination_offers_existing_subfolders(self):
        self.window.organize_smart()
        self.window.table.setCurrentCell(0, 0)
        with patch.object(QInputDialog, 'getItem', return_value=('School/Math', True)) as chooser:
            self.window.redirect_selected()
        self.assertIn('School/Math', chooser.call_args.args[3])
        self.assertEqual(self.window.plan.moves[0].category, 'School/Math')

    def test_risky_move_waits_for_the_user(self):
        self.window.organize_smart()
        self.assertFalse(self.window.review_risks.isHidden())
        self.assertIn('1 risky', self.window.status.text())

        def allow(dialog):
            self.assertEqual(dialog.allowed(), ())
            dialog.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
            return QDialog.DialogCode.Accepted

        with patch.object(RiskDialog, 'exec', allow):
            self.window.review_risky_moves()
        self.assertNotIn('risky', self.window.status.text())
        with patch('folderpilot.gui.confirm', return_value=True) as approval, patch.object(QMessageBox, 'information'):
            self.window.apply_plan()
        self.assertIn('You allowed 1 risky move', approval.call_args.args[2])
        self.assertIn('Other/data.sqlite', self.tree())

    def test_risky_file_stays_when_ignored(self):
        self.window.organize_smart()
        with patch('folderpilot.gui.confirm', return_value=True) as approval, patch.object(QMessageBox, 'information'):
            self.window.apply_plan()
        self.assertIn('1 risky file will stay in place', approval.call_args.args[2])
        self.assertIn('data.sqlite', self.tree())


if __name__ == '__main__':
    unittest.main()
