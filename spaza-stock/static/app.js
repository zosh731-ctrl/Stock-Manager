const $ = s => document.querySelector(s);
const R = c => 'R' + (c / 100).toFixed(2);
const toCents = v => Math.round(parseFloat(v) * 100);
const h = (tag, props = {}, ...kids) => { const e = document.createElement(tag); Object.assign(e, props); e.append(...kids); return e; };
let me, products = [], cart = new Map(), editing = null, toastT;

async function api(url, method = 'GET', body) {
  const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'fetch' }, body: body && JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && url !== '/api/login') { showLogin(); throw new Error(d.error); }
  if (!r.ok) throw new Error(d.error || 'Something went wrong.');
  return d;
}
function toast(t) { $('#toast').textContent = t; clearTimeout(toastT); toastT = setTimeout(() => $('#toast').textContent = '', 3500); }
const run = fn => (...a) => fn(...a).catch(e => toast(e.message));

function showLogin() { me = null; $('#app').hidden = true; $('#login').hidden = false; }
async function boot() {
  try { me = await api('/api/me'); } catch { return showLogin(); }
  $('#login').hidden = true; $('#app').hidden = false;
  $('#who').textContent = `${me.username} (${me.role})`;
  document.querySelectorAll('.owner').forEach(e => e.hidden = me.role !== 'owner');
  const tabs = [['sell', 'Sell'], ['stock', 'Stock'], ['sales', 'Sales'], ['reports', 'Reports', 1], ['team', 'Team', 1]]
    .filter(t => !t[2] || me.role === 'owner');
  $('#tabs').replaceChildren(...tabs.map(([id, label]) => h('button', { id: 't-' + id, textContent: label, onclick: () => go(id) })));
  await loadProducts(); go('sell');
}
function go(id) {
  document.querySelectorAll('.view').forEach(v => v.classList.toggle('on', v.id === 'v-' + id));
  document.querySelectorAll('#tabs button').forEach(b => b.setAttribute('aria-current', b.id === 't-' + id));
  ({ sales: loadSales, reports: loadReports, team: loadTeam, stock: loadProducts, sell: loadProducts }[id] || (() => {}))();
}

$('#loginForm').onsubmit = async e => {
  e.preventDefault(); $('#lerr').textContent = '';
  try { await api('/api/login', 'POST', { username: $('#lu').value, password: $('#lp').value }); $('#lp').value = ''; boot(); }
  catch (x) { $('#lerr').textContent = x.message; }
};
$('#logout').onclick = async () => { await api('/api/logout', 'POST'); cart.clear(); showLogin(); };

// products + sell
async function loadProducts() { products = await api('/api/products'); renderPick(); renderStock(); renderCart(); }
function renderPick() {
  const term = $('#search').value.trim().toLowerCase();
  $('#pick').replaceChildren(...products.filter(p => p.name.toLowerCase().includes(term)).map(p => {
    const b = h('button', { disabled: p.stock <= (cart.get(p.id) || 0), onclick: () => { cart.set(p.id, (cart.get(p.id) || 0) + 1); renderPick(); renderCart(); } },
      h('span', { textContent: p.name }), h('span', { className: 'mute', textContent: `${R(p.price_cents)} · ${p.stock} left` }));
    return h('li', {}, b);
  }));
}
$('#search').oninput = renderPick;
function renderCart() {
  let total = 0;
  const lines = [...cart].map(([id, n]) => {
    const p = products.find(x => x.id === id); if (!p) return null; total += n * p.price_cents;
    const step = d => () => { const v = n + d; v < 1 ? cart.delete(id) : cart.set(id, Math.min(v, p.stock)); renderPick(); renderCart(); };
    return h('li', {}, h('span', { textContent: `${p.name} · ${R(p.price_cents)}` }),
      h('span', { className: 'qty' }, h('button', { textContent: '−', onclick: step(-1), ariaLabel: 'Fewer' }), String(n), h('button', { textContent: '+', onclick: step(1), ariaLabel: 'More' })));
  }).filter(Boolean);
  $('#cart').replaceChildren(...(lines.length ? lines : [h('li', { className: 'mute', textContent: 'Tap a product to add it.' })]));
  $('#total').textContent = R(total); $('#charge').disabled = !lines.length;
}
$('#charge').onclick = run(async () => {
  const items = [...cart].map(([product_id, qty]) => ({ product_id, qty }));
  const s = await api('/api/sales', 'POST', { items });
  cart.clear(); toast(`Sale recorded: ${R(s.total_cents)}`); await loadProducts();
});

