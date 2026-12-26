'use strict';

const $ = selector => document.querySelector(selector);
const app = $('#app'), dialog = $('dialog');
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const icon = name => `<svg aria-hidden="true"><use href="/icons.svg#${name}"/></svg>`;
const brand = `<div class="brand">${icon('square-terminal')}Codex Bundle</div>`;
let key = sessionStorage.getItem('admin') || '';
let records = [], scanning = false, timer;

async function request(action, payload = {}) {
  const response = await fetch('/api/' + action, {
    method: 'POST', body: JSON.stringify(payload),
    headers: {'Content-Type': 'application/json', 'X-Lab-Admin': key}
  });
  if (action === 'export') {
    const type = response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase();
    if (response.ok && type === 'application/zip') return response.blob();
    if (type !== 'application/json') {
      throw Error(`配置下载失败，服务器返回异常响应（HTTP ${response.status}）`);
    }
  }
  const result = await response.json();
  if (!response.ok || action === 'export') {
    if (response.status === 403) login();
    throw Error(result.error || '操作失败');
  }
  return result;
}

function login() {
  sessionStorage.removeItem('admin');
  if (dialog.open) dialog.close();
  key = '';
  records = [];
  app.innerHTML = `<main class="gate">${brand}<form>
    <h1>管理台登录</h1><label>管理密钥<input type="password" required autofocus autocomplete="current-password"></label>
    <button class="primary">${icon('key-round')}进入管理台</button></form></main>`;
  $('form').onsubmit = async event => {
    event.preventDefault();
    key = $('input').value.trim();
    await refresh();
  };
}

function showTable() {
  app.innerHTML = `<header><div>${brand}
    <span id="source"></span>
    <button class="plain" type="button" id="logout" title="退出登录" aria-label="退出登录">${icon('log-out')}</button>
    </div></header>
    <main><div class="title"><h1>人员与账号</h1><span id="sync" aria-live="polite"></span>
    <button id="refresh" class="plain" title="重新扫描" aria-label="重新扫描">${icon('refresh-cw')}</button>
    <button id="history">${icon('history')}操作记录</button></div>
    <div class="tools"><div id="filters" role="group" aria-label="绑定状态"></div>
    <label class="search">${icon('search')}<input type="search" aria-label="搜索" placeholder="搜索账号、姓名或备注"></label></div>
    <div class="inventory"><table><thead><tr>
    <th>账号</th><th>姓名</th><th>启用日期</th><th>备注</th><th>操作</th>
    </tr></thead><tbody></tbody></table><div id="empty" hidden></div></div></main>`;
  $('#logout').onclick = login;
  $('#refresh').onclick = refresh;
  $('#history').onclick = showHistory;
  $('input[type=search]').oninput = rows;
  $('#filters').onclick = event => {
    const button = event.target.closest('button');
    if (!button) return;
    $('#filters [aria-pressed=true]').setAttribute('aria-pressed', 'false');
    button.setAttribute('aria-pressed', 'true');
    rows();
  };
  $('tbody').onclick = event => {
    const button = event.target.closest('button');
    if (!button) return;
    const row = records[button.closest('tr').dataset.index];
    if (button.dataset.action === 'export') downloadConfig(row, button);
    else change(row, button.dataset.action);
  };
}

async function refresh() {
  if (scanning || dialog.open) return;
  scanning = true;
  const session = key;
  const button = $('#refresh') || $('.gate button');
  if (button) button.disabled = true;
  try {
    const result = await request('overview');
    if (session !== key) return;
    sessionStorage.setItem('admin', key);
    if (!$('#filters')) showTable();
    $('#source').textContent = result.source;
    $('#sync').textContent = '上次扫描 ' + new Date().toLocaleTimeString('zh-CN', {hour12:false});
    records = result.items;
    const selected = $('#filters [aria-pressed=true]')?.dataset.status || 'all';
    const bound = records.filter(x => x.member).length;
    $('#filters').innerHTML = [['all','全部',records.length],['bound','已绑定',bound],['free','未绑定',records.length-bound]]
      .map(([value,label,n]) => `<button data-status="${value}" aria-pressed="${selected===value}">${label}<span>${n}</span></button>`).join('');
    $('output').hidden = true;
    rows();
  } catch (err) {
    if (!$('#filters') && !$('.gate')) login();
    notify(err.message);
  } finally {
    if (button) button.disabled = false;
    scanning = false;
  }
}

function rows() {
  const status = $('#filters [aria-pressed=true]').dataset.status;
  const query = $('input[type=search]').value.trim().toLowerCase();
  const body = $('tbody');
  body.innerHTML = records.map((r,index) => {
    if (status !== 'all' && Boolean(r.member) !== (status === 'bound')) return '';
    if (![r.profile, r.member, r.note].some(x => x?.toLowerCase().includes(query))) return '';
    const download = r.missing ? '' : `<button class="plain" data-action="export"
      title="下载 version.json ZIP" aria-label="下载 ${esc(r.profile)} 的 version.json ZIP">${icon('download')}</button>`;
    const actions = r.member ?
      `${r.missing?'':'<button data-action="edit" class="text">编辑</button>'}
       <button data-action="unbind" class="plain danger" title="解除绑定" aria-label="解除绑定">${icon('unlink')}</button>` :
      `<button data-action="bind" class="text">${icon('user-plus')}绑定人员</button>`;
    return `<tr data-index="${index}">
      <td><strong>${esc(r.profile)}</strong>${r.missing?' <small class="missing">目录缺失</small>':''}</td>
      <td>${r.member ? esc(r.member) : '<span class="muted">未绑定</span>'}</td>
      <td>${esc(r.start_date) || '–'}</td>
      <td class="note">${esc(r.note) || '–'}</td><td>${actions}${download}</td></tr>`;
  }).join('');
  $('#empty').hidden = !!body.children.length;
  $('#empty').textContent = records.length ? '没有匹配的账号' : '未扫描到 profile';
}

