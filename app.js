'use strict';
// Obscura Studio front end. Content from websites is only ever inserted with
// textContent / attributes, never parsed as HTML.
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="csrf-token"]').content;
const OP_NAMES = {text: 'متن', markdown: 'مارک‌داون', links: 'لینک‌ها', html: 'کد HTML',
  screenshot: 'عکس صفحه', assets: 'فایل‌های صفحه', eval: 'جاوااسکریپت'};
const state = {result: null, view: 'table', running: false, stopped: false, history: [], timer: null};

async function api(route, data = {}) {
  let response;
  try {
    response = await fetch('/api/' + route, {
      method: 'POST', credentials: 'omit', redirect: 'error',
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': token},
      body: JSON.stringify(data)
    });
  } catch {
    throw new Error('ارتباط با برنامه قطع شد. پنجرهٔ سیاه برنامه را بررسی کنید یا start.cmd را دوباره اجرا کنید.');
  }
  const value = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(value.error || 'درخواست انجام نشد.');
  return value;
}

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else node.setAttribute(key, value);
  }
  for (const child of children) if (child != null) node.append(child);
  return node;
}

const selectedOp = () => document.querySelector('input[name="op"]:checked').value;
function setStatus(text, busy = false) { $('status').textContent = text; $('status').classList.toggle('busy', busy); }
function show(...nodes) { $('output').replaceChildren(...nodes); $('output').scrollTop = 0; }
function formatBytes(n) { return n < 1024 ? n + ' بایت' : n < 1048576 ? (n / 1024).toFixed(1) + ' کیلوبایت' : (n / 1048576).toFixed(2) + ' مگابایت'; }

function readOptions() {
  const num = id => $(id).value === '' ? null : Number($(id).value);
  return {
    wait_until: $('wait_until').value, timeout: num('timeout'), wait: num('wait'),
    selector: $('selector').value.trim(), user_agent: $('user_agent').value.trim(), proxy: $('proxy').value.trim(),
    stealth: $('stealth').checked, obey_robots: $('obey_robots').checked, script: $('script').value
  };
}

// ---------------------------------------------------------------- rendering

function renderResult() {
  const r = state.result;
  const isList = Array.isArray(r.items);
  $('views').hidden = !isList;
  $('filter').hidden = !isList || state.view !== 'table';
  for (const b of $('views').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.view === state.view));

  if (r.image) {
    show(el('div', {class: 'shot'}, el('img', {src: r.image, alt: 'عکس صفحهٔ ' + (r.title || r.final_url)})));
  } else if (isList && state.view === 'table') {
    renderTable(r.items, $('filter').value);
  } else if (!r.text.trim()) {
    show(el('div', {class: 'empty'}, el('p', {class: 'empty-title', text: 'خروجی خالی بود.'}),
      el('p', {text: 'صفحه چیزی برای این نوع خروجی نداشت. «صبر تا» را روی «قطع کامل شبکه» بگذارید یا مکث بعد از بارگذاری را بیشتر کنید.'})));
  } else {
    const code = ['html', 'links', 'assets', 'eval'].includes(r.operation);
    show(el('pre', {class: code ? 'code' : '', dir: code ? 'ltr' : 'auto', text: r.text}));
  }
}

function renderTable(items, query) {
  const q = query.trim().toLowerCase();
  const rows = items.map((it, i) => [i, it]).filter(([, it]) => !q || it.href.toLowerCase().includes(q) || it.text.toLowerCase().includes(q));
  const isAssets = state.result.operation === 'assets';
  const body = el('tbody');
  for (const [i, it] of rows.slice(0, 3000)) {
    const safe = /^https?:\/\//i.test(it.href);
    let label = it.href;
    try { label = decodeURI(it.href); } catch { /* malformed escape: show as-is */ }
    const link = safe ? el('a', {href: it.href, target: '_blank', rel: 'noopener noreferrer', text: label}) : document.createTextNode(label);
    body.append(el('tr', {}, el('td', {class: 'n', text: String(i + 1)}), el('td', {dir: 'auto', text: it.text || '—'}), el('td', {class: 'href'}, link)));
  }
  const head = el('thead', {}, el('tr', {}, el('th', {text: '#'}), el('th', {text: isAssets ? 'نوع' : 'متن لینک'}), el('th', {text: 'نشانی'})));
  if (!rows.length) return show(el('div', {class: 'empty'}, el('p', {class: 'empty-title', text: items.length ? 'موردی با این جست‌وجو پیدا نشد.' : 'این صفحه لینکی نداشت.'})));
  show(el('table', {class: 'links'}, head, body));
}

