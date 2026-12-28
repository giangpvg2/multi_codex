from contextlib import contextmanager
import base64
import fcntl
import json
import os
import re
import shutil
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write('\n')
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def valid_auth(path):
    try:
        data = json.loads(Path(path).read_text())
        tokens = data.get('tokens') or {}
        return bool(tokens.get('access_token') and tokens.get('refresh_token')
                    and tokens.get('account_id'))
    except (ValueError, OSError, AttributeError):
        return False


def auth_identity(path):
    """Return (account_id, user_key) so distinct users in one Team workspace do not collide."""
    data = json.loads(Path(path).read_text())
    tokens = data.get('tokens') or {}
    account_id = tokens.get('account_id')
    user_key = None
    for key in ('id_token', 'access_token'):
        token = tokens.get(key) or ''
        parts = token.split('.')
        if len(parts) < 2:
            continue
        try:
            payload = parts[1] + '=' * (-len(parts[1]) % 4)
            claims = json.loads(base64.urlsafe_b64decode(payload))
        except (ValueError, UnicodeDecodeError):
            continue
        auth_claim = claims.get('https://api.openai.com/auth') or {}
        profile = claims.get('https://api.openai.com/profile') or {}
        user_key = (auth_claim.get('user_id') or claims.get('sub')
                    or claims.get('email') or profile.get('email'))
        if user_key:
            break
    return (account_id, user_key)


