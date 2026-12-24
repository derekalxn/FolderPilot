"""Local model setup; no user files or personal memory are sent by this module."""
from dataclasses import dataclass
import http.client
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path
from .smart import Ollama, safe_name
from .intelligence import Candidate, validate_batch
from .duplicates import ScanCancelled

@dataclass(frozen=True)
class ModelProfile:
    label: str
    model: str
    gb: float  # upper estimate, decimal GB
    ram_gib: int  # provisional recommendation, not a minimum

PROFILES = (ModelProfile('Lightweight', 'qwen3.5:0.8b', 1.3, 8),
            ModelProfile('Balanced', 'qwen3.5:4b', 4.0, 16),
            ModelProfile('Advanced', 'qwen3.5:9b', 7.6, 24))
OLLAMA_APP = Path('/Applications/Ollama.app')
DOWNLOAD_RESERVE_GB = 2

@dataclass(frozen=True)
class Hardware:
    ram_gib: float | None
    free_gb: float | None
    architecture: str
    storage_path: str


def hardware():
    ram = None
    try:
        if platform.system() == 'Darwin':
            ram = int(subprocess.check_output(['/usr/sbin/sysctl', '-n', 'hw.memsize'], timeout=3, stderr=subprocess.DEVNULL)) / 2**30
        else:
            ram = os.sysconf('SC_PHYS_PAGES') * os.sysconf('SC_PAGE_SIZE') / 2**30
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        pass
    path = Path(os.environ.get('OLLAMA_MODELS') or '~/.ollama/models').expanduser()
    existing = path
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    try:
        free = shutil.disk_usage(existing).free / 1e9
    except OSError:
        free = None
    return Hardware(ram, free, platform.machine(), str(path))


def recommend(info):
    # Balanced by default only where the hardware is known to meet our target.
    ram = info.ram_gib
    if ram is None or ram < 16:
        return PROFILES[0]
    return PROFILES[1]  # advanced always opt-in, not silently selected


def macos_app_installed():
    return platform.system() == 'Darwin' and (OLLAMA_APP / 'Contents/Resources/ollama').is_file()


def open_macos_app():
    """Open the standard Ollama bundle on explicit request, with its current settings."""
    if not macos_app_installed():
        raise RuntimeError('Install Ollama in Applications or open your existing installation manually.')
    try:
        subprocess.run(['/usr/bin/open', '-a', str(OLLAMA_APP)], check=True, timeout=5, capture_output=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError('Could not open Ollama. Open it from Applications and refresh.') from exc


def local_models(*, timeout=5):
    try:
        data = Ollama(PROFILES[1].model, timeout=timeout)._request('GET', '/api/tags')
    except (OSError, http.client.HTTPException) as exc:
        raise RuntimeError('Cannot reach local Ollama. Install/open Ollama, then retry.') from exc
    models = data.get('models') if isinstance(data, dict) else None
    if not isinstance(models, list):
        raise ValueError('Unexpected Ollama model list.')
    names = []
    for model in models:
        if not isinstance(model, dict) or model.get('remote_model') or model.get('remote_host'):
            continue
        name = model.get('name')
        if not isinstance(name, str):
            continue
        try:
            Ollama(name)  # Keep setup consistent with the inference adapter's name validation.
        except ValueError:
            continue
        names.append(name)
    return tuple(dict.fromkeys(names))


def pull_model(model, *, confirmed=False, progress=lambda status, percent: None, cancelled=lambda: False):
    profile = next((profile for profile in PROFILES if profile.model == model), None)
    if not confirmed or profile is None:
        raise ValueError('Explicit confirmation and a supported download model are required.')
    if cancelled():
        raise ScanCancelled('Setup cancelled.')
    info = hardware()
    if info.free_gb is not None and info.free_gb < profile.gb + DOWNLOAD_RESERVE_GB:
        raise RuntimeError(f'Insufficient space at the estimated model location. '
                           f'Free at least {profile.gb + DOWNLOAD_RESERVE_GB:g} GB and retry.')
    connection = http.client.HTTPConnection('127.0.0.1', 11434, timeout=30)
    try:
        connection.request('POST', '/api/pull', json.dumps({'model':model,'stream':True}).encode(), {'Content-Type':'application/json'})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f'Ollama download HTTP {response.status}')
        while True:
            if cancelled():
                raise ScanCancelled('Setup cancelled; partial download may remain in Ollama.')
            line = response.readline(65537)
            if not line:
                raise RuntimeError('Download ended without success; retry in setup.')
            if len(line) > 65536:
                raise ValueError('Unexpected download response size.')
            data = json.loads(line)
            if not isinstance(data, dict) or data.get('error'):
                raise RuntimeError('Ollama reported a download error. Check its status and retry.')
            status = data.get('status', 'Downloading')
            total, completed = data.get('total'), data.get('completed')
            percent = -1
            if type(total) is int and type(completed) is int and total > 0 and 0 <= completed <= total:
                percent = int(100*completed/total)
            progress(str(status)[:120], percent)  # per layer, not whole model
            if status == 'success':
                if cancelled():
                    raise ScanCancelled('Setup cancelled.')
                return
    except (OSError, http.client.HTTPException) as exc:
        if cancelled():
            raise ScanCancelled('Setup cancelled; partial download may remain in Ollama.') from exc
        raise RuntimeError('The local Ollama download connection was interrupted. Refresh and retry to resume.') from exc
    finally:
        connection.close()


def test_model(name):
    """Check local availability plus structured output and one simple instruction."""
    model = Ollama(name)
    model.check()
    candidate = Candidate('1','sample.txt',(), 'Documents','Synthetic school note.', 'Documents','sample.txt')
    context = {'existing_folders_untrusted':[], 'collection_filenames_untrusted':['sample.txt'],
               'collection_total':1, 'previous_destinations':[],
               'user_instructions':'Move sample.txt to School/Math without renaming it.', 'files':[candidate.payload()]}
    decision = validate_batch(model.suggest_batch(context), [candidate], safe_name)['1']
    if decision[:2] != ('School/Math','sample.txt'):
        raise ValueError('Model returned a valid format but did not follow the synthetic instruction.')
    return True