function renderMeta(r) {
  const dl = $('meta');
  dl.replaceChildren();
  const add = (k, v, ltr) => { dl.append(el('dt', {text: k}), el('dd', {class: ltr ? 'ltr' : '', dir: ltr ? 'ltr' : 'auto', text: v})); };
  if (r.title) add('عنوان', r.title);
  let shownUrl = r.final_url;
  try { shownUrl = decodeURI(r.final_url); } catch { /* keep the encoded form */ }
  add('نشانی نهایی', shownUrl, true);
  add('نوع', OP_NAMES[r.operation]);
  if (Array.isArray(r.items)) add('تعداد', r.items.length.toLocaleString('fa-IR'));
  add('حجم', formatBytes(r.bytes));
  add('زمان', (r.elapsed_ms / 1000).toLocaleString('fa-IR', {maximumFractionDigits: 1}) + ' ثانیه');
  if (r.demo) add('حالت', 'آزمایشی؛ دادهٔ ساختگی');
  for (const w of r.warnings.slice(0, 3)) add('هشدار', w, true);
  $('meta-panel').hidden = false;
  $('command').textContent = r.command;
  $('command-panel').hidden = false;
}

function renderFailure(message) {
  const [summary, ...rest] = message.split('\n\n');
  show(el('div', {class: 'failure'}, el('h3', {text: 'صفحه گرفته نشد'}), el('p', {text: summary}),
    rest.length ? el('pre', {text: rest.join('\n\n')}) : null));
}

function addHistory(url, op, ok) {
  state.history.unshift({url, op, ok});
  state.history = state.history.slice(0, 8);
  const list = $('history');
  list.replaceChildren(...state.history.map(h => {
    const btn = el('button', {type: 'button', class: h.ok ? '' : 'bad', title: 'دوباره پر کردن فرم'},
      el('span', {class: 'h-url', text: h.url}), el('span', {class: 'h-op', text: OP_NAMES[h.op]}));
    btn.addEventListener('click', () => { $('url').value = h.url; document.querySelector(`input[name="op"][value="${h.op}"]`).checked = true; syncOp(); $('url').focus(); });
    return el('li', {}, btn);
  }));
  $('history-panel').hidden = false;
}

// ---------------------------------------------------------------- actions

function setRunning(on) {
  state.running = on;
  $('aperture').classList.toggle('open', on);
  $('run').disabled = on || state.stopped;
  $('cancel').hidden = !on;
  $('copy').disabled = on || !state.result;
  $('save').disabled = on || !state.result;
  clearInterval(state.timer);
  if (on) {
    const start = Date.now();
    state.timer = setInterval(() => setStatus('در حال گرفتن صفحه… ' + Math.floor((Date.now() - start) / 1000).toLocaleString('fa-IR') + ' ثانیه', true), 500);
  }
}

$('form').addEventListener('submit', async event => {
  event.preventDefault();
  if (state.running) return;
  let url = $('url').value.trim();
  if (!url) return $('url').focus();
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(url)) { url = 'https://' + url; $('url').value = url; }
  const op = selectedOp();
  state.result = null; $('saved').textContent = '';
  setRunning(true);
  setStatus('در حال گرفتن صفحه…', true);
  show(el('div', {class: 'projecting'}, el('strong', {text: 'Obscura دارد صفحه را باز می‌کند'}), el('p', {class: 'url', text: url}),
    el('p', {text: 'صفحه‌های سنگین ممکن است تا چند ده ثانیه طول بکشند.'})));
  try {
    state.result = await api('run', {url, operation: op, options: readOptions()});
    state.view = 'table'; $('filter').value = '';
    renderResult(); renderMeta(state.result);
    setStatus(OP_NAMES[op] + ' آماده است');
    addHistory(url, op, true);
  } catch (error) {
    renderFailure(error.message);
    setStatus('ناموفق');
    if (!/لغو شد/.test(error.message)) addHistory(url, op, false);
  } finally {
    setRunning(false);
  }
});

