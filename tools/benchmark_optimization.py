"""Paired, local benchmark for semantic routing with filenames locked."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from folderpilot import smart, intelligence
from folderpilot.analysis_cache import AnalysisCache
from folderpilot.route_menu import RouteMenu

# New topics, project labels, filenames and evidence, separate from benchmark_lab.CASES.
PROFILES = (
    ('comet field research files', 'Research/Comet', 'comet observation',
     ('Comet field log: telescope aperture, transit and stellar magnitude.',
      'Medición Comet: el equipo observó el cometa y estimó su brillo.')),
    ('clinic operations project Halcyon files', 'Projects/Halcyon', 'Halcyon operations',
     ('Halcyon clinic staffing and appointment backlog workstream.',
      'Proyecto Halcyon: agenda de citas y planificación de turnos.')),
    ('language course homework and grammar notes', 'Classes/Languages', 'language exercises',
     ('Worksheet: conjugate Spanish irregular verbs in the past tense.',
      'Ejercicios de gramática: analiza pronombres y verbos franceses.')),
    ('home gardening records', 'Personal/Garden', 'gardening',
     ('Planted basil seedlings and recorded soil moisture and watering.',
      'Huerto doméstico: riego y trasplante de tomates, humedad del suelo.')),
    ('graphic packaging and typography design', 'Studio/Packaging', 'design and packaging',
     ('Typography, dielines, carton layout and CMYK packaging mockups.',
      'Diseño editorial del envase: tipografía, tintas y troquel.')),
    ('business payments and expense records', 'Finance/Payments', 'business expense',
     ('Expense reimbursement, payment received, net amount and VAT.',
      'Reembolso de gastos laborales, recibo y transferencia bancaria.')),
    ('music performance and practice records', 'Arts/Music', 'music rehearsal',
     ('Choir rehearsal with rhythm, tempo and chord progression exercises.',
      'Ensayo musical: armonía, lectura de partituras y cambios de tempo.')),
    ('network infrastructure project Fallow files', 'Projects/Fallow', 'Fallow infrastructure',
     ('Fallow workstream: firewall migration, DNS records and switch topology.',
      'Proyecto Fallow: inventario de switches y migración de red local.')),
)
FORMATS = ('txt', 'md', 'csv')
VARIANTS = ('Overview', 'Agenda', 'Extract', 'Checklist', 'Snapshot', 'Draft', 'Log')


def build(root, count):
    expected = {}
    for i in range(count):
        label, route, topic, descriptions = PROFILES[i % len(PROFILES)]
        ext = FORMATS[(i // len(PROFILES) + i) % len(FORMATS)]
        tag = VARIANTS[(i + i // len(PROFILES)) % len(VARIANTS)]
        content = descriptions[(i // len(PROFILES) + i) % len(descriptions)]
        name = f'{tag}_{i:03}.{ext}'
        body = (f'topic,excerpt\n"{topic}","{content}"\n' if ext == 'csv' else
                f'# {topic}\n{content}\n' if ext == 'md' else content)
        (root / name).write_text(body + f'\nSynthetic record {i}.', encoding='utf-8')
        expected[name] = route
    instruction = 'Put ' + ', '.join(f'{label} in {path}' for label, path, _, _ in PROFILES) + '. Keep filenames.'
    return instruction, expected


def snapshot(root):
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.is_file()}


def timed(stats, key, target):
    def measure(*args, **kwargs):
        start = perf_counter()
        try:
            return target(*args, **kwargs)
        finally:
            stats[key] += perf_counter() - start
    return measure


def evaluate(root, expected, instructions, model, *, mode, size, cache=None):
    before = snapshot(root)
    process_times = Counter()
    start = perf_counter()
    offset = len(model.metrics)
    targets = ((smart, 'preview', 'filesystem_planning_including_extraction'),
               (smart, 'read_excerpt', 'content_extraction'),
               (smart, 'scan_duplicates', 'duplicate_scan'),
               (intelligence, '_manifest_for_batch', 'manifest'),
               (intelligence, 'menu_request', 'compact_context'),
               (intelligence, 'validate_batch', 'legacy_validation'),
               (RouteMenu, 'decode', 'compact_validation'))
    from contextlib import ExitStack
    result = {'files': len(expected), 'mode': mode, 'menu_batch_size': size, 'cache_enabled': cache is not None}
    with ExitStack() as stack:
        for module, name, key in targets:
            stack.enter_context(patch.object(module, name, timed(process_times, key, getattr(module, name))))
        if cache is not None:
            for name in ('get', 'put', 'revision'):
                stack.enter_context(patch.object(cache, name, timed(process_times, 'cache_sqlite', getattr(cache, name))))
        try:
            report = smart.smart_preview(root, model=model, instructions=instructions, cache=cache,
                                         compact_menu=mode == 'menu', menu_batch_size=size)
            by_name = {row.source: row for row in report.plan.moves}
            errors = {n: {'expected': r, 'actual': by_name[n].category}
                      for n,r in expected.items() if by_name[n].status != 'ready' or by_name[n].category != r}
            result.update(correct=len(expected)-len(errors), requests=report.ai_requests, hits=report.cache_hits,
                          covered=report.covered, project_routes=report.project_routes, errors=errors,
                          names_preserved=sum(row.source == row.name for row in by_name.values()))
        except (ValueError, RuntimeError, OSError) as exc:
            result['failure'] = str(exc)
            result['cause'] = str(exc.__cause__) if exc.__cause__ else None
    result.update(seconds=perf_counter()-start, process_seconds=dict(process_times), integrity=snapshot(root)==before,
                  model_metrics=model.metrics[offset:])
    return result


def run(count, mode, size, name):
    with TemporaryDirectory(prefix='folderpilot-optimization-') as tmp:
        base = Path(tmp)
        root = base / 'samples'
        root.mkdir()
        instructions, expected = build(root, count)
        model = smart.Ollama(name)
        cache = AnalysisCache(base/'audit.sqlite3')
        cold = evaluate(root, expected, instructions, model, mode=mode, size=size, cache=cache)
        warm = evaluate(root, expected, instructions, model, mode=mode, size=size, cache=cache)
    result = {'model': name, 'runs': [cold, warm], 'fixtures': 'held-out bilingual synthetic records'}
    try:
        result['runner'] = subprocess.run(['ollama', 'ps'], capture_output=True, text=True, timeout=5, check=True).stdout
        result['memory'] = subprocess.run(['memory_pressure', '-Q'], capture_output=True, text=True, timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        result['resource_sample_error'] = type(exc).__name__
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--count', type=int, choices=(10, 50, 100, 250), required=True)
    parser.add_argument('--mode', choices=('menu', 'classic'), default='menu')
    parser.add_argument('--batch', type=int, choices=(6, 8, 10, 12), default=8)
    parser.add_argument('--model', default='qwen3.5:4b')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = run(args.count, args.mode, args.batch, args.model)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    for row in result['runs']:
        print(row.get('correct'), '/', row['files'], 'seconds', round(row['seconds'], 2), 'requests', row.get('requests'), row.get('failure'))
    raise SystemExit(2 if any('failure' in row or not row['integrity'] for row in result['runs']) else 0)
