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
        self.config_path = self.root / 'switcher.json'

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
        config = self.load()
        identity = json.loads((home / 'auth.json').read_text())['tokens']['account_id']
        for existing in config['accounts']:
            if existing != name:
                other = json.loads((self.account_home(existing) / 'auth.json').read_text())
                if (other.get('tokens') or {}).get('account_id') == identity:
                    raise ValueError('Tài khoản này đã được thêm dưới tên khác.')
        if name not in config['accounts']:
            config['accounts'].append(name)
        if not config['active']:
            copy_private(home / 'auth.json', self.runtime / 'auth.json')
            config['active'] = name
        self.save(config)

    def save_active(self):
        config = self.load()
        if config['active'] and valid_auth(self.runtime / 'auth.json'):
            target = self.account_home(config['active']) / 'auth.json'
            current = json.loads((self.runtime / 'auth.json').read_text())['tokens']['account_id']
            saved = json.loads(target.read_text())['tokens']['account_id']
            if current == saved:
                copy_private(self.runtime / 'auth.json', target)

    def activate(self, name):
        config = self.load()
        if name not in config['accounts']:
            raise ValueError('Tài khoản chưa được thêm.')
        source = self.account_home(name) / 'auth.json'
        if not valid_auth(source):
            raise ValueError('Phiên đăng nhập không hợp lệ.')
        copy_private(source, self.runtime / 'auth.json')
        config['active'] = name
        self.save(config)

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