$('cancel').addEventListener('click', () => { api('cancel').catch(() => {}); setStatus('در حال لغو…', true); });

$('views').addEventListener('click', event => {
  const view = event.target.dataset && event.target.dataset.view;
  if (view && state.result) { state.view = view; renderResult(); }
});
$('filter').addEventListener('input', () => state.result && renderTable(state.result.items, $('filter').value));

async function copyText(text, button) {
  try { await navigator.clipboard.writeText(text); } catch { return setStatus('کپی ممکن نشد'); }
  const old = button.textContent; button.textContent = 'کپی شد'; setTimeout(() => { button.textContent = old; }, 1400);
}
$('copy').addEventListener('click', () => {
  const r = state.result; if (!r) return;
  copyText(r.image ? r.final_url : Array.isArray(r.items) && state.view === 'table' ? r.items.map(i => i.href).join('\n') : r.text, $('copy'));
});
$('copy-command').addEventListener('click', () => copyText($('command').textContent, $('copy-command')));

$('save').addEventListener('click', async () => {
  if (!state.result) return;
  $('saved').classList.remove('err');
  try {
    if (!$('folder-path').dataset.set) await chooseFolder();
    if (!$('folder-path').dataset.set) return;
    const value = await api('save', {id: state.result.id});
    $('saved').textContent = 'ذخیره شد: ' + value.path;
  } catch (error) { $('saved').classList.add('err'); $('saved').textContent = error.message; }
});

function showFolder(folder) {
  $('folder-path').textContent = folder || 'هنوز انتخاب نشده';
  if (folder) $('folder-path').dataset.set = '1'; else delete $('folder-path').dataset.set;
  $('open-folder').disabled = !folder;
}
async function chooseFolder() {
  $('folder').disabled = true; $('folder').textContent = 'پنجرهٔ ویندوز را ببینید…';
  try { showFolder((await api('folder')).folder); }
  catch (error) { $('saved').classList.add('err'); $('saved').textContent = error.message; }
  finally { $('folder').disabled = false; $('folder').textContent = 'انتخاب پوشه'; }
}
$('folder').addEventListener('click', chooseFolder);
$('open-folder').addEventListener('click', () => api('open-folder').catch(e => { $('saved').textContent = e.message; }));

$('stop').addEventListener('click', async () => {
  if (!confirm('برنامه خاموش شود؟ برای استفادهٔ دوباره باید start.cmd را اجرا کنید.')) return;
  try { const v = await api('stop'); state.stopped = true; setRunning(false); setStatus(v.message);
    $('engine').textContent = 'خاموش'; $('engine').dataset.state = 'bad'; } catch (e) { setStatus(e.message); }
});

function syncOp() { $('script-box').hidden = selectedOp() !== 'eval'; }
$('ops').addEventListener('change', syncOp);

// ---------------------------------------------------------------- start-up

(async () => {
  try {
    const s = await api('status');
    const engine = $('engine');
    if (s.demo) { engine.textContent = 'حالت آزمایشی، بدون اینترنت'; engine.dataset.state = 'demo'; }
    else if (s.version) { engine.textContent = s.version; engine.dataset.state = 'ok'; engine.title = s.path; }
    else { engine.textContent = 'obscura.exe پیدا نشد'; engine.dataset.state = 'bad'; }
    if (!s.screenshot) document.querySelector('input[value="screenshot"]').closest('label').hidden = true;
    $('timeout').value = s.timeout; $('proxy').value = s.proxy || '';
    showFolder(s.folder);
  } catch (error) {
    $('engine').textContent = 'برنامه در دسترس نیست'; $('engine').dataset.state = 'bad';
    renderFailure(error.message);
  }
  syncOp();
  $('url').focus();
})();
