#!/usr/bin/env python3
"""Per-user Linux installer. Does not import or publish authentication files."""
import argparse
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def atomic_text(path, content, mode=0o755):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as output:
            output.write(content)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def copy_app(destination):
    files = [ROOT / 'switcher', ROOT / 'install.sh', ROOT / 'install-antigravity.sh', ROOT / 'README.md']
    for directory, patterns in (('codex_switcher', ('*.py',)),
                                ('vscode-extension', ('*.js', '*.json')),
                                ('scripts', ('package_extension.py', 'install.py'))):
        for pattern in patterns:
            files.extend((ROOT / directory).glob(pattern))
    for source in files:
        target = destination / source.relative_to(ROOT)
        atomic_text(target, source.read_text(), 0o755 if os.access(source, os.X_OK) else 0o644)


def desktop_quote(value):
    # Desktop Entry Exec has its own quoting, independent of shell quoting.
    escaped = str(value).replace('\\', '\\\\').replace('"', '\\"')
    escaped = escaped.replace('`', '\\`').replace('$', '\\$').replace('%', '%%')
    return '"' + escaped + '"'


def find_editor(editor, explicit):
    if explicit:
        return shutil.which(explicit)
    names = ['code'] if editor == 'vscode' else ['antigravity', 'antigravity-ide',
             '/opt/antigravity-ide/bin/antigravity-ide', '/usr/share/antigravity/bin/antigravity']
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def editor_product(code):
    for parent in list(Path(code).resolve().parents)[:3]:
        path = parent / 'resources/app/product.json'
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            pass
    return {}


