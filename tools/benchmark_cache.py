"""Measure cold and warm caching with real DOCX parsing and simulated AI responses."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
from statistics import median
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from folderpilot.analysis_cache import AnalysisCache
from folderpilot.smart import _extract_excerpt, smart_preview


class FixtureModel:
    cache_identity = ('fixture', 'cache-benchmark-v1')

    def check(self):
        pass

    def suggest_batch(self, context):
        return {'decisions': [
            {'id': item['id'], 'action': 'move', 'folder': item['default_folder'],
             'stem': Path(item['filename_untrusted']).stem, 'reason': 'Synthetic baseline'}
            for item in context['files']
        ]}


def fixtures(root, count):
    for index in range(count):
        body = ''.join(f'<w:p><w:r><w:t>Fixture {index} paragraph {line}: '
                       'Quarterly planning notes and review milestones.</w:t></w:r></w:p>'
                       for line in range(600))
        xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               f'<w:body>{body}</w:body></w:document>')
        with zipfile.ZipFile(root / f'fixture-{index:04}.docx', 'w', zipfile.ZIP_DEFLATED) as doc:
            doc.writestr('word/document.xml', xml)


def snapshot(root):
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in root.iterdir()}


def run(count, repeats):
    runs = {mode: [] for mode in ('disabled', 'cold', 'warm')}
    with tempfile.TemporaryDirectory(prefix='folderpilot-cache-benchmark-') as temp:
        root = Path(temp) / 'fixtures'
        root.mkdir()
        fixtures(root, count)
        before = snapshot(root)
        cache = AnalysisCache(Path(temp) / 'cache.sqlite3')
        expected = None
        with patch('folderpilot.smart._extract_excerpt', wraps=_extract_excerpt) as parser:
            for repeat in range(repeats):
                cache.clear()
                # Alternate the uncached comparison position, keeping warm immediately after cold.
                order = ('disabled', 'cold', 'warm') if repeat % 2 == 0 else ('cold', 'warm', 'disabled')
                for mode in order:
                    parser.reset_mock()
                    start = perf_counter()
                    report = smart_preview(root, model=FixtureModel(),
                                           cache=None if mode == 'disabled' else cache)
                    seconds = perf_counter() - start
                    if expected is None:
                        expected = report.plan
                    if report.plan != expected or report.warnings or report.ai_suggestions != count:
                        raise ValueError('Cache benchmark produced inconsistent plans.')
                    runs[mode].append({'seconds': seconds, 'parses': parser.call_count,
                                       'model_calls': report.ai_requests, 'response_hits': report.cache_hits})
        if before != snapshot(root):
            raise ValueError('Cache benchmark changed its fixtures.')
    return {
        'inference': 'simulated',
        'extraction': 'real bounded DOCX text parsing',
        'environment': {'platform': platform.platform(), 'python': platform.python_version()},
        'files': count,
        'repeats': repeats,
        'plans_equal': True,
        'fixture_sha256_unchanged': True,
        'results': {mode: {'median_seconds': median(sample['seconds'] for sample in samples),
                           'samples': samples} for mode, samples in runs.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--files', type=int, default=24, choices=range(1, 101), metavar='1–100')
    parser.add_argument('--repeats', type=int, default=7, choices=range(1, 21), metavar='1–20')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = json.dumps(run(args.files, args.repeats), indent=2) + '\n'
    if args.output:
        with args.output.open('x', encoding='utf-8') as file:
            file.write(data)
    print(data, end='')


if __name__ == '__main__':
    main()
