import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from codex_switcher.store import ROOT


class InstallerTests(unittest.TestCase):
    def test_install_and_reinstall_in_paths_with_spaces_preserve_state(self):
        self.check_install('vscode')

    def test_antigravity_install_and_reinstall_preserve_state(self):
        self.check_install('antigravity')

    def check_install(self, editor):
        with tempfile.TemporaryDirectory(prefix='multi codex installer ') as tmp:
            base = Path(tmp)
            state = base / 'state'
            state.mkdir()
            original = {'accounts': [], 'active': None, 'auto': False, 'custom': 'keep'}
            (state / 'switcher.json').write_text(json.dumps(original))
            source_home = base / 'empty codex home'
            source_home.mkdir()
            prefix = base / 'app with spaces and $literal'
            bin_dir = base / 'bin with spaces'
            extensions = base / 'extensions'
            vendor = extensions / 'openai.chatgpt-fixture/bin/linux-x86_64/codex'
            vendor.parent.mkdir(parents=True)
            vendor.write_text('#!/bin/sh\nexit 0\n')
            vendor.chmod(0o755)
            fake_code = base / 'fake code'
            log = base / 'code-calls.jsonl'
            fake_code.write_text('#!' + sys.executable + '\n' +
                'import json,sys\nfrom pathlib import Path\n' +
                'with Path(' + repr(str(log)) + ').open("a") as out: out.write(json.dumps(sys.argv[1:])+"\\n")\n' +
                'if "--list-extensions" in sys.argv: print("openai.chatgpt")\n')
            fake_code.chmod(0o755)
            env = dict(os.environ, MULTI_CODEX_PYTHON=sys.executable,
                       CODEX_SWITCHER_HOME=str(state), CODEX_SWITCHER_SOURCE_HOME=str(source_home))
            script = 'install-antigravity.sh' if editor == 'antigravity' else 'install.sh'
            command = ['bash', str(ROOT / script), '--prefix', str(prefix), '--state-dir', str(state),
                       '--bin-dir', str(bin_dir), '--extensions-dir', str(extensions),
                       '--code', str(fake_code), '--no-desktop']
            for _ in range(2):
                result = subprocess.run(command, env=env, text=True, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(json.loads((state / 'switcher.json').read_text()), original)
                command_name = 'multi-codex-antigravity' if editor == 'antigravity' else 'multi-codex'
                launcher = bin_dir / command_name
                self.assertTrue(launcher.is_symlink())
                installed = subprocess.run([str(launcher), 'list'], env=env,
                                           capture_output=True, text=True, timeout=10)
                self.assertEqual(installed.returncode, 0, installed.stderr)
                metadata = json.loads((state / 'install.json').read_text())
                self.assertEqual(metadata['editor'], editor)
                self.assertEqual(metadata['launcher'], str(prefix / command_name))
                settings = json.loads((state / editor / 'User/settings.json').read_text())
                self.assertEqual(settings['chatgpt.cliExecutable'], metadata['launcher'])
                with zipfile.ZipFile(prefix / 'codex-account-switcher-local.vsix') as archive:
                    self.assertIn('extension/quota-picker.js', archive.namelist())
                    javascript = archive.read('extension/extension.js').decode()
                    self.assertNotIn(str(ROOT), javascript)
                self.assertFalse((prefix / 'accounts').exists())
                self.assertFalse((prefix / 'runtime').exists())
            calls = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual(sum('--install-extension' in call for call in calls), 2)


if __name__ == '__main__':
    unittest.main()
