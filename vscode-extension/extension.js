const vscode = require('vscode');
const cp = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {showQuotaPicker} = require('./quota-picker');

const antigravity = /antigravity/i.test(vscode.env.appName);
const editorSuffix = antigravity ? '-antigravity' : '';
const stateRoot = process.env.CODEX_SWITCHER_HOME ||
  path.join(os.homedir(), '.local/share/codex-account-switcher' + editorSuffix);

function resolveLauncher() {
  const configured = vscode.workspace.getConfiguration('codexSwitcher').get('launcherPath');
  const candidates = [configured, process.env.CODEX_SWITCHER_LAUNCHER,
    read('install.json', {}).launcher, path.join(os.homedir(), '.local/bin/multi-codex' + editorSuffix)];
  const executable = candidates.find(candidate => candidate && fs.existsSync(candidate));
  if (!executable) throw new Error(`Chạy bash install${editorSuffix}.sh để cài Multi Codex trước, rồi Reload Window.`);
  return executable;
}

function run(args) {
  return new Promise((resolve, reject) => {
    const launcher = resolveLauncher();
    cp.execFile(launcher, args, {timeout: args[0] === 'quota-all' ? 300000 : 95000}, (error, stdout, stderr) => {
      if (error) reject(new Error(stderr.trim() || 'Không hoàn tất được thao tác.'));
      else resolve(stdout.trim());
    });
  });
}

function read(name, fallback) {
  try { return JSON.parse(fs.readFileSync(path.join(stateRoot, name), 'utf8')); }
  catch { return fallback; }
}

function quotaText(quota, active) {
  if (!quota || quota.account !== active) return 'Quota: chưa có số mới';
  const snapshot = quota.rateLimitsByLimitId?.codex || quota.rateLimits;
  const format = bucket => {
    if (!bucket || typeof bucket.usedPercent !== 'number') return null;
    const minutes = bucket.windowDurationMins;
    const window = minutes === 300 ? '5 giờ' : minutes === 10080 ? 'tuần' : `${minutes ?? '?'} phút`;
    return `${window}: còn ${Math.max(0, Math.min(100, 100 - bucket.usedPercent))}%`;
  };
  return [format(snapshot?.primary), format(snapshot?.secondary)].filter(Boolean).join(' · ')
    || 'Quota: chưa có số mới';
}

