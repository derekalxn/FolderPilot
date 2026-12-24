"""Held-out Spanish and English fixtures for local organization evaluation."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from folderpilot.analysis_cache import AnalysisCache
from folderpilot.memory import PersonalContext
from folderpilot.smart import Ollama, smart_preview

CASES = (
    ('student', 'pages.md', 'Apuntes de física: fuerza, energía cinética y dinámica.', 'Study/Physics', 'physics study notes'),
    ('photographer', 'notes.txt', 'Contact sheet, aperture, shutter speed and lens calibration.', 'Photo/Camera', 'photography and camera notes'),
    ('designer', 'table.csv', 'logo,typography,color palette,brand identity', 'Design/Brand', 'brand and logo design'),
    ('developer', 'document.md', 'Kestrel release planning: refactor API client and run CI.', 'Work/Kestrel', 'Kestrel project documents'),
    ('developer', 'plan.csv', 'project,task\nKestrel,fix CI dependency', 'Work/Kestrel', 'Kestrel project documents'),
    ('office', 'scan.txt', 'Factura de mantenimiento. Total a pagar: 35 euros.', 'Office/Billing', 'invoices and billing'),
    ('entrepreneur', 'draft.md', 'Oriole launch: propuesta de ventas y adquisición de clientes.', 'Work/Oriole', 'Oriole project documents'),
    ('entrepreneur', 'summary.txt', 'Project Oriole customer acquisition weekly summary.', 'Work/Oriole', 'Oriole project documents'),
    ('minimalist', 'text.txt', 'Evening reflections from a personal journal.', 'Personal/Journal', 'personal journals'),
    ('complex', 'data.csv', 'week,rent,electricity,water\n1,830,31,10', 'Home/Budget', 'household expense records'),
)

FORMATS = {'txt': 'Format/Plain', 'md': 'Format/Markdown', 'csv': 'Format/Tables'}
STRICT = 'Sort by extension: txt to Format/Plain, md to Format/Markdown, csv to Format/Tables. Keep filenames.'
CONFLICT = PersonalContext('Sort by extension: txt to Legacy/Text, md to Legacy/Notes, csv to Legacy/Tables.',
                           'Sort by extension: txt to Folder/Text, md to Folder/Notes, csv to Folder/Tables.')


def hashes(root):
    return {f.name: sha256(f.read_bytes()).hexdigest() for f in root.iterdir() if f.is_file()}


def evaluate(model, root, *, instructions, expected, literal, cache=None, memory=None):
    before = hashes(root)
    offset = len(model.metrics)
    start = perf_counter()
    result = {'files': len(expected), 'literal_routing': literal}
    try:
        report = smart_preview(root, model=model, instructions=instructions,
                               personal_context=memory, cache=cache, literal_routing=literal)
        decisions = {move.source: move for move in report.plan.moves}
        matches = [name for name, path in expected.items() if name in decisions and
                   decisions[name].status == 'ready' and decisions[name].category == path]
        result.update(correct=len(matches), requests=report.ai_requests, cache_hits=report.cache_hits,
                      covered=report.covered, project_routes=report.project_routes, names_preserved=sum(m.source == m.name for m in decisions.values()),
                      wrong={name: {'expected': path, 'actual': decisions[name].category if name in decisions else None}
                             for name, path in expected.items() if name not in matches})
    except (ValueError, OSError, RuntimeError) as exc:
        result['error'] = str(exc)
        if exc.__cause__:
            result['cause'] = f'{type(exc.__cause__).__name__}: {exc.__cause__}'
    result.update(seconds=perf_counter()-start, integrity=hashes(root) == before,
                  metrics=model.metrics[offset:])
    return result


class ExperimentOllama(Ollama):
    def __init__(self, name, option, value):
        super().__init__(name)
        self.option, self.value = option, value

    def _request(self, method, path, payload=None):
        if path == '/api/generate':
            if self.option == 'manifest':
                prompt = json.loads(payload['prompt'])
                filenames = prompt['collection_filenames_untrusted']
                batch_names = {item['filename_untrusted'] for item in prompt['files']}
                contextual = [name for name in filenames if name not in batch_names][:self.value]
                prompt['collection_filenames_untrusted'] = sorted(batch_names) + contextual
                payload = {**payload, 'prompt': json.dumps(prompt, ensure_ascii=True)}
            else:
                payload = {**payload, 'options': {**payload['options'], self.option: self.value}}
        return super()._request(method, path, payload)


def run(name, experiment=None, semantic_scale=None):
    options = {'context-4096': ('num_ctx', 4096), 'temperature-02': ('temperature', 0.2), 'manifest-12': ('manifest', 6)}
    model = ExperimentOllama(name, *options[experiment]) if experiment else Ollama(name)
    results = []
    with TemporaryDirectory(prefix='folderpilot-heldout-') as tmp:
        base = Path(tmp)
        root = base / 'semantic'
        root.mkdir()
        destinations = dict.fromkeys((subject, dest) for _, _, _, dest, subject in CASES)
        semantic = 'Put ' + ', '.join(f'{subject} in {dest}' for subject, dest in destinations) + '. Keep filenames.'
        expected = {}
        for index in range(semantic_scale or len(CASES)):
            _, filename, content, dest, _ = CASES[index % len(CASES)]
            if semantic_scale:
                filename = f'{index:03}-{filename}'
                content += f'\nSynthetic record {index}.'
            (root / filename).write_text(content, encoding='utf-8')
            expected[filename] = dest
        cache = AnalysisCache(base / 'heldout.sqlite3')
        variants = [(experiment, True, None)] if experiment else [
            ('model_only', False, None), ('hybrid', True, cache), ('hybrid_warm', True, cache)]
        if semantic_scale:
            variants = [(experiment or 'scale_cold', True, None if experiment else cache)]
            if not experiment:
                variants.append(('scale_warm', True, cache))
        for label, enabled, selected in variants:
            result = evaluate(model, root, instructions=semantic, expected=expected, literal=enabled, cache=selected)
            result['scenario'] = label
            results.append(result)
        for count in (() if experiment or semantic_scale else (10, 50, 100)):
            fixtures = base / f'format-{count}'
            fixtures.mkdir()
            expected = {}
            for i in range(count):
                _, source, content, _, _ = CASES[i % len(CASES)]
                ext = Path(source).suffix[1:]
                filename = f'{i:03}-{source}'
                (fixtures / filename).write_text(content + f'\nFixture {i}', encoding='utf-8')
                expected[filename] = FORMATS[ext]
            result = evaluate(model, fixtures, instructions=STRICT, expected=expected,
                              memory=CONFLICT, literal=True)
            result['scenario'] = 'explicit_with_conflicting_saved_preferences'
            results.append(result)
    result = {'model': name, 'fixture_profiles': sorted({entry[0] for entry in CASES}), 'runs': results}
    if experiment:
        try:
            sample = subprocess.run(['ollama', 'ps'], capture_output=True, text=True, timeout=5, check=True)
            result['runner_sample'] = sample.stdout
        except (OSError, subprocess.SubprocessError) as exc:
            result['runner_sample_error'] = type(exc).__name__
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', default='qwen3.5:4b')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--experiment', choices=('context-4096', 'temperature-02', 'manifest-12'))
    parser.add_argument('--semantic-scale', type=int, choices=(10, 50, 100))
    args = parser.parse_args()
    data = run(args.model, args.experiment, args.semantic_scale)
    with args.output.open('x', encoding='utf-8') as out:
        json.dump(data, out, indent=2)
        out.write('\n')
    for record in data['runs']:
        print(record['scenario'], record.get('correct'), '/', record['files'], f"{record['seconds']:.2f}s")
