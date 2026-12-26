import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from codex_switcher.quotas import collect_all, mask_email, snapshot
from codex_switcher.store import ROOT, Store, atomic_json


def fake_auth(name):
    return {'tokens': {'account_id': name, 'access_token': 'fake-access',
                       'refresh_token': 'fake-refresh'}}


class IdentityTests(unittest.TestCase):
    def test_masks_both_local_part_and_domain(self):
        self.assertEqual(mask_email('nguyenvana@gmail.com'), 'ng**na@gm**.com')
        self.assertEqual(mask_email('a@x.io'), 'a**@x**.io')
        self.assertEqual(mask_email('abcd@example.com'), 'a**@ex**.com')
        self.assertIsNone(mask_email('not-an-email'))
        self.assertIsNone(mask_email(None))

    def test_rejects_mismatched_account_and_missing_quota(self):
        with self.assertRaises(ValueError):
            snapshot({'accountId': 'different', 'rateLimits': {}}, 'alpha', 'alpha')
        with self.assertRaises(ValueError):
            snapshot({}, 'alpha', 'alpha')


class CollectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_reads_all_accounts_without_switching_and_only_returns_masked_email(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            for name in ('alpha', 'beta'):
                atomic_json(store.account_home(name) / 'auth.json', fake_auth(name))
                store.register(name)
            original = (store.runtime / 'auth.json').read_bytes()
            env = {'CODEX_SWITCHER_REAL_CLI': str(ROOT / 'tests/fake_cli.py'),
                   'FAKE_TRACE': str(Path(tmp) / 'trace.jsonl'), 'FAKE_MODE': 'quota'}
            with patch.dict(os.environ, env):
                result = await collect_all(store)
            self.assertEqual(store.load()['active'], 'alpha')
            self.assertEqual((store.runtime / 'auth.json').read_bytes(), original)
            self.assertEqual([a['name'] for a in result['accounts']], ['alpha', 'beta'])
            self.assertEqual([a['quota']['rateLimits']['primary']['usedPercent']
                              for a in result['accounts']], [80, 5])
            self.assertTrue(all(a['maskedEmail'] and '**' in a['maskedEmail'] for a in result['accounts']))
            serialized = json.dumps(result)
            self.assertNotIn('alpha.person@example.test', serialized)
            self.assertNotIn('fake-access', serialized)
            self.assertNotIn('fake-refresh', serialized)
            self.assertEqual(json.loads((store.root / 'quota-all.json').read_text()), result)

    async def test_one_failed_account_does_not_hide_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            for name in ('alpha', 'beta'):
                atomic_json(store.account_home(name) / 'auth.json', fake_auth(name))
                store.register(name)
            env = {'CODEX_SWITCHER_REAL_CLI': str(ROOT / 'tests/fake_cli.py'),
                   'FAKE_TRACE': str(Path(tmp) / 'trace.jsonl'), 'FAKE_MODE': 'quota-read-error'}
            with patch.dict(os.environ, env):
                result = await collect_all(store)
            self.assertIsNotNone(result['accounts'][0]['quota'])
            self.assertIsNone(result['accounts'][1]['quota'])
            self.assertIsNotNone(result['accounts'][1]['error'])

    async def test_active_account_uses_live_backend_instead_of_another_login_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            atomic_json(store.account_home('alpha') / 'auth.json', fake_auth('alpha'))
            store.register('alpha')
            calls = []

            async def active_reader():
                calls.append(True)
                return {'account': 'alpha', 'fetchedAt': 1, 'rateLimits': {'primary': {'usedPercent': 20}}}

            result = await collect_all(store, active_reader)
            self.assertEqual(calls, [True])
            self.assertEqual(result['accounts'][0]['quota']['rateLimits']['primary']['usedPercent'], 20)


if __name__ == '__main__':
    unittest.main()