function activate(context) {
  const bar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 70);
  bar.command = 'codexSwitcher.menu';
  let previousMessage = '';
  const isolated = process.env.CODEX_HOME === path.join(stateRoot, 'runtime');
  let previousEpoch = read('status.json', {}).accountEpoch;
  let reloading = false;
  let quotaPicker;
  const showAllQuotas = () => {
    if (quotaPicker) { quotaPicker.show(); return; }
    quotaPicker = showQuotaPicker(vscode, run, read, () => { quotaPicker = undefined; });
  };
  context.subscriptions.push(vscode.commands.registerCommand('codexSwitcher.quotas', showAllQuotas));
  context.subscriptions.push({dispose: () => quotaPicker?.dispose()});
  const update = () => {
    const config = read('switcher.json', {accounts: [], auto: false});
    const state = read('status.json', {});
    bar.text = isolated ? `$(account) ${config.active || 'Chưa có tài khoản'} · Auto ${config.auto ? 'ON' : 'OFF'}`
                        : '$(account) Codex Switcher';
    bar.tooltip = isolated ? `${state.message || 'Quản lý tài khoản Codex'}\n${quotaText(state.quota, config.active)}`
                          : 'Mở dự án trong cửa sổ Switcher';
    bar.show();
    if (isolated && state.accountEpoch && state.accountEpoch !== previousEpoch) {
      const hadEpoch = Boolean(previousEpoch);
      previousEpoch = state.accountEpoch;
      if (hadEpoch && !reloading) {
        reloading = true;
        // Codex's /wham/usage REST query has a host-wide cache. Its RPC quota
        // notification alone does not invalidate that cache after account changes.
        // Reload webviews only; the extension host/backend and running task stay alive.
        vscode.commands.executeCommand('workbench.action.webview.reloadWebviewAction')
          .catch(() => vscode.window.showInformationMessage(
            'Đã đổi tài khoản. Chạy Developer: Reload Webviews để làm mới quota trong Codex.'))
          .finally(() => { reloading = false; });
      }
    }
    if (isolated && state.message && state.message !== previousMessage) {
      previousMessage = state.message;
      if (/thất bại|Không còn|chưa đổi|Không tự/.test(state.message))
        vscode.window.showWarningMessage(`Codex Switcher: ${state.message}`);
    }
  };
  const open = async () => {
    let project = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
    if (!project) {
      const selected = await vscode.window.showOpenDialog({canSelectFolders: true, canSelectFiles: false,
                                                          canSelectMany: false, openLabel: 'Mở dự án'});
      project = selected?.[0]?.fsPath;
    }
    if (project) await run(['open', project]);
  };
  context.subscriptions.push(vscode.commands.registerCommand('codexSwitcher.open', () =>
    open().catch(e => vscode.window.showErrorMessage(e.message))));
  context.subscriptions.push(vscode.commands.registerCommand('codexSwitcher.menu', async () => {
    try {
      if (!isolated) { await open(); return; }
      const config = read('switcher.json', {accounts: [], auto: false});
      const state = read('status.json', {});
      const options = [
        {label: '$(list-unordered) Xem quota tất cả tài khoản', action: 'quota-all'},
        {label: '$(dashboard) Đọc lại quota tài khoản hiện tại', action: 'quota',
         description: quotaText(state.quota, config.active)},
        {label: '$(folder-opened) Mở thư mục dự án khác', action: 'folder'},
        {label: '$(add) Thêm tài khoản', action: 'add'},
        {label: '$(trash) Xóa tài khoản', action: 'remove'},
        {label: `$(sync) ${config.auto ? 'Tắt' : 'Bật'} tự chuyển khi hết quota`, action: 'auto'},
        ...config.accounts.map(name => ({label: `${name === config.active ? '$(check)' : '$(account)'} ${name}`,
                                         action: 'switch', name}))
      ];
      const pick = await vscode.window.showQuickPick(options, {title: 'Codex Switcher — bản thử nghiệm'});
      if (!pick) return;
      if (pick.action === 'quota-all') {
        showAllQuotas();
      } else if (pick.action === 'quota') {
        const text = await vscode.window.withProgress({location: vscode.ProgressLocation.Notification,
          title: 'Đang đọc quota từ Codex…'}, () => run(['quota']));
        const quota = JSON.parse(text);
        vscode.window.showInformationMessage(`${config.active} — ${quotaText(quota, config.active)}`);
      } else if (pick.action === 'folder') {
        const selected = await vscode.window.showOpenDialog({canSelectFolders: true,
          canSelectFiles: false, canSelectMany: false, openLabel: 'Mở dự án'});
        if (selected?.[0]) await vscode.commands.executeCommand('vscode.openFolder', selected[0], false);
      } else if (pick.action === 'add') {
        const name = await vscode.window.showInputBox({prompt: 'Tên gợi nhớ (ví dụ acc2)',
          validateInput: s => /^[a-zA-Z0-9_-]{1,40}$/.test(s) ? null : 'Dùng 1–40 chữ, số, - hoặc _.'});
        if (!name) return;
        const terminal = vscode.window.createTerminal({name: `Đăng nhập ${name}`,
          shellPath: resolveLauncher(), shellArgs: ['add', name]});
        terminal.show();
      } else if (pick.action === 'remove') {
        if (!config.accounts.length) {
          vscode.window.showInformationMessage('Chưa có tài khoản nào để xóa.');
          return;
        }
        const target = await vscode.window.showQuickPick(
          config.accounts.map(name => ({
            label: `${name === config.active ? '$(check)' : '$(account)'} ${name}`,
            description: name === config.active ? 'đang dùng' : '',
            name
          })),
          {title: 'Chọn tài khoản cần xóa'}
        );
        if (!target) return;
        if (target.name === config.active && config.accounts.length > 1) {
          vscode.window.showWarningMessage('Hãy chuyển sang tài khoản khác trước khi xóa tài khoản đang dùng.');
          return;
        }
        const confirm = await vscode.window.showWarningMessage(
          `Xóa tài khoản "${target.name}" khỏi Codex Switcher?`,
          {modal: true},
          'Xóa'
        );
        if (confirm !== 'Xóa') return;
        await run(['remove', target.name]);
        vscode.window.showInformationMessage(`Đã xóa tài khoản ${target.name}.`);
      } else if (pick.action === 'auto') {
        await run(['auto', config.auto ? 'off' : 'on']);
      } else {
        await vscode.window.withProgress({location: vscode.ProgressLocation.Notification,
          title: 'Đang chuyển tài khoản Codex…'}, () => run(['switch', pick.name]));
      }
      update();
    } catch (e) { vscode.window.showErrorMessage(e.message); }
  }));
  const timer = setInterval(update, 2000);
  context.subscriptions.push(bar, {dispose: () => clearInterval(timer)});
  update();
}

module.exports = {activate};