// stock table
function renderStock() {
  const owner = me.role === 'owner', low = products.filter(p => p.low);
  $('#lowbanner').hidden = !low.length;
  $('#lowbanner').textContent = `Low stock: ${low.map(p => `${p.name} (${p.stock})`).join(', ')}`;
  const head = ['Product', 'Category', 'Price', 'In stock', ...(owner ? ['Cost', ''] : [])];
  const rows = products.map(p => h('tr', { className: p.low ? 'low' : '' },
    h('td', { textContent: p.name }), h('td', { textContent: p.category || '' }), h('td', { textContent: R(p.price_cents) }),
    h('td', { textContent: p.stock + (p.low ? ' low' : '') }),
    ...(owner ? [h('td', { textContent: R(p.cost_cents) }), h('td', {}, h('div', { className: 'row' },
      h('button', { textContent: 'Add stock', onclick: run(() => adjust(p)) }),
      h('button', { textContent: 'Edit', onclick: () => openForm(p) }),
      h('button', { className: 'danger', textContent: 'Delete', onclick: run(() => del(p)) })))] : [])));
  $('#ptable').replaceChildren(h('thead', {}, h('tr', {}, ...head.map(t => h('th', { textContent: t })))), h('tbody', {}, ...rows));
}
async function adjust(p) {
  const v = prompt(`${p.name}: quantity received? (use a negative number to correct a miscount)`); if (v === null) return;
  const n = parseInt(v, 10); if (!n) return toast('Enter a whole number.');
  await api(`/api/products/${p.id}/stock`, 'POST', { qty_change: n, reason: n > 0 ? 'restock' : 'adjustment' }); toast('Stock updated.'); loadProducts();
}
async function del(p) {
  if (!confirm(`Delete ${p.name}?`)) return;
  const r = await api(`/api/products/${p.id}`, 'DELETE');
  toast(r.archived ? 'Hidden, because it has sales history.' : 'Deleted.'); loadProducts();
}
function openForm(p) {
  editing = p; $('#ptitle').textContent = p ? 'Edit product' : 'Add product'; $('#perr').textContent = '';
  $('#f-name').value = p?.name || ''; $('#f-cat').value = p?.category || ''; $('#f-sku').value = p?.sku || '';
  $('#f-cost').value = p ? (p.cost_cents / 100).toFixed(2) : ''; $('#f-price').value = p ? (p.price_cents / 100).toFixed(2) : '';
  $('#f-re').value = p?.reorder_level ?? 5; $('#f-open').value = 0; $('#f-open-wrap').hidden = !!p; $('#pdlg').showModal();
}
$('#addp').onclick = () => openForm(null);
$('#pcancel').onclick = () => $('#pdlg').close();
$('#pform').onsubmit = async e => {
  e.preventDefault();
  const body = { name: $('#f-name').value, category: $('#f-cat').value, sku: $('#f-sku').value, cost_cents: toCents($('#f-cost').value),
    price_cents: toCents($('#f-price').value), reorder_level: +$('#f-re').value, stock: +$('#f-open').value };
  try { await api(editing ? `/api/products/${editing.id}` : '/api/products', editing ? 'PUT' : 'POST', body); $('#pdlg').close(); toast('Saved.'); loadProducts(); }
  catch (x) { $('#perr').textContent = x.message; }
};

// sales, reports, team
const loadSales = run(async () => {
  const rows = await api('/api/sales');
  $('#slist').replaceChildren(...(rows.length ? rows.map(s => h('li', {}, h('span', {}, h('strong', { textContent: R(s.total_cents) }), ` ${s.items}`),
    h('span', { className: 'mute', textContent: `${s.created_at.slice(5, 16)} · ${s.cashier}` }))) : [h('li', { className: 'mute', textContent: 'No sales yet.' })]));
});
const loadReports = run(async () => {
  const r = await api('/api/reports');
  const card = (v, l) => h('div', { className: 'card' }, h('b', { textContent: v }), h('span', { textContent: l }));
  $('#cards').replaceChildren(card(R(r.today.revenue), 'Sales today'), card(R(r.today.profit), 'Profit today'), card(String(r.today.sales), 'Sales recorded'), card(R(r.stock_value_cents), 'Stock value at cost'));
  $('#top').replaceChildren(...(r.top.length ? r.top.map(t => h('li', {}, t.name, h('span', { className: 'mute', textContent: `${t.qty} sold · ${R(t.revenue)}` }))) : [h('li', { className: 'mute', textContent: 'No sales this week.' })]));
});
const loadTeam = run(async () => {
  const us = await api('/api/users');
  $('#ulist').replaceChildren(...us.map(u => h('li', {}, `${u.username} (${u.role})`,
    u.id === me.id ? h('span', { className: 'mute', textContent: 'You' }) : h('button', { className: 'danger', textContent: 'Remove', onclick: run(async () => { if (confirm(`Remove ${u.username}?`)) { await api(`/api/users/${u.id}`, 'DELETE'); loadTeam(); } }) }))));
});
$('#uform').onsubmit = run(async e => {
  e.preventDefault();
  await api('/api/users', 'POST', { username: $('#nu').value, password: $('#np').value, role: $('#nr').value });
  $('#uform').reset(); toast('Person added.'); loadTeam();
});
boot();
