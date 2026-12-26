const timeZone = 'Asia/Ho_Chi_Minh';
const clock = new Intl.DateTimeFormat('en-GB', {
  timeZone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
});
const calendar = new Intl.DateTimeFormat('en-GB', {
  timeZone, day: '2-digit', month: '2-digit'
});

function formatReset(seconds, weekly = false) {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds <= 0) return '—';
  const date = new Date(seconds * 1000);
  if (!Number.isFinite(date.getTime())) return '—';
  return weekly ? `${calendar.format(date)} ${clock.format(date)}` : clock.format(date);
}

function bucketText(label, bucket, weekly = false) {
  const used = bucket?.usedPercent;
  const remaining = typeof used === 'number' && Number.isFinite(used)
    ? `${Math.round(Math.max(0, Math.min(100, 100 - used)))}%` : '—';
  return `${label}  ${remaining}  ↻ ${formatReset(bucket?.resetsAt, weekly)}`;
}

function quotaRows(data, currentActive) {
  const active = currentActive ?? data?.active;
  return (data?.accounts || []).map(account => {
    const quota = account.quota?.account === account.name ? account.quota : null;
    const snapshot = quota?.rateLimitsByLimitId?.codex || quota?.rateLimits;
    const details = `${bucketText('5h', snapshot?.primary)}    |    ${bucketText('Weekly', snapshot?.secondary, true)}`;
    return {
      label: `${account.name === active ? '$(check)' : '$(account)'} ${account.maskedEmail || 'Chưa có email'}`,
      description: `${account.name}${account.name === active ? ' · đang dùng' : ''}`,
      detail: account.error ? `${details} · Chưa đọc được quota` : details,
      alwaysShow: true
    };
  });
}

function showQuotaPicker(vscode, run, read, onClose = () => {}) {
  const picker = vscode.window.createQuickPick();
  const refresh = {iconPath: new vscode.ThemeIcon('refresh'), tooltip: 'Làm mới tất cả tài khoản'};
  picker.title = 'Quota tất cả tài khoản';
  picker.placeholder = 'Quota còn lại · ↻ thời gian reset · giờ Việt Nam';
  picker.matchOnDescription = true;
  picker.matchOnDetail = true;
  picker.buttons = [refresh];
  let latest = read('quota-all.json', null);
  const active = () => read('switcher.json', {}).active;
  picker.items = quotaRows(latest, active());
  if (latest) picker.placeholder = `Lần đọc trước ${formatReset(latest.updatedAt)} · đang cập nhật…`;
  let disposed = false;
  let loading = false;
  async function load() {
    if (loading || disposed) return;
    loading = true;
    picker.busy = true;
    picker.title = 'Quota tất cả tài khoản · đang cập nhật…';
    try {
      const data = JSON.parse(await run(['quota-all']));
      if (disposed) return;
      latest = data;
      picker.items = quotaRows(data, active());
      picker.placeholder = `Quota còn lại · cập nhật ${formatReset(data.updatedAt)} · giờ Việt Nam`;
      picker.title = 'Quota tất cả tài khoản';
    } catch {
      if (!disposed) {
        picker.title = 'Quota tất cả tài khoản · chưa cập nhật được';
        picker.placeholder = latest
          ? `Dữ liệu lúc ${formatReset(latest.updatedAt)} · bấm ↻ để thử lại`
          : 'Chưa đọc được · kiểm tra mạng/đăng nhập; sau cập nhật hãy Reload Window';
      }
    } finally {
      loading = false;
      if (!disposed) picker.busy = false;
    }
  }
  const button = picker.onDidTriggerButton(() => { void load(); });
  const hidden = picker.onDidHide(() => {
    disposed = true;
    onClose();
    button.dispose();
    hidden.dispose();
    picker.dispose();
  });
  picker.show();
  void load();
  return picker;
}

module.exports = {formatReset, quotaRows, showQuotaPicker};