function notify(message) {
  clearTimeout(timer);
  $('output').textContent = message;
  $('output').hidden = false;
  timer = setTimeout(() => $('output').hidden = true, 4500);
}

async function downloadConfig(row, button) {
  button.disabled = true;
  try {
    const blob = await request('export', {profile:row.profile});
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = row.profile + '-config.zip';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  } catch (error) {
    notify(error.message);
  } finally {
    button.disabled = false;
  }
}

const actions = {bind:'绑定', edit:'编辑', unbind:'解绑', export:'导出配置'};
function historyRow(event) {
  const {previous, current, action, profile, stamp} = event;
  const changes = action === 'export' ? '' : [['member','姓名'], ['start_date','启用日期'], ['note','备注']]
    .map(([field, label]) => {
      const from = previous?.[field] || '', to = current?.[field] || '';
      if (from === to && field !== 'member') return '';
      const value = action === 'edit' && from !== to
        ? `<span class="muted">${esc(from) || '空'}</span> → ${esc(to) || '空'}`
        : esc(to || from);
      return `<div><span class="field">${label}</span><span>${value}</span></div>`;
    }).join('');
  const time = new Date(stamp).toLocaleString('zh-CN',{hour12:false});
  return `<li><div class="event-head"><strong>${esc(profile)}</strong>
    <span class="event-type ${action}">${actions[action]}</span><time>${time}</time></div>
    <div class="changes">${changes}</div></li>`;
}

function showHistory() {
  dialog.innerHTML = `<section class="history">
    <div class="history-head"><h2 id="history-title">操作记录</h2>
    <button class="plain" title="关闭" aria-label="关闭">${icon('x')}</button></div>
    <div class="history-tools"><label class="search">${icon('search')}
      <input type="search" aria-label="搜索操作记录" placeholder="搜索账号或姓名" maxlength="128"></label>
      <select aria-label="操作类型"><option value="">全部操作</option>
        ${Object.entries(actions).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}
      </select></div>
    <div class="history-body"><ol></ol><p role="status"></p><button class="more" hidden>加载更多</button></div>
  </section>`;
  const panel = $('.history');
  const input = panel.querySelector('input'), select = panel.querySelector('select');
  const list = panel.querySelector('ol'), message = panel.querySelector('p');
  const more = panel.querySelector('.more');
  let cursor = '', debounce, revision = 0;
  async function load(append = false) {
    const current = ++revision;
    more.hidden = true;
    if (!append) {
      list.replaceChildren();
      list.parentElement.scrollTop = 0;
      cursor = '';
    }
    message.textContent = '加载中…';
    try {
      const result = await request('history', {
        action:select.value, query:input.value.trim(), before:cursor
      });
      if (current !== revision || !panel.isConnected) return;
      list.insertAdjacentHTML('beforeend', result.items.map(historyRow).join(''));
      message.textContent = list.childElementCount ? '' :
        (input.value.trim() || select.value ? '没有匹配的记录' : '暂无操作记录');
      cursor = result.before;
      more.hidden = !cursor;
    } catch (error) {
      if (current === revision) message.textContent = error.message;
    }
  }
  input.oninput = () => {
    revision++;
    more.hidden = true;
    clearTimeout(debounce);
    debounce = setTimeout(load, 200);
  };
  select.onchange = () => { clearTimeout(debounce); load(); };
  more.onclick = () => load(true);
  panel.querySelector('button').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    clearTimeout(debounce);
    panel.remove();
    dialog.removeAttribute('aria-labelledby');
  }, {once:true});
  dialog.setAttribute('aria-labelledby','history-title');
  dialog.showModal();
  load();
}

function change(row, action) {
  const unbind = action === 'unbind';
  const today = new Date().toLocaleDateString('sv-SE');
  const start = action === 'bind' ? today : row.start_date;
  const title = {bind:'绑定人员', edit:'编辑人员', unbind:'解除绑定'}[action];
  dialog.innerHTML = `<form><h2>${title}</h2><p>${esc(row.profile)}</p>
    ${unbind ? `<p>确认解除 ${esc(row.member)} 的绑定？</p>` :
      `<label>姓名<input required autofocus name="member" maxlength="48" value="${esc(row.member)}"></label>
      <label>启用日期<input type="date" name="start_date" value="${esc(start)}"></label>
      <label>备注<textarea name="note" maxlength="500" rows="3">${esc(row.note)}</textarea></label>`}
    <div role="alert"></div><div class="bottom"><button type="button">取消</button>
    <button type="submit" class="primary ${unbind?'remove':''}">${unbind?'确认解绑':'保存'}</button></div></form>`;
  dialog.querySelector('[type=button]').onclick = () => dialog.close();
  const form = dialog.querySelector('form');
  form.onsubmit = async event => {
    event.preventDefault();
    const submit = form.querySelector('[type=submit]');
    submit.disabled = true;
    try {
      await request(action, {profile:row.profile, version:String(row.updated ?? ''), ...Object.fromEntries(new FormData(form))});
      dialog.close();
      await refresh();
    } catch (err) {
      form.querySelector('[role=alert]').textContent = err.message;
    } finally {
      submit.disabled = false;
    }
  };
  dialog.showModal();
}

if (key) refresh(); else login();
setInterval(() => {
  if (key && !document.hidden && $('#filters')) refresh();
}, 60000);
document.addEventListener('visibilitychange', () => {
  if (key && !document.hidden && $('#filters')) refresh();
});
