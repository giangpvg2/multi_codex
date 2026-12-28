import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from .store import ROOT, Store, atomic_json, auth_identity, copy_private, valid_auth


def request_socket(socket_path, data, timeout=90):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(timeout)
        client.connect(str(socket_path))
        client.sendall((json.dumps(data) + '\n').encode())
        result = json.loads(client.makefile().readline())
    if not result.get('ok'):
        raise ValueError(result.get('error', 'Không hoàn tất được yêu cầu.'))
    return result


def live_sockets(store):
    active = []
    for path in store.control_sockets():
        try:
            request_socket(path, {'action': 'status'}, timeout=3)
            active.append(path)
        except (ConnectionRefusedError, FileNotFoundError, OSError, json.JSONDecodeError):
            if path.parent == store.controls:
                path.unlink(missing_ok=True)
    return active


def request(store, data):
    timeout = (max(90, len(store.load()['accounts']) * 35)
               if data.get('action') == 'quota-all' else 90)
    sockets = live_sockets(store)
    if not sockets:
        raise FileNotFoundError('Không có cửa sổ Codex Switcher nào đang chạy.')
    return request_socket(sockets[0], data, timeout=timeout)


def setup(store):
    original = store.source_home()
    source = original / 'config.toml'
    target = store.runtime / 'config.toml'
    if source.exists() and not target.exists():
        copy_private(source, target)
    # Share skills/rules read through the normal filesystem; keep sessions/auth/DBs isolated.
    for name in ('skills', 'rules', 'AGENTS.md', 'plugins'):
        source, target = original / name, store.runtime / name
        if source.exists() and not target.exists():
            target.symlink_to(source, target_is_directory=source.is_dir())
    user_dir = store.user_data_dir()
    settings = user_dir / 'User/settings.json'
    config = json.loads(settings.read_text()) if settings.exists() else {}
    config.update({'chatgpt.cliExecutable': store.launcher(),
                   'chatgpt.openOnStartup': True,
                   'security.workspace.trust.enabled': True})
    atomic_json(settings, config)
    print('Đã tạo vùng chạy riêng. Đăng nhập hiện tại của bản editor gốc được giữ nguyên.')


