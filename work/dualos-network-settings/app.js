'use strict';
const $ = id => document.getElementById(id);
let csrf = '', authenticated = false, selected = null, busy = false, timer = null, scanBusy = false;
const errors = {
  authentication_required: '管理会话已过期，请重新登录。', invalid_token: '管理口令不正确。',
  login_rate_limited: '尝试次数过多，请等待一分钟后重试。', invalid_csrf: '页面会话已失效，请刷新页面后重试。',
  invalid_origin: '请求来源不受信任，请使用此设备的网络设置页面。', invalid_host: '请使用提供的网络设置地址。',
  busy: '另一项网络操作正在进行，请等待完成。', scan_busy: '无线设备正在扫描，请稍后重新扫描。',
  scan_timeout: '扫描超时，请重新扫描。', scan_failed: '扫描失败，请检查无线设备状态后重试。',
  scan_required: '网络列表已过期，请重新扫描后选择热点。', unsupported_security: '此热点的认证方式暂不支持。',
  invalid_password: 'Wi-Fi 密码须为 8–63 个可打印 ASCII 字符。', invalid_ssid: '热点名称无效。',
  association_timeout: '热点认证或关联超时，请核对密码与信号。', dhcp_timeout: '已关联热点，但未取得新的 DHCP 地址。',
  dhcp_renew_failed: '无法请求新的 DHCP 地址。', control_unavailable: '无线管理接口暂不可用。',
  control_rejected: '无线设备拒绝本次操作。', control_timeout: '无线管理接口响应超时。',
  storage_failed: '无法保存网络配置，已尝试恢复原连接。', invalid_saved_network: '已保存的网络配置无效，需要管理员检查。',
  saved_network_unavailable: '已记住的热点当前不可用。', shared_confirmation_required: '请确认本次操作会影响两个系统。',
  service_stopping: '服务正在停止，请稍后重新连接。',
  service_unavailable: '网络管理服务暂不可用。', operation_failed: '操作失败，请刷新状态后检查连接。',
  disconnect_failed: '未确认 Wi-Fi 已断开，请检查当前状态。', too_many_sessions: '管理会话过多，请稍后重试。'
};
function message(text, error = false) {
  $('message').textContent = text;
  $('message').className = error ? 'error' : '';
  $('message').hidden = !text;
}
function setAuthenticated(value) {
  authenticated = value;
  $('login-panel').hidden = value;
  $('settings').hidden = !value;
  $('logout').hidden = !value;
  if (!value) {
    clearTimeout(timer);
    $('connect-panel').hidden = true;
    $('wifi-password').value = '';
    selected = null;
  }
}
async function api(path, body) {
  const options = {credentials: 'same-origin', cache: 'no-store'};
  if (body !== undefined) {
    options.method = 'POST';
    options.headers = {'Content-Type': 'application/json', 'X-CSRF-Token': csrf};
    options.body = JSON.stringify(body);
  }
  let response;
  try { response = await fetch(path, options); }
  catch (_) { throw new Error('暂时无法访问管理服务，请确认设备仍在运行。'); }
  const data = await response.json();
  if (!response.ok) {
    if (response.status === 401 && path !== '/api/login') {
      setAuthenticated(false);
      await bootstrap(false);
    }
    throw new Error(errors[data.error] || '请求未完成，请检查输入或刷新页面。');
  }
  return data;
}
function buttons() {
  for (const id of ['scan', 'disconnect', 'reconnect']) $(id).disabled = busy || scanBusy;
  for (const node of $('network-list').querySelectorAll('button')) node.disabled = busy || scanBusy;
  $('connect-form').querySelector('button[type=submit]').disabled = busy || scanBusy;
}
function renderStatus(data) {
  const connected = data.wifi.state === 'COMPLETED';
  $('wifi-state').textContent = connected ? '已关联热点' : ({DISCONNECTED: '已断开', INACTIVE: '未连接', UNAVAILABLE: '接口不可用', SCANNING: '搜索中'}[data.wifi.state] || '连接处理中');
  $('wifi-state').className = 'state' + (connected ? ' connected' : '');
  $('current-ssid').textContent = data.wifi.ssid || '当前未连接 Wi-Fi';
  $('wifi-signal').textContent = Number.isInteger(data.wifi.signal_dbm) ? data.wifi.signal_dbm + ' dBm' : '暂无数据';
  $('wifi-address').textContent = data.wifi_ipv4.join('、') || '未取得地址';
  $('default-interface').textContent = ({wlan0: 'Wi-Fi（wlan0）', eth0: '有线（eth0）'}[data.default_interface] || data.default_interface || '未设置');
  $('remembered').textContent = data.remembered_ssid || '未记住新热点';
  $('ethernet-state').textContent = data.ethernet.carrier ? '网线已连接' : '未检测到网线';
  $('ethernet-state').className = 'state' + (data.ethernet.carrier ? ' connected' : '');
  $('ethernet-address').textContent = data.ethernet.ipv4.join('、') || '未取得地址';
  const op = data.operation;
  busy = ['queued', 'connecting', 'address', 'restoring'].includes(op.state);
  $('operation').hidden = op.state === 'idle';
  $('operation').className = 'operation ' + op.state;
  let text = {queued: '请求已接受，等待执行…', connecting: '正在处理无线连接…', address: '已关联热点，正在确认新的 DHCP 地址…', restoring: '连接未完成，正在恢复原网络…', succeeded: op.action === 'disconnect' ? 'Wi-Fi 已断开。' : '连接已建立并取得地址，互联网连通性尚未验证。'}[op.state];
  if (op.state === 'failed') {
    text = errors[op.error] || '操作失败。';
    if (op.rollback_succeeded === true) text += ' 已恢复原网络。';
    else if (op.rollback_succeeded === false) text += ' 原网络恢复未完全确认，请保留有线维护连接并检查设备。';
  }
  $('operation').textContent = text || '';
  buttons();
}
async function refresh() {
  clearTimeout(timer);
  if (!authenticated) return;
  try { renderStatus(await api('/api/status')); }
  catch (error) { message(error.message, true); }
  if (authenticated) timer = setTimeout(refresh, 3000);
}
function selectNetwork(network) {
  selected = network;
  $('selected-ssid').textContent = network.ssid;
  $('wifi-password').value = '';
  $('confirm-shared').checked = false;
  $('connect-panel').hidden = false;
  $('wifi-password').focus();
  $('connect-panel').scrollIntoView({block: 'nearest'});
}
function renderNetworks(networks) {
  $('network-list').replaceChildren();
  if (!networks.length) {
    const empty = document.createElement('p'); empty.className = 'empty';
    empty.textContent = '没有扫描到可见热点。请靠近热点后重新扫描。';
    $('network-list').append(empty);
  }
  for (const network of networks) {
    const row = document.createElement('div'); row.className = 'network-row';
    const info = document.createElement('div'); info.className = 'network-info';
    const name = document.createElement('div'); name.className = 'network-name'; name.textContent = network.ssid;
    const meta = document.createElement('div'); meta.className = 'network-meta';
    meta.textContent = network.security + ' / ' + network.signal_dbm + ' dBm / ' + network.bssid;
    info.append(name, meta); row.append(info);
    if (network.supported) {
      const button = document.createElement('button'); button.className = 'secondary'; button.textContent = '选择';
      button.type = 'button'; button.setAttribute('aria-label', '连接 ' + network.ssid);
      button.addEventListener('click', () => selectNetwork(network)); row.append(button);
    } else {
      const label = document.createElement('span'); label.className = 'unsupported'; label.textContent = '暂不支持'; row.append(label);
    }
    $('network-list').append(row);
  }
  buttons();
}
async function bootstrap(refreshAfter = true) {
  try {
    const data = await api('/api/session'); csrf = data.csrf;
    $('demo-banner').hidden = !data.demo;
    setAuthenticated(data.authenticated);
    if (data.authenticated && refreshAfter) await refresh();
  } catch (error) { message(error.message, true); }
}
$('login-form').addEventListener('submit', async event => {
  event.preventDefault();
  const button = event.currentTarget.querySelector('button'); button.disabled = true;
  try {
    const data = await api('/api/login', {token: $('admin-token').value}); csrf = data.csrf;
    setAuthenticated(true); message(''); await refresh();
  } catch (error) { message(error.message, true); }
  finally { $('admin-token').value = ''; button.disabled = false; }
});
$('logout').addEventListener('click', async () => {
  try { await api('/api/logout', {}); setAuthenticated(false); message('已退出网络管理。'); await bootstrap(); }
  catch (error) { message(error.message, true); }
});
$('scan').addEventListener('click', async () => {
  scanBusy = true; buttons(); $('scan').textContent = '扫描中…'; message('');
  try { renderNetworks((await api('/api/scan', {})).networks); }
  catch (error) { message(error.message, true); }
  finally { scanBusy = false; $('scan').textContent = '扫描网络'; buttons(); }
});
$('cancel-connect').addEventListener('click', () => { $('connect-panel').hidden = true; $('wifi-password').value = ''; selected = null; });
$('connect-form').addEventListener('submit', async event => {
  event.preventDefault(); if (!selected || busy) return;
  busy = true; buttons(); message('');
  try {
    await api('/api/connect', {bssid: selected.bssid, password: $('wifi-password').value, remember: $('remember').checked, confirm_shared: $('confirm-shared').checked});
    $('connect-panel').hidden = true; await refresh();
  } catch (error) { busy = false; message(error.message, true); }
  finally { $('wifi-password').value = ''; buttons(); }
});
for (const action of ['disconnect', 'reconnect']) {
  $(action).addEventListener('click', async () => {
    const verb = action === 'disconnect' ? '断开' : '重新连接';
    if (!window.confirm(verb + '共享 Wi-Fi 会影响 Android 和 Windows 两个系统。是否继续？')) return;
    busy = true; buttons();
    try { await api('/api/' + action, {confirm_shared: true}); message(''); await refresh(); }
    catch (error) { busy = false; message(error.message, true); buttons(); }
  });
}
bootstrap();
