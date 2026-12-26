const assert = require('node:assert/strict');
const {formatReset, quotaRows} = require('../vscode-extension/quota-picker');

const reset = Date.parse('2027-01-02T13:21:00Z') / 1000;
const data = {active: 'alpha', accounts: [{
  name: 'alpha', maskedEmail: 'ng**na@gm**.com', error: null,
  quota: {account: 'alpha', rateLimits: {
    primary: {usedPercent: 62, resetsAt: reset},
    secondary: {usedPercent: 10, resetsAt: reset}
  }}
}, {name: 'beta', maskedEmail: 'an**na@gm**.com', quota: null, error: 'unavailable'}]};

assert.equal(formatReset(reset), '20:21');
assert.equal(formatReset(reset, true), '02/01 20:21');
assert.equal(formatReset(null), '—');
const rows = quotaRows(data);
assert.equal(rows.length, 2);
assert.equal(rows[0].label, '$(check) ng**na@gm**.com');
assert.equal(rows[0].description, 'alpha · đang dùng');
assert.equal(rows[0].detail, '5h  38%  ↻ 20:21    |    Weekly  90%  ↻ 02/01 20:21');
assert.ok(!rows[1].detail.includes('100%'));
assert.ok(rows[1].detail.includes('Chưa đọc được quota'));
assert.ok(!rows[0].label.includes('\n') && !rows[0].detail.includes('\n'));
assert.equal(quotaRows(data, 'beta')[1].label.startsWith('$(check)'), true);
const mismatched = structuredClone(data);
mismatched.accounts[0].quota.account = 'beta';
assert.ok(!quotaRows(mismatched)[0].detail.includes('38%'));
console.log('Quota list: masking, two-line rows, correct remaining percentages, reset timezone and unknown values OK.');