def main():
    commands = {'setup', 'add', 'import-current', 'switch', 'remove', 'list', 'auto', 'open', 'status', 'quota', 'quota-all'}
    # The official extension invokes this executable as if it were its CLI.
    if 'app-server' in sys.argv[1:] and not any(
            x in sys.argv for x in ('generate-ts', 'generate-json-schema', 'daemon', 'proxy')):
        from .proxy import Proxy
        store = Store()
        args = ['-c', 'cli_auth_credentials_store="file"', *sys.argv[1:]]
        try:
            asyncio.run(Proxy(store, args).run())
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        except Exception as exc:
            detail = str(exc) if isinstance(exc, ValueError) else (
                'không khởi động được. Xem trạng thái trong trình quản lý.')
            print(f'Codex Switcher: {detail}', file=sys.stderr)
            sys.exit(1)
        return
    if len(sys.argv) > 1 and sys.argv[1] not in commands and sys.argv[1] not in ('-h', '--help'):
        store = Store()
        binary = store.binary()
        os.execve(binary, [binary, *sys.argv[1:]], store.env())
    parser = argparse.ArgumentParser(description='Codex Account Switcher — local Linux prototype')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('setup')
    for command in ('add', 'import-current', 'switch', 'remove'):
        cmd = sub.add_parser(command)
        cmd.add_argument('name')
    sub.add_parser('list')
    auto = sub.add_parser('auto')
    auto.add_argument('mode', choices=['on', 'off'])
    launch = sub.add_parser('open')
    launch.add_argument('project', nargs='?')
    sub.add_parser('status')
    sub.add_parser('quota')
    sub.add_parser('quota-all')
    args = parser.parse_args()
    store = Store()
    try:
        if args.command == 'setup':
            setup(store)
        elif args.command == 'import-current':
            source = store.source_home() / 'auth.json'
            if not valid_auth(source):
                raise ValueError('Không thấy đăng nhập ChatGPT dạng file. Dùng lệnh add thay thế.')
            target = store.account_home(args.name) / 'auth.json'
            if target.exists():
                raise ValueError('Tên này đã có phiên đăng nhập. Dùng tên khác.')
            copy_private(source, target)
            store.register(args.name)
            store.status(message='Đã nhập tài khoản hiện tại.')
            print('Đã lưu tài khoản hiện tại vào vùng riêng; không đăng xuất bản gốc.')
        elif args.command == 'add':
            home = store.account_home(args.name)
            config = store.load()
            if args.name == config['active']:
                raise ValueError('Tài khoản này đang hoạt động. Hãy chọn tên mới.')
            print('Đăng nhập tài khoản cần thêm trong trình duyệt. Nếu trình duyệt chọn nhầm, '
                  'hãy chọn dùng tài khoản khác.', flush=True)
            result = subprocess.run([store.binary(), '-c', 'cli_auth_credentials_store="file"',
                                     'login'], env=store.env(home))
            if result.returncode:
                raise ValueError('Chưa đăng nhập xong; có thể chạy lại lệnh add.')
            # Prevent multiple labels for the same account/user (quota would be identical).
            identity = auth_identity(home / 'auth.json')
            for name in config['accounts']:
                if name != args.name:
                    if auth_identity(store.account_home(name) / 'auth.json') == identity:
                        raise ValueError('Tài khoản này đã được thêm dưới tên khác.')
            store.register(args.name)
            store.status(message='Đã thêm tài khoản.')
            print('Đã thêm tài khoản. Không cần đăng nhập lại mỗi lần chuyển.')
        elif args.command == 'list':
            config = store.load()
            for name in config['accounts']:
                print(('* ' if name == config['active'] else '  ') + name)
        elif args.command == 'switch':
            sockets = live_sockets(store)
            if sockets:
                for sock in sockets:
                    request_socket(sock, {'action': 'can-switch'})
                for sock in sockets:
                    request_socket(sock, {'action': 'switch', 'name': args.name})
            else:
                store.save_active()
                store.activate(args.name)
                store.status(message='Đã chọn tài khoản cho lần mở tới.')
            print('Đã chuyển tài khoản.')
        elif args.command == 'remove':
            store.remove(args.name)
            store.status(message='Đã xóa tài khoản.')
            print('Đã xóa tài khoản.')
        elif args.command == 'auto':
            config = store.load()
            if args.mode == 'on' and len(config['accounts']) < 2:
                raise ValueError('Cần thêm ít nhất hai tài khoản trước khi bật tự chuyển.')
            config['auto'] = args.mode == 'on'
            store.save(config)
            store.status(message='Đã bật tự chuyển.' if config['auto'] else 'Đã tắt tự chuyển.')
            print('Auto: ' + args.mode)
        elif args.command == 'open':
            project = Path(args.project).expanduser().resolve() if args.project else None
            if project and not project.is_dir():
                raise ValueError('Đường dẫn dự án không phải thư mục.')
            setup(store)
            cmd = [store.code(), '--reuse-window', '--user-data-dir', str(store.user_data_dir()),
                   '--extensions-dir', str(store.extensions_dir())]
            if project:
                cmd.append(str(project))
            subprocess.Popen(cmd, env=store.env(), stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            print(f'Đã mở {store.editor_label()} Switcher. Trong Codex hãy bắt đầu hội thoại trong dự án này.')
        elif args.command == 'quota':
            result = request(store, {'action': 'quota'})
            print(json.dumps(result.get('quota'), ensure_ascii=False, indent=2))
        elif args.command == 'quota-all':
            if live_sockets(store):
                result = request(store, {'action': 'quota-all'})['allQuotas']
            else:
                from .quotas import collect_all
                result = asyncio.run(collect_all(store))
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == 'status':
            path = store.root / 'status.json'
            value = json.loads(path.read_text()) if path.exists() else store.status()
            print(json.dumps(value, ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError):
        # Never dump an exception containing credentials or a raw server response.
        exc = sys.exc_info()[1]
        print(str(exc) if isinstance(exc, ValueError) else
              'Không hoàn tất được thao tác. Kiểm tra thư mục và phiên đăng nhập.', file=sys.stderr)
        sys.exit(1)