def main():
    parser = argparse.ArgumentParser(description='Cài Multi Codex cho tài khoản Linux hiện tại; không cần sudo.')
    parser.add_argument('--editor', choices=['vscode', 'antigravity'], default='vscode')
    parser.add_argument('--prefix', type=Path,
                        help='Thư mục mã ứng dụng đã cài')
    parser.add_argument('--state-dir', type=Path, help='Thư mục dữ liệu/đăng nhập riêng')
    parser.add_argument('--bin-dir', type=Path, default=Path.home() / '.local/bin',
                        help='Thư mục đặt lệnh multi-codex')
    parser.add_argument('--extensions-dir', type=Path)
    parser.add_argument('--code', default=os.environ.get('MULTI_CODEX_CODE'),
                        help='Lệnh hoặc đường dẫn CLI của editor đã chọn')
    parser.add_argument('--no-desktop', action='store_true', help='Không tạo mục trong menu ứng dụng')
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        parser.exit(1, 'Cần Python 3.11 trở lên (có thể đặt MULTI_CODEX_PYTHON=/đường/dẫn/python3.11).\n')
    if platform.system() != 'Linux' or platform.machine() not in ('x86_64', 'AMD64'):
        parser.exit(1, 'Bộ cài hiện hỗ trợ Linux x86_64.\n')
    label = 'Antigravity' if args.editor == 'antigravity' else 'VS Code'
    suffix = '-antigravity' if args.editor == 'antigravity' else ''
    code = find_editor(args.editor, args.code)
    if not code:
        parser.exit(1, f'Không tìm thấy CLI {label}. Truyền --code /đường/dẫn/cli-editor.\n')

    from codex_switcher.store import Store, atomic_json

    state = args.state_dir or Path.home() / ('.local/share/codex-account-switcher' + suffix)
    store = Store(state.expanduser().resolve())
    prefix = (args.prefix or Path.home() / ('.local/share/multi-codex' + suffix + '/app')).expanduser().resolve()
    bin_dir = args.bin_dir.expanduser().resolve()
    product = editor_product(code)
    data_folder = product.get('dataFolderName') or ('.antigravity' if suffix else '.vscode')
    extensions = (args.extensions_dir or Path.home() / data_folder / 'extensions').expanduser().resolve()
    if prefix == ROOT:
        parser.exit(1, 'Chọn --prefix khác thư mục mã nguồn đang chạy bộ cài.\n')
    if prefix == store.root or store.root.is_relative_to(prefix) or prefix.is_relative_to(store.root):
        parser.exit(1, 'Thư mục ứng dụng phải tách khỏi thư mục lưu đăng nhập.\n')
    command_name = 'multi-codex' + suffix
    target_bin = bin_dir / command_name
    launcher = prefix / command_name
    if target_bin.exists() or target_bin.is_symlink():
        if not target_bin.is_symlink() or target_bin.resolve() != launcher:
            parser.exit(1, f'{target_bin} đã tồn tại; chọn --bin-dir khác.\n')

    print('Kiểm tra extension Codex chính thức…', flush=True)
    result = subprocess.run([code, '--extensions-dir', str(extensions), '--list-extensions'],
                            check=True, capture_output=True, text=True)
    if 'openai.chatgpt' not in result.stdout.lower().splitlines():
        subprocess.run([code, '--extensions-dir', str(extensions), '--install-extension', 'openai.chatgpt'],
                       check=True)
    # Resolve before changing the active installation, so a missing/incompatible
    # vendor package fails with an actionable message.
    binaries = list(extensions.glob('openai.chatgpt-*/bin/linux-x86_64/codex'))
    if not binaries:
        parser.exit(1, 'Không tìm thấy CLI Codex Linux x86_64 trong extension OpenAI vừa cài.\n')

    print('Cài ứng dụng và launcher…', flush=True)
    copy_app(prefix)
    wrapper = ('#!/bin/sh\n# multi_codex launcher\n'
               'export CODEX_SWITCHER_HOME=' + shlex.quote(str(store.root)) + '\n'
               'export CODEX_SWITCHER_EDITOR=' + shlex.quote(args.editor) + '\n'
               'exec ' + shlex.quote(sys.executable) + ' ' + shlex.quote(str(prefix / 'switcher')) + ' "$@"\n')
    atomic_text(launcher, wrapper)
    bin_dir.mkdir(parents=True, exist_ok=True)
    if not target_bin.is_symlink():
        target_bin.symlink_to(launcher)

    metadata = {'editor': args.editor, 'launcher': str(launcher), 'code': code, 'extensionsDir': str(extensions),
                'appDir': str(prefix), 'python': sys.executable}
    atomic_json(store.root / 'install.json', metadata)
    env = dict(os.environ, CODEX_SWITCHER_HOME=str(store.root), CODEX_SWITCHER_EDITOR=args.editor)
    subprocess.run([sys.executable, str(prefix / 'switcher'), 'setup'], env=env, check=True)

    print('Đóng gói và cài extension quản lý…', flush=True)
    subprocess.run([sys.executable, str(prefix / 'scripts/package_extension.py')], check=True)
    subprocess.run([code, '--extensions-dir', str(extensions), '--install-extension',
                    str(prefix / 'codex-account-switcher-local.vsix'), '--force'], check=True)

    if not args.no_desktop:
        data_home = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
        desktop = data_home / ('applications/codex-account-switcher' + suffix + '.desktop')
        desktop_name = 'Codex Switcher — Antigravity' if suffix else 'Codex Switcher'
        icon = product.get('applicationName') or ('antigravity' if suffix else 'visual-studio-code')
        content = ('[Desktop Entry]\nType=Application\nName=' + desktop_name + '\n'
                   'Comment=' + label + ' with multiple saved Codex accounts\n'
                   'Exec=' + desktop_quote(launcher) + ' open\n'
                   'Icon=' + icon + '\nTerminal=false\nCategories=Development;IDE;\n')
        atomic_text(desktop, content)

    print('\nĐã cài xong. Không cần giữ thư mục clone để chạy ứng dụng.')
    print('Lệnh: ' + str(target_bin))
    if not store.load()['accounts']:
        print('Đăng nhập lần đầu:')
        print('  ' + shlex.quote(str(target_bin)) + ' add acc1')
        print('  ' + shlex.quote(str(target_bin)) + ' add acc2')
        print('  ' + shlex.quote(str(target_bin)) + ' auto on')
    print('Mở dự án: ' + shlex.quote(str(target_bin)) + ' open /duong/dan/du-an')
    print(f'Nếu {label} đang mở: Ctrl+Shift+P → Developer: Reload Window một lần.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print('Cài đặt chưa hoàn tất. Kiểm tra quyền thư mục, CLI editor và kết nối mạng.', file=sys.stderr)
        # Do not print environment, credentials or raw subprocess payloads.
        sys.exit(1)
