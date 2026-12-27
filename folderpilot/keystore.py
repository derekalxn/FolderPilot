"""Secret storage for optional cloud AI keys. Never writes a key to SQLite, logs or files.

On macOS the key lives in the user's login Keychain. Elsewhere no persistent
store is offered: a plain-text fallback would silently weaken the guarantee.
"""
import platform
import re
import subprocess

SERVICE = 'FolderPilot.GeminiAPIKey'
ACCOUNT = 'default'
SECURITY = '/usr/bin/security'
_KEY = re.compile(r'[A-Za-z0-9_.-]{20,400}')  # standard and newer authorization keys


class KeyStoreUnavailable(RuntimeError):
    """Raised when this platform offers no secure key storage."""


def validate_api_key(key):
    """Accept the character set Google issues; reject whitespace, quotes and control bytes.

    The strict alphabet also keeps the key safe to pass to `security -i` on stdin.
    """
    if not isinstance(key, str):
        raise ValueError('Paste the API key as text.')
    key = key.strip()
    if not _KEY.fullmatch(key):
        raise ValueError('That does not look like a Gemini API key. Copy it again from Google AI Studio.')
    return key


class MemoryKeyStore:
    """Process-only store for tests and for platforms without a Keychain."""
    persistent = False

    def __init__(self, key=None):
        self._key = key

    def get(self):
        return self._key

    def set(self, key):
        self._key = validate_api_key(key)

    def delete(self):
        self._key = None


class MacKeychain:
    """Login Keychain through Apple's `security` tool.

    The key is written through `security -i` on standard input, so it never
    appears in a process argument list. Reading uses `-w`, which prints only the
    secret to our pipe.
    """
    persistent = True

    def __init__(self, service=SERVICE, account=ACCOUNT, run=subprocess.run):
        self.service, self.account, self._run = service, account, run

    def _call(self, args, stdin=None):
        return self._run([SECURITY, *args], input=stdin, capture_output=True, text=True, timeout=15)

    def get(self):
        result = self._call(['find-generic-password', '-s', self.service, '-a', self.account, '-w'])
        if result.returncode == 0:
            key = result.stdout.strip()
            return key or None
        if result.returncode == 44:  # errSecItemNotFound
            return None
        raise KeyStoreUnavailable('Keychain could not be read. Unlock your Mac Keychain and try again.')

    def set(self, key):
        key = validate_api_key(key)
        # Every token is from a strict alphabet, so no quoting is needed in `security -i`.
        command = f'add-generic-password -U -s {self.service} -a {self.account} -w {key}\n'
        result = self._call(['-i'], stdin=command)
        if result.returncode != 0 or 'error' in (result.stderr or '').lower():
            raise KeyStoreUnavailable('The key could not be saved to Keychain. Nothing was stored.')
        if self.get() != key:
            raise KeyStoreUnavailable('Keychain did not confirm the saved key. Try again.')

    def delete(self):
        result = self._call(['delete-generic-password', '-s', self.service, '-a', self.account])
        if result.returncode not in (0, 44):
            raise KeyStoreUnavailable('The key could not be removed from Keychain.')


def default_keystore():
    if platform.system() == 'Darwin':
        return MacKeychain()
    return MemoryKeyStore()
