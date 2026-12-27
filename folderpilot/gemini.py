"""Optional Google Gemini adapter. Off by default; sends data to Google only after consent.

The adapter is a drop-in for the collection planner: it returns proposals that pass
through the same validation, review and approval as local models. It never executes
anything, never receives images, and by default receives no file contents.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import http.client
import json
from pathlib import PurePath
import re
import socket
import ssl
from threading import Event, Lock
from .duplicates import ScanCancelled
from .history import History
from .intelligence import SCHEMA, SYSTEM, MENU_SYSTEM
from .keystore import validate_api_key

HOST = 'generativelanguage.googleapis.com'
API = '/v1beta/models/'
DEFAULT_MODEL = 'gemini-3.8-flash'
MAX_RESPONSE = 1024 * 1024
MAX_OUTPUT = 8192  # the model's reasoning counts toward this limit, so a tight one cuts the answer
_MODEL = re.compile(r'[a-z0-9][a-z0-9.-]{1,79}')
# Fields the planner fills with file contents. Removed unless the user opted in.
CONTENT_FIELDS = ('excerpt_untrusted', 'evidence')
DATA_SCOPES = {
    'names': 'File and folder names, your instructions and saved preferences',
    'excerpts': 'Names plus short text excerpts (up to 1,200 characters per file)',
}


class GeminiError(RuntimeError):
    """User-facing failure. Messages never contain the key or file data."""


def validate_model(model):
    model = (model or '').strip()
    if model.startswith('models/'):
        model = model[len('models/'):]
    if not _MODEL.fullmatch(model) or not model.startswith('gemini'):
        raise ValueError('Enter a Gemini model name, for example ' + DEFAULT_MODEL + '.')
    return model


@dataclass(frozen=True)
class GeminiSettings:
    enabled: bool = False
    model: str = DEFAULT_MODEL
    scope: str = 'names'
    consented_at: str = ''
    adult_confirmed: bool = False  # Google requires users of the API to be 18 or older
    always: bool = False  # also analyze with Gemini when there are no instructions

    def __post_init__(self):
        validate_model(self.model)
        if self.scope not in DATA_SCOPES:
            raise ValueError('Unknown Gemini data scope.')
        if self.enabled and not self.consented_at:
            raise ValueError('Gemini needs your consent before it can be enabled.')
        if self.enabled and not self.adult_confirmed:
            raise ValueError('Confirm that you are 18 or older before enabling Gemini.')


class GeminiSettingsStore:
    """Non-secret choices only. The key itself stays in the Keychain."""

    def __init__(self, path):
        self.db = History(path)
        with self.db.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS gemini_setup (
                id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL, model TEXT NOT NULL,
                scope TEXT NOT NULL, consented_at TEXT NOT NULL)''')
            db.execute('BEGIN IMMEDIATE')  # serialize first-open migrations across windows
            columns = {row['name'] for row in db.execute('PRAGMA table_info(gemini_setup)')}
            for column in ('adult_confirmed', 'always'):
                if column not in columns:
                    db.execute(f'ALTER TABLE gemini_setup ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0')

    def load(self):
        with self.db.connect() as db:
            row = db.execute('SELECT * FROM gemini_setup WHERE id=1').fetchone()
        if not row:
            return GeminiSettings()
        try:
            return GeminiSettings(bool(row['enabled']), row['model'], row['scope'], row['consented_at'],
                                  bool(row['adult_confirmed']), bool(row['always']))
        except ValueError:
            return GeminiSettings()

    def save(self, settings):
        if not isinstance(settings, GeminiSettings):
            raise ValueError('Invalid Gemini settings.')
        with self.db.connect() as db:
            db.execute('''INSERT INTO gemini_setup
                (id, enabled, model, scope, consented_at, adult_confirmed, always) VALUES (1,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                enabled=excluded.enabled, model=excluded.model, scope=excluded.scope,
                consented_at=excluded.consented_at, adult_confirmed=excluded.adult_confirmed,
                always=excluded.always''',
                       (int(settings.enabled), settings.model, settings.scope, settings.consented_at,
                        int(settings.adult_confirmed), int(settings.always)))

    @staticmethod
    def consent_now():
        return datetime.now(timezone.utc).isoformat(timespec='seconds')


def minimize(context, scope):
    """Return a copy with file contents removed for the names-only scope."""
    if scope == 'excerpts':
        return context
    def strip(value):
        if isinstance(value, dict):
            cleaned = {k: ('' if k in CONTENT_FIELDS else strip(v)) for k, v in value.items()}
            # Local defaults can be derived from document headings or topic keywords.
            # Replace them with name/extension-only values so contents cannot leak.
            name = value.get('filename_untrusted')
            if isinstance(name, str):
                if 'default_stem' in cleaned:
                    cleaned['default_stem'] = PurePath(name).stem
                if 'default_folder' in cleaned and isinstance(value.get('category'), str):
                    cleaned['default_folder'] = value['category']
            return cleaned
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value
    return strip(context)


def _error_for(status, body):
    detail = ''
    try:
        detail = (json.loads(body).get('error') or {}).get('status', '')
    except (ValueError, AttributeError):
        pass
    if status in (400, 401, 403) and ('API_KEY' in body or detail in ('UNAUTHENTICATED', 'PERMISSION_DENIED')):
        return GeminiError('Google rejected the API key. A new key can take a minute to work. '
                           'If it still fails, create another one in Google AI Studio.')
    if status == 404:
        return GeminiError('That Gemini model is not available for this key. Choose another model in Gemini settings.')
    if status == 429:
        return GeminiError('Gemini usage limit reached for this key. Wait and try again, or check your quota in Google AI Studio.')
    if status >= 500:
        return GeminiError('Gemini is temporarily unavailable. No files changed; try again later.')
    return GeminiError(f'Gemini refused the request (HTTP {status}). No files changed.')


class Gemini:
    """Planner adapter for the Gemini REST API. The key is held only in memory."""
    repair_invalid_batch = True
    vision_requested = False
    supports_vision = False

    def __init__(self, key, model=DEFAULT_MODEL, *, scope='names', timeout=60, connect=None):
        self._key = validate_api_key(key)
        self.model = validate_model(model)
        if scope not in DATA_SCOPES:
            raise ValueError('Unknown Gemini data scope.')
        self.scope, self.timeout = scope, timeout
        self.cache_identity = None
        self.requests = 0
        self._connect = connect or self._https
        self._cancelled = Event()
        self._socket_lock = Lock()
        self._active = None
        self._json_schema = True

    def __repr__(self):  # never expose the key in tracebacks or logs
        return f'Gemini(model={self.model!r}, scope={self.scope!r})'

    def _https(self):
        context = ssl.create_default_context()
        # Python.org and bundled builds on macOS may start without CA roots.
        # macOS ships a PEM bundle; certifi is used too when installed.
        for bundle in ('/etc/ssl/cert.pem',):
            try:
                context.load_verify_locations(bundle)
            except OSError:
                pass
        try:
            import certifi
            context.load_verify_locations(certifi.where())
        except (ImportError, OSError):
            pass
        return http.client.HTTPSConnection(HOST, 443, timeout=self.timeout, context=context)

    def cancel(self):
        self._cancelled.set()
        with self._socket_lock:
            if self._active is not None and getattr(self._active, 'sock', None) is not None:
                try:
                    self._active.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def _check_cancelled(self):
        if self._cancelled.is_set():
            raise ScanCancelled('Analysis cancelled; no files changed.')

    def _request(self, method, path, payload=None):
        self._check_cancelled()
        connection = self._connect()
        try:
            with self._socket_lock:
                self._active = connection
            headers = {'x-goog-api-key': self._key, 'Content-Type': 'application/json'}
            body = json.dumps(payload).encode() if payload is not None else None
            try:
                connection.request(method, path, body, headers)
                response = connection.getresponse()
                data = response.read(MAX_RESPONSE + 1)
            except (OSError, http.client.HTTPException):
                self._check_cancelled()
                raise GeminiError('Could not reach Gemini. Check your internet connection. No files changed.') from None
            self._check_cancelled()
            if len(data) > MAX_RESPONSE:
                raise GeminiError('Gemini response was too large and was ignored.')
            text = data.decode('utf-8', 'replace')
            if response.status != 200:
                raise _error_for(response.status, text)
            try:
                return json.loads(text)
            except ValueError:
                raise GeminiError('Gemini returned an unreadable response.') from None
        finally:
            with self._socket_lock:
                self._active = None
            connection.close()

    def check(self):
        """Validate key and model. Sends no file data."""
        info = self._request('GET', f'{API}{self.model}')
        methods = info.get('supportedGenerationMethods') if isinstance(info, dict) else None
        if isinstance(methods, list) and 'generateContent' not in methods:
            raise GeminiError('That Gemini model cannot generate text. Choose another model.')
        version = info.get('version', '') if isinstance(info, dict) else ''
        self.cache_identity = ('gemini', self.model, str(version), self.scope)
        return True

    def _generate(self, system, context, schema, max_tokens):
        config = {'temperature': 0, 'maxOutputTokens': max_tokens,
                  'responseMimeType': 'application/json'}
        if self._json_schema:
            config['responseJsonSchema'] = schema
        payload = {'systemInstruction': {'parts': [{'text': system}]},
                   'contents': [{'role': 'user', 'parts': [{'text': json.dumps(
                       minimize(context, self.scope), ensure_ascii=False)}]}],
                   'generationConfig': config}
        self.requests += 1
        try:
            response = self._request('POST', f'{API}{self.model}:generateContent', payload)
        except GeminiError as exc:
            # Older API revisions reject responseJsonSchema; local validation still applies.
            if self._json_schema and 'HTTP 400' in str(exc):
                self._json_schema = False
                return self._generate(system, context, schema, max_tokens)
            raise
        return self._parse(response)

    @staticmethod
    def _parse(response):
        if not isinstance(response, dict):
            raise ValueError('Invalid Gemini response.')
        if (response.get('promptFeedback') or {}).get('blockReason'):
            raise GeminiError('Gemini declined this batch for safety reasons. Try without instructions or use local AI.')
        candidates = response.get('candidates')
        if not isinstance(candidates, list) or not candidates:
            raise ValueError('Gemini returned no proposal.')
        first = candidates[0] if isinstance(candidates[0], dict) else {}
        if first.get('finishReason') == 'MAX_TOKENS':
            raise ValueError('Incomplete Gemini response.')
        parts = (first.get('content') or {}).get('parts') or []
        text = ''.join(p.get('text', '') for p in parts if isinstance(p, dict) and not p.get('thought'))
        try:
            return json.loads(text)
        except ValueError:
            raise ValueError('Gemini response was not valid JSON.') from None

    def suggest_batch(self, context, *, images=()):
        if images:
            raise GeminiError('Images are never sent to Gemini.')
        return self._generate(SYSTEM, context, SCHEMA, MAX_OUTPUT)

    def classify_menu(self, context, schema):
        return self._generate(MENU_SYSTEM, context, schema, MAX_OUTPUT)