def copy_private(source, target):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Atomic replacement; never print or deserialize credentials for logging.
    fd, tmp = tempfile.mkstemp(dir=target.parent)
    try:
        with os.fdopen(fd, 'wb') as out, open(source, 'rb') as src:
            shutil.copyfileobj(src, out)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class Store:
    def __init__(self, root=None):
        suffix = '-antigravity' if os.environ.get('CODEX_SWITCHER_EDITOR') == 'antigravity' else ''
        self.root = Path(root or os.environ.get('CODEX_SWITCHER_HOME')
                         or Path.home() / ('.local/share/codex-account-switcher' + suffix))
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root.chmod(0o700)
        self.runtime = self.root / 'runtime'
        self.runtime.mkdir(exist_ok=True, mode=0o700)
        self.controls = self.root / 'controls'
        self.controls.mkdir(exist_ok=True, mode=0o700)
        self.config_path = self.root / 'switcher.json'

    @contextmanager
    def lock(self):
        """Serialize writes to switcher.json and runtime/auth.json across windows."""
        path = self.root / 'state.lock'
        with open(path, 'a+') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def control_socket(self, pid=None):
        return self.controls / f'{os.getpid() if pid is None else pid}.sock'

    def control_sockets(self):
        sockets = sorted(self.controls.glob('*.sock'),
                         key=lambda p: p.stat().st_mtime, reverse=True)
        legacy = self.root / 'control.sock'
        if legacy.exists():
            sockets.append(legacy)
        return sockets

    def load(self):
        if not self.config_path.exists():
            return {'accounts': [], 'active': None, 'auto': False}
        return json.loads(self.config_path.read_text())

    def save(self, config):
        atomic_json(self.config_path, config)

    def account_home(self, name):
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,40}', name):
            raise ValueError('Tên tài khoản: 1–40 chữ, số, dấu - hoặc _.')
        path = self.root / 'accounts' / name
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        return path

    def register(self, name):
        home = self.account_home(name)
        if not valid_auth(home / 'auth.json'):
            raise ValueError('Chưa có phiên ChatGPT hợp lệ. Hãy đăng nhập lại.')
        with self.lock():
            config = self.load()
            identity = auth_identity(home / 'auth.json')
            for existing in config['accounts']:
                if existing != name:
                    if auth_identity(self.account_home(existing) / 'auth.json') == identity:
                        raise ValueError('Tài khoản này đã được thêm dưới tên khác.')
            if name not in config['accounts']:
                config['accounts'].append(name)
            if not config['active']:
                copy_private(home / 'auth.json', self.runtime / 'auth.json')
                config['active'] = name
            self.save(config)

    def ensure_active_auth(self):
        with self.lock():
            config = self.load()
            active = config.get('active')
            if not active or valid_auth(self.runtime / 'auth.json'):
                return False
            source = self.account_home(active) / 'auth.json'
            if not valid_auth(source):
                return False
            copy_private(source, self.runtime / 'auth.json')
            return True

    def save_active(self):
        with self.lock():
            config = self.load()
            if config['active'] and valid_auth(self.runtime / 'auth.json'):
                target = self.account_home(config['active']) / 'auth.json'
                if auth_identity(self.runtime / 'auth.json') == auth_identity(target):
                    copy_private(self.runtime / 'auth.json', target)

    def activate(self, name):
        with self.lock():
            config = self.load()
            if name not in config['accounts']:
                raise ValueError('Tài khoản chưa được thêm.')
            source = self.account_home(name) / 'auth.json'
            if not valid_auth(source):
                raise ValueError('Phiên đăng nhập không hợp lệ.')
            copy_private(source, self.runtime / 'auth.json')
            config['active'] = name
            self.save(config)

    def remove(self, name):
        home = self.account_home(name)
        with self.lock():
            config = self.load()
            if name not in config['accounts']:
                raise ValueError('Tài khoản chưa được thêm.')
            if name == config.get('active'):
                if len(config['accounts']) > 1:
                    raise ValueError('Tài khoản này đang được dùng. Hãy chuyển sang tài khoản khác trước khi xóa.')
                (self.runtime / 'auth.json').unlink(missing_ok=True)
                config['active'] = None
            config['accounts'] = [acc for acc in config['accounts'] if acc != name]
            if len(config['accounts']) < 2:
                config['auto'] = False
            shutil.rmtree(home, ignore_errors=True)
            self.save(config)
            quota_all_path = self.root / 'quota-all.json'
            if quota_all_path.exists():
                try:
                    cached = json.loads(quota_all_path.read_text())
                    if isinstance(cached.get('accounts'), list):
                        cached['accounts'] = [acc for acc in cached['accounts'] if acc.get('name') != name]
                        cached['active'] = config['active']
                        atomic_json(quota_all_path, cached)
                except (OSError, ValueError):
                    pass

    def binary(self):
        override = os.environ.get('CODEX_SWITCHER_REAL_CLI')
        if override:
            return override
        candidates = list(self.extensions_dir().glob(
            'openai.chatgpt-*/bin/linux-x86_64/codex'))
        if not candidates:
            raise ValueError('Không tìm thấy Codex CLI trong thư mục extension đã chọn.')
        return str(max(candidates, key=lambda p: p.stat().st_mtime))

    def installation(self):
        try:
            return json.loads((self.root / 'install.json').read_text())
        except (ValueError, OSError):
            return {}

    def launcher(self):
        configured = self.installation().get('launcher')
        return str(Path(configured)) if configured else str(ROOT / 'switcher')

    def code(self):
        return self.installation().get('code') or shutil.which('code') or 'code'

    def extensions_dir(self):
        configured = self.installation().get('extensionsDir')
        return Path(configured) if configured else Path.home() / '.vscode/extensions'

    def editor(self):
        return self.installation().get('editor') or os.environ.get('CODEX_SWITCHER_EDITOR', 'vscode')

    def editor_label(self):
        return 'Antigravity' if self.editor() == 'antigravity' else 'VS Code'

    def user_data_dir(self):
        return self.root / self.editor()

    def source_home(self):
        return Path(os.environ.get('CODEX_SWITCHER_SOURCE_HOME') or Path.home() / '.codex')

    def env(self, home=None):
        env = dict(os.environ, CODEX_HOME=str(home or self.runtime))
        # Login/account routing must use the selected ChatGPT session.
        for key in ('OPENAI_API_KEY', 'CODEX_API_KEY'):
            env.pop(key, None)
        return env

    def status(self, **extra):
        config = self.load()
        path = self.root / 'status.json'
        try:
            previous = json.loads(path.read_text())
        except (OSError, ValueError):
            previous = {}
        if previous.get('active') != config['active']:
            previous.pop('quota', None)
            previous.pop('accountEpoch', None)
        value = {**previous, 'active': config['active'], 'accounts': config['accounts'],
                 'auto': config['auto'], **extra}
        atomic_json(self.root / 'status.json', value)
        return value
