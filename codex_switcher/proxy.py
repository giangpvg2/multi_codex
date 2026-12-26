"""JSON-lines transport proxy. No HTTP interception, token forging or prompt replay."""
import asyncio
import copy
import json
import os
import signal
import time
import uuid

from .store import atomic_json


CONTINUE = ('Tiếp tục yêu cầu trước từ tiến độ đã lưu. Lượt trước dừng vì hết '
            'hạn mức và công cụ cục bộ đã đổi tài khoản. Kiểm tra trạng thái file '
            'và kết quả lệnh trước khi tiếp tục; không chạy lại thao tác đã hoàn '
            'tất. Giữ nguyên yêu cầu phê duyệt của người dùng.')
RESUME_KEYS = {'approvalPolicy', 'approvalsReviewer', 'baseInstructions', 'config',
               'cwd', 'developerInstructions', 'model', 'modelProvider',
               'personality', 'sandbox', 'serviceTier'}
TURN_KEYS = {'approvalPolicy', 'approvalsReviewer', 'cwd', 'disabledPluginIds',
             'effort', 'model', 'outputSchema', 'personality', 'sandboxPolicy',
             'serviceTier', 'serviceTierForTurn', 'summary'}


def is_quota(error):
    # Never infer quota from arbitrary text, HTTP 429 or a transient rate limit.
    return isinstance(error, dict) and error.get('codexErrorInfo') == 'usageLimitExceeded'


