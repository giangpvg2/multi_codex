"""Read usage for saved accounts; return only masked identity to the UI."""
import asyncio
import base64
import json
import subprocess
import tempfile
import time
from pathlib import Path

from .store import atomic_json, copy_private


def mask_email(email):
    if not isinstance(email, str) or '@' not in email:
        return None
    local, domain = email.rsplit('@', 1)
    if not local or not domain:
        return None
    local_mask = (local[:2] + '**' + local[-2:]) if len(local) > 4 else local[:1] + '**'
    host, dot, suffix = domain.rpartition('.')
    if not dot:
        return local_mask + '@' + domain[:1] + '**'
    return local_mask + '@' + (host[:2] if len(host) > 2 else host[:1]) + '**.' + suffix


def masked_email_from_auth(path):
    try:
        tokens = json.loads(Path(path).read_text()).get('tokens') or {}
        for key in ('id_token', 'access_token'):
            token = tokens.get(key, '')
            try:
                payload = token.split('.')[1]
                claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
            except (IndexError, ValueError, UnicodeDecodeError):
                continue
            profile = claims.get('https://api.openai.com/profile') or {}
            masked = mask_email(claims.get('email') or profile.get('email'))
            if masked:
                return masked
    except (ValueError, OSError, AttributeError):
        pass
    return None


def snapshot(result, name, expected):
    if result.get('accountId') and result['accountId'] != expected:
        raise ValueError('Quota không khớp tài khoản.')
    if not isinstance(result.get('rateLimits'), dict):
        raise ValueError('Chưa đọc được quota.')
    return {'account': name, 'fetchedAt': time.time(), 'rateLimits': result['rateLimits'],
            'rateLimitsByLimitId': result.get('rateLimitsByLimitId') or {}}


async def read_saved_account(store, name, source):
    """An inactive account uses a short-lived official CLI, without switching the editor."""
    source = Path(source)
    before = source.read_bytes()
    expected = json.loads(before)['tokens']['account_id']
    masked = masked_email_from_auth(source)
    with tempfile.TemporaryDirectory(prefix='quota-', dir=store.root) as folder:
        home = Path(folder)
        copy_private(source, home / 'auth.json')
        proc = await asyncio.create_subprocess_exec(
            store.binary(), '-c', 'cli_auth_credentials_store="file"', 'app-server',
            env=store.env(home), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=subprocess.DEVNULL,
            limit=8 * 1024 * 1024)

        async def rpc(key, method, params):
            proc.stdin.write((json.dumps({'id': key, 'method': method, 'params': params}) + '\n').encode())
            await proc.stdin.drain()
            while line := await proc.stdout.readline():
                msg = json.loads(line)
                if msg.get('id') == key:
                    if 'error' in msg:
                        raise ValueError('Không đọc được quota; kiểm tra phiên đăng nhập hoặc mạng.')
                    return msg.get('result') or {}
            raise ValueError('CLI đã đóng khi đọc quota.')

        completed = False
        try:
            async with asyncio.timeout(30):
                await rpc(1, 'initialize', {'clientInfo': {'name': 'codex_switcher_quota', 'version': '0.1.2'}})
                proc.stdin.write(b'{"method":"initialized","params":{}}\n')
                await proc.stdin.drain()
                if not masked:
                    account = (await rpc(2, 'account/read', {'refreshToken': False})).get('account') or {}
                    masked = mask_email(account.get('email'))
                result = snapshot(await rpc(3, 'account/rateLimits/read', {}), name, expected)
                completed = True
        finally:
            if proc.returncode is None:
                proc.stdin.close()
                try:
                    await asyncio.wait_for(proc.wait(), 3)
                except asyncio.TimeoutError:
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), 2)
                    except asyncio.TimeoutError:
                        proc.kill()
                        await proc.wait()
            # The official CLI may refresh its token during the read. Save that
            # refreshed session only if no login changed the source in the meantime.
            if completed and source.read_bytes() == before:
                refreshed = json.loads((home / 'auth.json').read_text())
                if (refreshed.get('tokens') or {}).get('account_id') == expected:
                    copy_private(home / 'auth.json', source)
        return {'name': name, 'maskedEmail': masked, 'quota': result, 'error': None}


async def collect_all(store, active_reader=None):
    config = store.load()
    active = config['active']
    semaphore = asyncio.Semaphore(2)

    async def one(name):
        source = store.runtime / 'auth.json' if name == active else store.account_home(name) / 'auth.json'
        masked = masked_email_from_auth(source)
        try:
            async with semaphore:
                if name == active and active_reader is not None:
                    quota = await active_reader()
                    if quota is None:
                        raise ValueError('Chưa đọc được quota của tài khoản đang dùng.')
                    return {'name': name, 'maskedEmail': masked,
                            'quota': quota, 'error': None}
                return await read_saved_account(store, name, source)
        except Exception:
            return {'name': name, 'maskedEmail': masked, 'quota': None,
                    'error': 'Chưa đọc được quota. Kiểm tra đăng nhập hoặc mạng.'}

    accounts = await asyncio.gather(*(one(name) for name in config['accounts']))
    result = {'active': active, 'updatedAt': time.time(), 'accounts': accounts}
    atomic_json(store.root / 'quota-all.json', result)
    return result
