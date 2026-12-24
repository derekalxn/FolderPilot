from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from folderpilot.core import change_destination, preview
from folderpilot.execution import apply, undo
from folderpilot.history import History
from folderpilot.learning import LearningStore, ProjectPattern
from folderpilot.rules import RuleStore
from folderpilot.smart import smart_preview


class ProjectLearningTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.root = base / 'fixtures'
        self.root.mkdir()
        self.history = History(base / 'history.sqlite3')
        self.store = LearningStore(self.history.path)
        self.store.set_enabled('learning', True)

    def record(self, placements):
        for name in placements:
            (self.root / name).write_text(name)
        plan = preview(self.root)
        for index, move in enumerate(plan.moves):
            plan = change_destination(plan, index, placements[move.source])
        batch = apply(plan, self.history)
        self.store.record(plan, batch)
        return batch

    def test_approved_project_pattern_routes_new_related_formats(self):
        target = 'Projects/Moss Studio'
        self.record({'Moss Studio agenda.txt': target, 'Moss_Studio-brief.md': target,
                     'moss studio budget.csv': target})
        pattern, = self.store.suggestions(self.root)
        self.assertIsInstance(pattern, ProjectPattern)
        self.assertEqual((pattern.count, pattern.formats), (3, 3))
        self.assertEqual(RuleStore(self.history.path).list(), ())
        for name in ('Moss Studio schedule.pdf', 'Moss Studios invoices.pdf', 'Another initiative.csv'):
            (self.root / name).write_text('Synthetic')
        ordinary = {m.source: m.category for m in smart_preview(self.root).plan.moves}
        ruled = {m.source: m.category for m in smart_preview(self.root, rules=(pattern.rule(self.root),)).plan.moves}
        self.assertNotEqual(ordinary['Moss Studio schedule.pdf'], target)
        self.assertEqual(ruled['Moss Studio schedule.pdf'], target)
        self.assertEqual(ruled['Moss Studios invoices.pdf'], ordinary['Moss Studios invoices.pdf'])
        self.assertEqual(ruled['Another initiative.csv'], ordinary['Another initiative.csv'])

    def test_conflicting_correction_suppresses_project_then_undo_restores_evidence(self):
        target = 'Proyectos/Mirador'
        batch = self.record({'Mirador outline.txt': target, 'Mirador tasks.csv': target,
                             'Mirador update.md': target})
        conflict = self.record({'Mirador invoice.txt': 'Finanzas'})
        self.assertFalse(self.store.suggestions(self.root))
        undo(conflict, self.history)
        pattern, = self.store.suggestions(self.root)
        self.assertEqual(pattern.destination, target)
        undo(batch, self.history)
        self.assertFalse(self.store.suggestions(self.root))
