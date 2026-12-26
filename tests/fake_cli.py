#!/usr/bin/env python3
"""Offline protocol fixture. No real credentials or model requests."""
import json
import os
import sys
from pathlib import Path

home = Path(os.environ['CODEX_HOME'])
account = json.loads((home / 'auth.json').read_text())['tokens']['account_id']
mode = os.environ.get('FAKE_MODE', 'quota')
trace = Path(os.environ['FAKE_TRACE'])


def emit(value):
    print(json.dumps(value), flush=True)


def thread_result():
    return {'thread': {'id': 'thread-1'}, 'cwd': '/tmp/project', 'model': 'fake',
            'modelProvider': 'openai', 'approvalPolicy': 'on-request',
            'approvalsReviewer': 'user',
            'sandbox': {'type': 'workspaceWrite', 'writableRoots': ['/tmp/project'],
                        'networkAccess': False, 'excludeTmpdirEnvVar': True,
                        'excludeSlashTmp': True}}


for line in sys.stdin:
    msg = json.loads(line)
    method, params = msg.get('method'), msg.get('params', {})
    with trace.open('a') as f:
        f.write(json.dumps({'account': account, 'method': method, 'params': params}) + '\n')
    if 'id' not in msg:
        continue
    result = {}
    if method in ('thread/start', 'thread/resume'):
        result = thread_result()
    elif method == 'account/read':
        result = {'account': {'type': 'chatgpt', 'email': account + '.person@example.test', 'planType': 'plus'}}
    elif method == 'turn/start':
        result = {'turn': {'id': 'turn-' + account, 'status': 'inProgress', 'items': []}}
    elif method == 'account/rateLimits/read':
        if mode == 'quota-read-error' and account == 'beta':
            emit({'id': msg['id'], 'error': {'code': -32603, 'message': 'fixture quota unavailable'}})
            continue
        snapshot = {'limitId': 'codex', 'primary': {
            'usedPercent': 80 if account == 'alpha' else 5,
            'windowDurationMins': 300, 'resetsAt': 2000000000}, 'secondary': None}
        result = {'accountId': 'alpha' if mode == 'wrong-quota-account' else account,
                  'rateLimits': snapshot, 'rateLimitsByLimitId': {'codex': snapshot}}
    emit({'id': msg['id'], 'result': result})
    if method == 'turn/start':
        turn = {'id': 'turn-' + account, 'items': [], 'status': 'inProgress'}
        emit({'method': 'turn/started', 'params': {'threadId': 'thread-1', 'turn': turn}})
        fail = account == 'alpha' or mode == 'all-quota'
        if fail:
            code = 'unauthorized' if mode == 'auth-error' else 'usageLimitExceeded'
            error = {'message': 'fixture error', 'codexErrorInfo': code}
            emit({'method': 'error', 'params': {'threadId': 'thread-1', 'turnId': turn['id'],
                                               'error': error, 'willRetry': False}})
            turn.update(status='failed', error=error)
        else:
            turn.update(status='completed', error=None)
        emit({'method': 'turn/completed', 'params': {'threadId': 'thread-1', 'turn': turn}})
