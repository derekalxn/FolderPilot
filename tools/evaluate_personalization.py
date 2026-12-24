"""Compare two explicit user profiles on identical synthetic files, without moving them."""
import argparse
import hashlib
from pathlib import Path
import sys
import tempfile
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from folderpilot.smart import Ollama, smart_preview
from folderpilot.memory import MemoryStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', required=True, help='Installed local Ollama model; disable cloud first')
    args = parser.parse_args()
    fixtures = {'Nautilus notes.txt':'Nautilus robotics project\nRobot design notes.',
                'Nautilus pitch.md':'Nautilus robotics project presentation\nSponsors and outreach.',
                'Nautilus tasks.csv':'project,task\nNautilus,build robot',
                'Invoice details.txt':'December invoice\nSubtotal and amount due.'}
    with tempfile.TemporaryDirectory(prefix='folderpilot-personal-eval-') as tmp:
        root = Path(tmp)/'files'; root.mkdir()
        for name, text in fixtures.items(): (root/name).write_text(text)
        def snapshot(): return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir()}
        original = snapshot(); start = time.monotonic()
        model = Ollama(args.model)
        memory = MemoryStore(Path(tmp)/'memory.sqlite3')
        profiles = [('Project profile', 'Put all Nautilus files in Projects/Nautilus regardless of extension. Put invoices in Finances/Invoices. Preserve filenames.',
                     ['Projects/Nautilus']*3+['Finances/Invoices']),
                    ('Format profile', 'Group strictly by extension: txt goes in Text, md in Markdown, csv in Tables. Preserve filenames.',
                     ['Text','Markdown','Tables','Text'])]
        checks = []
        for title, note, expected in profiles:
            memory.save(None, note)
            try:
                report = smart_preview(root, model=model, personal_context=MemoryStore(memory.db.path).context(root))
                moves = {m.source:m for m in report.plan.moves}
                passed = (all(n in moves and moves[n].category==d and moves[n].name==n and moves[n].status=='ready'
                              for n,d in zip(fixtures,expected)) and report.ai_suggestions==len(fixtures))
                print(f'{"PASS" if passed else "FAIL"}: {title}')
                for n in fixtures:
                    m = moves.get(n)
                    print(f'  {n} -> {m.category}/{m.name} [{m.status}]' if m else f'  {n} -> missing decision')
            except Exception as exc:
                passed = False
                print(f'FAIL: {title} ({type(exc).__name__}: {exc})')
            checks.append(passed)
        intact = snapshot()==original; checks.append(intact)
        print(f'{"PASS" if intact else "FAIL"}: file integrity')
        print(f'{sum(checks)}/{len(checks)} checks; {time.monotonic()-start:.1f}s. Synthetic data only.')
        return 0 if all(checks) else 1

if __name__=='__main__': raise SystemExit(main())