class Proxy:
    def __init__(self, store, args):
        self.store, self.args = store, args
        self.proc = None
        self.reader_task = None
        self.pending = {}
        self.internal = {}
        self.server_requests = set()
        self.threads = {}
        self.active_turns = set()
        self.last_turn = {}
        self.quota_turns = set()
        self.loaded = set()
        self.cooldowns = {}
        self.chain = set()
        self.init = None
        self.ready = asyncio.Event()
        self.ready.set()
        self.switch_lock = asyncio.Lock()
        self.cancel_continue = False
        self.closing = False
        self.auto_task = None
        self.next_quota = None
        self.account_epoch = uuid.uuid4().hex
        self.quota_snapshot = None
        self.current_account = store.load().get('active')

    def emit(self, message):
        print(json.dumps(message, separators=(',', ':')), flush=True)

    def status(self, message='', **extra):
        self.store.status(message=message, running=not self.closing,
                          pid=os.getpid(), accountEpoch=self.account_epoch,
                          quota=self.quota_snapshot, **extra)

    def accept_quota(self, result):
        """A full read belongs only to the current credentials, never the old account."""
        expected = json.loads((self.store.runtime / 'auth.json').read_text())['tokens']['account_id']
        if result.get('accountId') and result['accountId'] != expected:
            raise ValueError('Quota trả về không thuộc tài khoản đang chọn.')
        if not isinstance(result.get('rateLimits'), dict):
            raise ValueError('Chưa đọc được quota của tài khoản đang chọn.')
        self.quota_snapshot = {
            'account': self.store.load()['active'], 'fetchedAt': time.time(),
            'rateLimits': result['rateLimits'],
            'rateLimitsByLimitId': result.get('rateLimitsByLimitId') or {},
        }

    async def refresh_quota(self):
        self.quota_snapshot = None
        self.status('Đang đọc quota của tài khoản hiện tại…')
        try:
            result = await self.rpc('account/rateLimits/read', {})
            self.accept_quota(result)
            # Full snapshots carry null fields too; do not reuse old account data.
            snapshots = result.get('rateLimitsByLimitId') or {'default': result['rateLimits']}
            for snapshot in snapshots.values():
                self.emit({'method': 'account/rateLimits/updated',
                           'params': {'rateLimits': snapshot}})
            self.status('Đã cập nhật quota của tài khoản hiện tại.')
            return self.quota_snapshot
        except Exception:
            self.status('Chưa đọc được quota của tài khoản hiện tại; không dùng số của tài khoản cũ.')
            return None

    async def write(self, msg):
        self.proc.stdin.write((json.dumps(msg) + '\n').encode())
        await self.proc.stdin.drain()

    async def rpc(self, method, params):
        key = 'switcher-' + uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.internal[key] = future
        try:
            await self.write({'id': key, 'method': method, 'params': params})
            return await asyncio.wait_for(future, 30)
        finally:
            self.internal.pop(key, None)

    async def start_backend(self, reinitialize=False):
        self.store.ensure_active_auth()
        self.proc = await asyncio.create_subprocess_exec(
            self.store.binary(), *self.args, env=self.store.env(),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=None, limit=64 * 1024 * 1024)
        self.reader_task = asyncio.create_task(self.backend_reader(self.proc))
        if reinitialize:
            await self.rpc('initialize', self.init)
            await self.write({'method': 'initialized', 'params': {}})

    async def stop_backend(self):
        if not self.proc:
            return
        old = self.proc
        self.proc = None
        if old.returncode is None:
            old.stdin.close()
            try:
                await asyncio.wait_for(old.wait(), 5)
            except asyncio.TimeoutError:
                old.terminate()
                try:
                    await asyncio.wait_for(old.wait(), 3)
                except asyncio.TimeoutError:
                    old.kill()
                    await old.wait()
        if self.reader_task:
            await self.reader_task
        self.store.save_active()

    async def backend_reader(self, proc):
        while line := await proc.stdout.readline():
            try:
                msg = json.loads(line)
            except ValueError:
                # Non-protocol stdout must not leak to the extension transport.
                continue
            key = msg.get('id')
            if key in self.internal:
                future = self.internal[key]
                if not future.done():
                    if 'error' in msg:
                        future.set_exception(RuntimeError('Codex từ chối RPC nội bộ.'))
                    else:
                        future.set_result(msg.get('result', {}))
                continue
            if 'method' in msg:
                if 'id' in msg:
                    self.server_requests.add(key)
                self.note_notification(msg)
            elif key in self.pending:
                request = self.pending.pop(key)
                self.note_response(request, msg)
            self.emit(msg)
        for future in self.internal.values():
            if not future.done():
                future.set_exception(RuntimeError('Backend đã đóng.'))
        if self.proc is proc and not self.closing:
            self.status('Backend đã dừng; hãy tải lại cửa sổ VS Code.')
            for key in list(self.pending):
                self.emit({'id': key, 'error': {'code': -32603,
                           'message': 'Codex backend exited. Reload this window.'}})
            self.pending.clear()
            # Close the transport too: the extension must not retain a dead server.
            asyncio.get_running_loop().call_soon(os.kill, os.getpid(), signal.SIGTERM)

    def remember_thread(self, params, result):
        thread = result.get('thread') or {}
        tid = thread.get('id')
        if not tid:
            return
        resume = {k: copy.deepcopy(v) for k, v in params.items() if k in RESUME_KEYS}
        resume['threadId'] = tid
        for key in ('approvalPolicy', 'approvalsReviewer', 'cwd', 'model',
                    'modelProvider', 'serviceTier'):
            if key in result:
                resume[key] = result[key]
        sandbox = result.get('sandbox')
        if isinstance(sandbox, dict):
            modes = {'workspaceWrite': 'workspace-write', 'readOnly': 'read-only',
                     'dangerFullAccess': 'danger-full-access'}
            if sandbox.get('type') in modes:
                resume['sandbox'] = modes[sandbox['type']]
        self.threads[tid] = {'resume': resume, 'sandbox': sandbox,
                             'ephemeral': bool(params.get('ephemeral'))}
        self.loaded.add(tid)

    def note_response(self, request, msg):
        if 'error' in msg:
            return
        method, params = request.get('method'), request.get('params') or {}
        result = msg.get('result') or {}
        if method in ('thread/start', 'thread/resume', 'thread/fork'):
            self.remember_thread(params, result)
        elif method == 'turn/start':
            self.active_turns.add(params['threadId'])
            self.last_turn[params['threadId']] = copy.deepcopy(params)
        elif method == 'account/rateLimits/read':
            try:
                self.accept_quota(result)
            except (ValueError, OSError, KeyError):
                self.quota_snapshot = None
            self.status('Đã nhận phản hồi quota.')

    def note_notification(self, msg):
        method, params = msg.get('method'), msg.get('params') or {}
        tid = params.get('threadId')
        if method == 'turn/started':
            self.active_turns.add(tid)
        elif method == 'error' and not params.get('willRetry'):
            if is_quota(params.get('error')):
                self.quota_turns.add((tid, params.get('turnId')))
        elif method == 'turn/completed':
            self.active_turns.discard(tid)
            turn = params.get('turn') or {}
            pair = (tid, turn.get('id'))
            quota = is_quota(turn.get('error')) or pair in self.quota_turns
            self.quota_turns.discard(pair)
            if quota and self.store.load()['auto']:
                self.next_quota = tid
                if not self.auto_task or self.auto_task.done():
                    self.cancel_continue = False
                    self.auto_task = asyncio.create_task(self.auto_run())
            elif turn.get('status') == 'completed':
                self.chain.clear()
        elif method in ('thread/closed', 'thread/archived'):
            self.loaded.discard(tid)

    async def auto_run(self):
        while self.next_quota is not None:
            tid, self.next_quota = self.next_quota, None
            await self.auto_switch(tid)

    async def ensure_loaded(self, tid):
        if tid in self.loaded or tid not in self.threads:
            return
        info = self.threads[tid]
        if info['ephemeral']:
            raise ValueError('Hội thoại tạm thời không thể phục hồi sau đổi tài khoản.')
        result = await self.rpc('thread/resume', info['resume'])
        self.remember_thread(info['resume'], result)

    def busy(self):
        return bool(self.active_turns or self.pending or self.server_requests)

    async def switch(self, name):
        async with self.switch_lock:
            if self.busy():
                raise ValueError('Còn tác vụ hoặc yêu cầu phê duyệt đang chờ. Chưa đổi tài khoản.')
            config = self.store.load()
            if name == self.current_account and name == config['active']:
                return
            if name not in config['accounts']:
                raise ValueError('Tài khoản chưa được thêm.')
            self.ready.clear()
            previous = self.current_account or config['active']
            self.quota_snapshot = None
            self.status('Đang chuyển tài khoản…')
            try:
                await self.stop_backend()
                self.store.activate(name)
                self.current_account = name
                self.loaded.clear()
                await self.start_backend(reinitialize=True)
                await self.rpc('account/read', {'refreshToken': False})
                self.emit({'method': 'account/updated', 'params': {'authMode': 'chatgpt'}})
                await self.refresh_quota()
                self.account_epoch = uuid.uuid4().hex
                self.status('Đã chuyển tài khoản.' if self.quota_snapshot else
                            'Đã chuyển tài khoản; quota hiện chưa đọc được.')
            except Exception:
                await self.stop_backend()
                if previous:
                    self.store.activate(previous)
                    self.current_account = previous
                self.loaded.clear()
                await self.start_backend(reinitialize=True)
                self.quota_snapshot = None
                self.account_epoch = uuid.uuid4().hex
                self.emit({'method': 'account/updated', 'params': {'authMode': 'chatgpt'}})
                self.status('Đổi tài khoản thất bại; đã quay về tài khoản trước.')
                raise
            finally:
                self.ready.set()

    async def auto_switch(self, tid):
        # Give the UI time to deliver a user stop or a replacement message.
        await asyncio.sleep(1)
        if self.cancel_continue or not self.store.load()['auto']:
            return
        current = self.store.load()['active']
        self.chain.add(current)
        self.cooldowns[current] = time.time() + 3600
        info = self.threads.get(tid)
        if not info or info['ephemeral'] or info['resume'].get('modelProvider') != 'openai':
            self.status('Không tự phục hồi được loại hội thoại này. Hãy đổi tài khoản thủ công.')
            return
        candidates = [name for name in self.store.load()['accounts']
                      if name not in self.chain and self.cooldowns.get(name, 0) < time.time()]
        if not candidates:
            self.status('Không còn tài khoản khác sẵn sàng. Đã dừng, không lặp vô hạn.')
            return
        if self.active_turns or self.pending or self.server_requests:
            self.status('Đã hết quota; còn tác vụ khác đang chạy nên chưa đổi tài khoản.')
            return
        try:
            await self.switch(candidates[0])
            if self.cancel_continue or not self.store.load()['auto']:
                return
            self.ready.clear()
            try:
                await self.ensure_loaded(tid)
                prior = self.last_turn.get(tid, {})
                params = {k: copy.deepcopy(v) for k, v in prior.items() if k in TURN_KEYS}
                params.update(threadId=tid, input=[{'type': 'text', 'text': CONTINUE,
                                                   'text_elements': []}])
                # Carry forward effective sandbox and approval settings explicitly.
                params.setdefault('sandboxPolicy', info['sandbox'])
                for key in ('approvalPolicy', 'approvalsReviewer'):
                    params.setdefault(key, info['resume'][key])
                await self.rpc('turn/start', params)
                self.last_turn[tid] = params
                self.status('Đã đổi tài khoản và gửi yêu cầu tiếp tục hội thoại.')
            finally:
                self.ready.set()
        except Exception:
            self.status('Tự chuyển/tiếp tục thất bại. Hãy xem Codex và đổi thủ công; không tự thử lặp.')

    async def client(self, msg):
        method = msg.get('method')
        if method in ('turn/interrupt', 'turn/start', 'account/logout', 'account/login/start'):
            self.cancel_continue = True
        await self.ready.wait()
        if method == 'initialize':
            self.init = copy.deepcopy(msg.get('params') or {})
        if method in ('turn/start', 'turn/steer'):
            if method == 'turn/start':
                active = self.store.load().get('active')
                if active and active != self.current_account and not self.busy():
                    await self.switch(active)
                self.chain.clear()
            tid = (msg.get('params') or {}).get('threadId')
            await self.ensure_loaded(tid)
        if method and 'id' in msg:
            self.pending[msg['id']] = msg
        elif not method and 'id' in msg:
            self.server_requests.discard(msg['id'])
        await self.write(msg)

    async def control(self, reader, writer):
        try:
            data = json.loads(await asyncio.wait_for(reader.readline(), 5))
            if data.get('action') == 'can-switch':
                if not self.init:
                    raise ValueError('Codex chưa khởi tạo xong ở một cửa sổ.')
                if self.busy():
                    raise ValueError('Còn tác vụ hoặc yêu cầu phê duyệt đang chờ ở một cửa sổ khác. Chưa đổi tài khoản.')
            elif data.get('action') == 'switch':
                if not self.init:
                    raise ValueError('Codex chưa khởi tạo xong.')
                self.cancel_continue = True
                await self.switch(data['name'])
            elif data.get('action') == 'quota':
                async with self.switch_lock:
                    if not self.init or not self.ready.is_set():
                        raise ValueError('Codex chưa sẵn sàng đọc quota.')
                    await self.refresh_quota()
            elif data.get('action') == 'quota-all':
                from .quotas import collect_all
                async with self.switch_lock:
                    if not self.init or not self.ready.is_set():
                        raise ValueError('Codex chưa sẵn sàng đọc quota.')
                    all_quotas = await collect_all(self.store, self.refresh_quota)
            elif data.get('action') != 'status':
                raise ValueError('Lệnh không được hỗ trợ.')
            answer = {'ok': True, **self.store.status(running=True)}
            if data.get('action') == 'quota-all':
                answer['allQuotas'] = all_quotas
        except Exception as exc:
            answer = {'ok': False, 'error': str(exc) if isinstance(exc, ValueError)
                      else 'Không hoàn tất được yêu cầu.'}
        writer.write((json.dumps(answer) + '\n').encode())
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    async def run(self):
        socket_path = self.store.control_socket()
        socket_path.unlink(missing_ok=True)
        server = await asyncio.start_unix_server(self.control, path=socket_path)
        os.chmod(socket_path, 0o600)
        loop = asyncio.get_running_loop()
        task = asyncio.current_task()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, task.cancel)
        try:
            await self.start_backend()
            self.status('Sẵn sàng.')
            reader = asyncio.StreamReader(limit=64 * 1024 * 1024)
            protocol = asyncio.StreamReaderProtocol(reader)
            await loop.connect_read_pipe(lambda: protocol, os.fdopen(os.dup(0), 'rb', buffering=0))
            while line := await reader.readline():
                msg = None
                try:
                    msg = json.loads(line)
                    await self.client(msg)
                except ValueError as exc:
                    if isinstance(msg, dict) and 'id' in msg:
                        self.emit({'id': msg['id'], 'error': {'code': -32602, 'message': str(exc)}})
        finally:
            self.closing = True
            if self.auto_task:
                self.auto_task.cancel()
                await asyncio.gather(self.auto_task, return_exceptions=True)
            server.close()
            await server.wait_closed()
            await self.stop_backend()
            socket_path.unlink(missing_ok=True)
            others = [p for p in self.store.control_sockets() if p != socket_path]
            if not others:
                self.status('Đã đóng.', running=False)
