(() => {
  'use strict';

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const state = {
    token: sessionStorage.getItem('dukaan-admin-token') || '',
    shopId: localStorage.getItem('dukaan-shop-id') || '',
    demo: false,
    view: 'overview',
    summary: null,
    products: [],
    entries: [],
    balances: [],
    stockFilter: 'all',
  };

  const sample = {
    shop: { id: 'demo', name: 'Noor General Store', owner_wa_id: '923001234567', language: 'Urdu' },
    metrics: { sales_today_pkr: '18450', expenses_today_pkr: '3200', product_count: 48, stock_units: '1268', low_stock_count: 4, receivables_pkr: '12800', payables_pkr: '8600' },
    sales_trend: [
      { date: day(-6), amount_pkr: '9200' }, { date: day(-5), amount_pkr: '14700' },
      { date: day(-4), amount_pkr: '11600' }, { date: day(-3), amount_pkr: '18300' },
      { date: day(-2), amount_pkr: '13900' }, { date: day(-1), amount_pkr: '22100' },
      { date: day(0), amount_pkr: '18450' },
    ],
    low_stock_products: [
      { id: 1, name: 'Cooking oil', unit: 'liter', stock: '3', sale_price: '540' },
      { id: 2, name: 'Basmati rice', unit: 'kg', stock: '4', sale_price: '390' },
      { id: 3, name: 'Green tea', unit: 'pack', stock: '2', sale_price: '280' },
      { id: 4, name: 'Milk', unit: 'liter', stock: '0', sale_price: '220' },
    ],
    recent_entries: [
      { id: 1, kind: 'sale', description: 'Sugar · 10 kg', quantity: '10', unit: 'kg', amount_pkr: '1800', created_at: new Date().toISOString() },
      { id: 2, kind: 'purchase', description: 'Cooking oil · 12 liter', quantity: '12', unit: 'liter', amount_pkr: '5640', created_at: new Date(Date.now() - 3600000).toISOString() },
      { id: 3, kind: 'expense', description: 'Electricity bill', amount_pkr: '3200', created_at: new Date(Date.now() - 7200000).toISOString() },
      { id: 4, kind: 'customer_payment', description: 'Payment · Ahmed', amount_pkr: '2500', counterparty: 'Ahmed', created_at: new Date(Date.now() - 12500000).toISOString() },
    ],
  };
  const demoProducts = [
    { id: 1, name: 'Basmati rice', aliases: ['chawal'], unit: 'kg', stock: '4', sale_price: '390', purchase_price: '350' },
    { id: 2, name: 'Cooking oil', aliases: ['oil'], unit: 'liter', stock: '3', sale_price: '540', purchase_price: '490' },
    { id: 3, name: 'Sugar', aliases: ['cheeni'], unit: 'kg', stock: '26', sale_price: '180', purchase_price: '155' },
    { id: 4, name: 'Green tea', aliases: [], unit: 'pack', stock: '2', sale_price: '280', purchase_price: '240' },
    { id: 5, name: 'Milk', aliases: [], unit: 'liter', stock: '0', sale_price: '220', purchase_price: '195' },
    { id: 6, name: 'Wheat flour', aliases: ['atta'], unit: 'kg', stock: '72', sale_price: '145', purchase_price: '130' },
    { id: 7, name: 'Eggs', aliases: ['anday'], unit: 'dozen', stock: '18', sale_price: '360', purchase_price: '315' },
    { id: 8, name: 'Red lentils', aliases: ['masoor'], unit: 'kg', stock: '9', sale_price: '420', purchase_price: '375' },
  ];
  const demoEntries = sample.recent_entries.map((entry, index) => ({
    ...entry, stock_delta: index === 0 ? '-10.000' : index === 1 ? '12.000' : '0.000', counterparty: entry.counterparty || null,
    created_at: entry.created_at,
  }));
  const demoBalances = [
    { counterparty: 'Ahmed Khan', type: 'receivable', balance_pkr: '8500' },
    { counterparty: 'Sana Malik', type: 'receivable', balance_pkr: '4300' },
    { counterparty: 'Raza Wholesale', type: 'payable', balance_pkr: '6200' },
    { counterparty: 'City Foods', type: 'payable', balance_pkr: '2400' },
  ];

  function day(offset) {
    const d = new Date(); d.setDate(d.getDate() + offset);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }
  function escapeHTML(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  }
  function money(value, compact = false) {
    const amount = Number(value || 0);
    return `PKR ${new Intl.NumberFormat('en-PK', { maximumFractionDigits: 0, notation: compact && amount >= 100000 ? 'compact' : 'standard' }).format(amount)}`;
  }
  function niceDate(value) {
    if (!value) return '—';
    const d = new Date(value);
    return d.toLocaleDateString('en-PK', { day: 'numeric', month: 'short' });
  }
  function timeAgo(value) {
    const minutes = Math.max(0, Math.floor((Date.now() - new Date(value).getTime()) / 60000));
    if (minutes < 1) return 'Just now';
    if (minutes < 60) return `${minutes} min ago`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `${hours} hr${hours > 1 ? 's' : ''} ago`;
    return niceDate(value);
  }
  function toast(message, isError = false) {
    const node = $('#toast'); node.textContent = message; node.classList.toggle('error', isError); node.classList.add('show');
    clearTimeout(toast.timer); toast.timer = setTimeout(() => node.classList.remove('show'), 3200);
  }
  async function api(path, options = {}) {
    const response = await fetch(path, {
      ...options,
      headers: { 'Content-Type': 'application/json', 'X-Admin-Token': state.token, ...(options.headers || {}) },
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
    return data;
  }
  function setDemo(enabled) {
    state.demo = enabled;
    state.summary = sample;
    state.products = demoProducts;
    state.entries = demoEntries;
    state.balances = demoBalances;
    $('#demo-banner').classList.toggle('hidden', !enabled);
    $('#connection-label').textContent = enabled ? 'Preview mode' : 'Connected';
    $('#assistant-status-text').textContent = enabled ? 'Preview · not connected' : 'Ready to help';
    $('#settings-connection').textContent = enabled ? 'Preview only' : 'Connected';
    renderAll();
    $('#setup-screen').classList.add('hidden'); $('#app-shell').classList.remove('hidden');
  }
  function showSetup() {
    state.demo = false;
    $('#app-shell').classList.add('hidden'); $('#setup-screen').classList.remove('hidden');
    $('#existing-shop-id').value = state.shopId;
    $('#new-shop-fields').classList.toggle('hidden', Boolean(state.shopId));
  }
  function setShop(shop) {
    state.shopId = String(shop.id); localStorage.setItem('dukaan-shop-id', state.shopId);
    $('#sidebar-shop-name').textContent = shop.name;
    $('#heading-shop-name').textContent = shop.name;
    $('#profile-phone').textContent = shop.owner_wa_id;
    $('#shop-name').value = shop.name;
    $('#shop-language').value = shop.language || 'auto';
    const initial = (shop.name || 'D').trim().charAt(0).toUpperCase();
    $('.shop-avatar').textContent = initial; $('.profile-avatar').textContent = initial; $('.top-avatar').textContent = initial;
    $('#settings-shop-name').textContent = shop.name;
    $('#settings-shop-phone').textContent = shop.owner_wa_id;
    $('#settings-shop-language').textContent = shop.language || 'Auto detect';
    $('#settings-shop-id').textContent = shop.id;
  }
  async function loadLive() {
    const id = encodeURIComponent(state.shopId);
    const [summary, products, entries, balances] = await Promise.all([
      api(`/admin/shops/${id}/summary`), api(`/admin/shops/${id}/products`),
      api(`/admin/shops/${id}/entries?limit=250`), api(`/admin/shops/${id}/balances`),
    ]);
    state.summary = summary; state.products = products; state.entries = entries; state.balances = balances;
    setShop(summary.shop); $('#demo-banner').classList.add('hidden'); renderAll();
    $('#connection-label').textContent = 'Connected'; $('#settings-connection').textContent = 'Connected';
  }
  async function refresh() {
    if (state.demo) { renderAll(); return; }
    if (!state.token || !state.shopId) { showSetup(); return; }
    try { await loadLive(); }
    catch (error) { toast(error.message, true); $('#connection-label').textContent = 'Needs attention'; showSetup(); }
  }
  function renderAll() {
    if (!state.summary) return;
    renderOverview(); renderInventory(); renderLedger(); renderAccounts();
    $('#nav-stock-count').textContent = state.summary.metrics.product_count;
    setShop(state.summary.shop);
  }
  function renderOverview() {
    const { metrics, sales_trend, low_stock_products, recent_entries } = state.summary;
    $('#metric-sales').textContent = money(metrics.sales_today_pkr, true);
    $('#metric-products').textContent = metrics.product_count;
    $('#metric-stock-units').textContent = `${Number(metrics.stock_units).toLocaleString()} total units`;
    $('#metric-receivable').textContent = money(metrics.receivables_pkr, true);
    $('#metric-payable').textContent = money(metrics.payables_pkr, true);
    $('#week-sales-total').textContent = money(sales_trend.reduce((sum, item) => sum + Number(item.amount_pkr), 0));
    const dateNow = new Date();
    const hour = dateNow.getHours();
    const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
    $('.page-heading h1').innerHTML = `${greeting}<span class="heading-period">.</span>`;
    $('#today-label').textContent = dateNow.toLocaleDateString('en-PK', { weekday: 'long', day: 'numeric', month: 'long' }).toUpperCase();
    renderChart(sales_trend);
    renderLowStock(low_stock_products);
    renderRecent(recent_entries);
  }
  function renderChart(items) {
    const values = items.map(item => Number(item.amount_pkr));
    const max = Math.max(...values, 1); const width = 640; const height = 142; const top = 10; const bottom = 120;
    const gap = 18; const barWidth = Math.min(44, (width - gap * 6 - 20) / 7); const stride = (width - barWidth) / Math.max(items.length - 1, 1);
    const bars = items.map((item, i) => {
      const value = Number(item.amount_pkr); const h = Math.max(4, (value / max) * 84); const x = i * stride + 8; const y = bottom - h;
      const label = new Date(`${item.date}T12:00:00`).toLocaleDateString('en-PK', { weekday: 'short' });
      const fill = i === items.length - 1 ? '#4e8567' : '#dcebdc';
      return `<g><rect x="${x}" y="${y}" width="${barWidth}" height="${h}" rx="5" fill="${fill}"/><text x="${x + barWidth / 2}" y="${bottom + 16}" text-anchor="middle" fill="#97a39b" font-size="9" font-family="DM Sans">${label}</text></g>`;
    }).join('');
    const grid = [0, 1, 2].map(i => { const y = top + i * 39; return `<line x1="0" x2="640" y1="${y}" y2="${y}" stroke="#edf1ec" stroke-dasharray="3 5"/>`; }).join('');
    $('#sales-chart').innerHTML = `<svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="Daily sales bar chart">${grid}${bars}</svg>`;
  }
  function renderLowStock(products) {
    const root = $('#low-stock-list');
    if (!products.length) { root.innerHTML = '<div class="empty-inline">All stocked up. Nothing needs attention.</div>'; return; }
    root.innerHTML = products.slice(0, 4).map((p, i) => `<div class="low-stock-row"><div class="product-avatar">${productEmoji(p.name)}</div><div class="low-copy"><b>${escapeHTML(p.name)}</b><span>${Number(p.stock) > 0 ? `${escapeHTML(p.stock)} ${escapeHTML(p.unit)} left` : 'Out of stock'}</span></div><span class="stock-tag">${Number(p.stock) > 0 ? 'LOW STOCK' : 'RESTOCK'}</span></div>`).join('');
  }
  function renderRecent(entries) {
    const root = $('#recent-activity');
    if (!entries.length) { root.innerHTML = '<div class="empty-inline">Your first transaction will show up here.</div>'; return; }
    root.innerHTML = entries.slice(0, 4).map(entry => {
      const kind = entry.kind || 'expense'; const sign = kind === 'expense' || kind === 'supplier_payment' ? '−' : '+';
      return `<div class="activity-row"><span class="activity-icon ${iconKind(kind)}">${kindIcon(kind)}</span><div class="activity-copy"><b>${escapeHTML(entry.description)}</b><span>${escapeHTML(timeAgo(entry.created_at))}</span></div><span class="activity-amount">${sign}${money(entry.amount_pkr)}</span></div>`;
    }).join('');
  }
  function renderInventory() {
    const products = state.products;
    const low = products.filter(p => Number(p.stock) > 0 && Number(p.stock) <= 5).length;
    const out = products.filter(p => Number(p.stock) === 0).length;
    $('#inventory-summary').innerHTML = `<span class="summary-chip"><i class="chip-dot"></i><b>${products.length}</b> products</span><span class="summary-chip"><i class="chip-dot" style="background:#d5a754"></i><b>${low}</b> running low</span><span class="summary-chip"><i class="chip-dot" style="background:#d97a67"></i><b>${out}</b> out of stock</span>`;
    $('#product-count-label').textContent = `${products.length} product${products.length === 1 ? '' : 's'}`;
    $('#products-table').innerHTML = products.map(productRow).join('');
    $('#products-empty').classList.toggle('hidden', products.length > 0);
    $('.table-panel .table-scroll', $('#view-inventory')).classList.toggle('hidden', products.length === 0);
    applyProductFilter();
  }
  function productRow(p) {
    const stock = Number(p.stock); const status = stock === 0 ? 'out' : stock <= 5 ? 'low' : 'good';
    const fill = stock === 0 ? 'out' : stock <= 5 ? 'low' : '';
    const width = stock === 0 ? 0 : Math.min(100, Math.max(7, stock / Math.max(stock, 25) * 100));
    const aliases = (p.aliases || []).slice(0, 2).join(', ') || p.unit;
    return `<tr data-product="${escapeHTML(`${p.name} ${aliases}`.toLowerCase())}"><td><div class="product-cell"><span class="product-avatar">${productEmoji(p.name)}</span><div><b>${escapeHTML(p.name)}</b><small>${escapeHTML(aliases)}</small></div></div></td><td class="stock-cell"><div class="stock-number"><span>${escapeHTML(p.stock)} ${escapeHTML(p.unit)}</span><span>${status === 'good' ? 'Healthy' : status === 'low' ? 'Low' : 'Empty'}</span></div><div class="stock-track"><span class="${fill}" style="width:${width}%"></span></div></td><td>${p.sale_price ? money(p.sale_price) : '<span class="muted-cell">Not set</span>'}</td><td><span class="status-pill ${status === 'good' ? '' : status}">${status === 'good' ? 'In stock' : status === 'low' ? 'Running low' : 'Out of stock'}</span></td><td><button class="icon-button row-more" title="Stock changes are managed by voice on WhatsApp">···</button></td></tr>`;
  }
  function applyProductFilter() {
    const query = ($('#product-search')?.value || '').trim().toLowerCase();
    $$('#products-table tr').forEach(row => {
      const byText = row.dataset.product.includes(query);
      const status = $('.status-pill', row);
      const byStock = state.stockFilter === 'all' || (state.stockFilter === 'low' && status.classList.contains('low')) || (state.stockFilter === 'out' && status.classList.contains('out'));
      row.classList.toggle('hidden', !(byText && byStock));
    });
  }
  function renderLedger() {
    const sales = state.entries.filter(e => e.kind === 'sale').reduce((sum, e) => sum + Number(e.amount_pkr), 0);
    const expenses = state.entries.filter(e => e.kind === 'expense').reduce((sum, e) => sum + Number(e.amount_pkr), 0);
    const purchases = state.entries.filter(e => e.kind === 'purchase').reduce((sum, e) => sum + Number(e.amount_pkr), 0);
    $('#ledger-summary').innerHTML = `<span class="summary-chip"><i class="chip-dot"></i><b>${state.entries.length}</b> records</span><span class="summary-chip"><b>${money(sales)}</b> sales</span><span class="summary-chip"><b>${money(purchases)}</b> purchases</span><span class="summary-chip"><b>${money(expenses)}</b> expenses</span>`;
    const query = ($('#ledger-search')?.value || '').trim().toLowerCase(); const filter = $('#ledger-filter')?.value || 'all';
    const filtered = state.entries.filter(e => (filter === 'all' || e.kind === filter) && `${e.description} ${e.counterparty || ''} ${e.kind}`.toLowerCase().includes(query));
    $('#ledger-table').innerHTML = filtered.map(e => {
      const neg = e.kind === 'expense' || e.kind === 'supplier_payment' || Number(e.amount_pkr) < 0;
      const canReverse = e.kind !== 'reversal' && !e.is_reversed;
      const actionCell = e.kind === 'reversal' ? '<span class="muted-cell">Reversal</span>'
        : e.is_reversed ? '<span class="muted-cell">Reversed</span>'
        : `<button class="text-link reverse-entry-btn" data-entry-id="${e.id}" type="button">Reverse</button>`;
      return `<tr><td><div class="product-cell"><span class="activity-icon ${iconKind(e.kind)}">${kindIcon(e.kind)}</span><div><b>${escapeHTML(e.description)}</b>${e.counterparty ? `<small>${escapeHTML(e.counterparty)}</small>` : ''}</div></div></td><td><span class="type-pill ${escapeHTML(e.kind)}">${escapeHTML(e.kind.replaceAll('_', ' '))}</span></td><td>${escapeHTML(niceDate(e.created_at))}</td><td class="${neg ? 'amount-negative' : 'amount-positive'}">${money(e.amount_pkr)}</td><td>${Number(e.stock_delta || 0) ? `${Number(e.stock_delta) > 0 ? '+' : ''}${escapeHTML(e.stock_delta)} ${escapeHTML(e.unit || '')}` : '—'}</td><td>${actionCell}</td></tr>`;
    }).join('');
    $$('.reverse-entry-btn', $('#ledger-table')).forEach(btn => btn.addEventListener('click', () => reverseEntry(btn.dataset.entryId)));
    $('#ledger-empty').classList.toggle('hidden', filtered.length > 0);
    $('#ledger-table').closest('.table-scroll').classList.toggle('hidden', filtered.length === 0);
  }
  function renderAccounts() {
    const receivable = state.balances.filter(b => b.type === 'receivable'); const payable = state.balances.filter(b => b.type === 'payable');
    $('#accounts-receivable').textContent = money(receivable.reduce((s, b) => s + Number(b.balance_pkr), 0));
    $('#accounts-payable').textContent = money(payable.reduce((s, b) => s + Number(b.balance_pkr), 0));
    const query = ($('#account-search')?.value || '').trim().toLowerCase();
    const rows = state.balances.filter(b => b.counterparty.toLowerCase().includes(query));
    $('#balances-table').innerHTML = rows.map(b => {
      const last = state.entries.find(e => e.counterparty && e.counterparty.toLowerCase() === b.counterparty.toLowerCase());
      return `<tr><td><div class="account-name"><span class="account-person-avatar">${escapeHTML(b.counterparty.charAt(0).toUpperCase())}</span><b>${escapeHTML(b.counterparty)}</b></div></td><td><span class="account-type">${b.type === 'receivable' ? 'Customer · owes you' : 'Supplier · you owe'}</span></td><td>${last ? escapeHTML(niceDate(last.created_at)) : '—'}</td><td class="amount-${b.type === 'receivable' ? 'positive' : 'negative'}">${money(b.balance_pkr)}</td></tr>`;
    }).join('');
    $('#balances-empty').classList.toggle('hidden', rows.length > 0);
    $('#balances-table').closest('.table-scroll').classList.toggle('hidden', rows.length === 0);
  }
  function productEmoji(name) {
    const n = (name || '').toLowerCase();
    if (/rice|chawal|flour|atta|lentil|dal|sugar|cheeni|grain|wheat/.test(n)) return '◉';
    if (/oil|milk|water|juice/.test(n)) return '◒';
    if (/tea|coffee|spice/.test(n)) return '✿';
    if (/egg|fruit|apple|banana|vegetable/.test(n)) return '❋';
    return '▦';
  }
  function iconKind(kind) { return kind.includes('payment') ? 'payment' : kind === 'purchase' || kind === 'opening_stock' ? 'purchase' : kind === 'expense' || kind === 'reversal' ? 'expense' : 'sale'; }
  function kindIcon(kind) { return kind.includes('payment') ? '↙' : kind === 'purchase' || kind === 'opening_stock' ? '↓' : kind === 'reversal' ? '↺' : kind === 'expense' ? '−' : '↗'; }
  async function reverseEntry(entryId) {
    if (state.demo) { toast('Connect your shop to reverse a transaction.', true); return; }
    if (!confirm('Reverse this transaction? This creates an offsetting entry and restores stock/balances.')) return;
    try {
      await api(`/admin/shops/${encodeURIComponent(state.shopId)}/entries/${encodeURIComponent(entryId)}/reverse`, { method: 'POST', body: JSON.stringify({ reason: 'Dashboard reversal' }) });
      toast('Transaction reversed.');
      await refresh();
    } catch (error) { toast(error.message, true); }
  }
  function openProductDialog() { if (state.demo) { toast('Connect your shop to save a product.', true); return; } $('#product-dialog').showModal(); }
  async function saveProduct(event) {
    event.preventDefault();
    const body = {
      name: $('#new-product-name').value.trim(),
      unit: $('#new-product-unit').value,
      opening_stock: Number($('#new-product-stock').value || 0),
      aliases: $('#new-product-aliases').value.split(',').map(s => s.trim()).filter(Boolean),
    };
    if ($('#new-product-price').value) body.sale_price = Number($('#new-product-price').value);
    if ($('#new-product-cost').value) body.purchase_price = Number($('#new-product-cost').value);
    try {
      await api(`/admin/shops/${encodeURIComponent(state.shopId)}/products`, { method: 'POST', body: JSON.stringify(body) });
      $('#product-dialog').close(); $('#product-form').reset(); $('#new-product-stock').value = '0';
      toast(`${body.name} added to your catalog.`); await refresh();
    } catch (error) { toast(error.message, true); }
  }
  function showView(name) {
    state.view = name;
    $$('.view-section').forEach(section => section.classList.toggle('hidden', section.id !== `view-${name}`));
    $$('.nav-item[data-view]').forEach(button => button.classList.toggle('active', button.dataset.view === name));
    $('#breadcrumb-current').textContent = ({ overview: 'Overview', inventory: 'Inventory', ledger: 'Transactions', accounts: 'Accounts', settings: 'Settings' })[name] || 'Overview';
    $('#sidebar').classList.remove('open'); $('#sidebar-scrim').classList.remove('show');
    if (name === 'ledger') renderLedger(); if (name === 'accounts') renderAccounts();
  }
  function connectForm(event) {
    event.preventDefault();
    state.token = $('#admin-token').value.trim();
    sessionStorage.setItem('dukaan-admin-token', state.token);
    const existing = $('#existing-shop-id').value.trim();
    if (existing) { state.shopId = existing; localStorage.setItem('dukaan-shop-id', existing); refresh(); return; }
    const body = { name: $('#shop-name').value.trim(), owner_wa_id: $('#owner-number').value.trim(), language: $('#shop-language').value };
    api('/admin/shops', { method: 'POST', body: JSON.stringify(body) })
      .then(shop => { state.shopId = String(shop.id); localStorage.setItem('dukaan-shop-id', state.shopId); toast('Your shop is connected. Add your products to begin.'); return refresh(); })
      .catch(error => toast(error.message, true));
  }
  function bindEvents() {
    $('#connect-form').addEventListener('submit', connectForm);
    $('#existing-shop-id').addEventListener('input', event => $('#new-shop-fields').classList.toggle('hidden', Boolean(event.target.value.trim())));
    $('#demo-button').addEventListener('click', () => setDemo(true));
    $('#demo-connect').addEventListener('click', showSetup);
    $('#disconnect-button').addEventListener('click', showSetup); $('#switch-shop').addEventListener('click', showSetup);
    $$('.nav-item[data-view]').forEach(button => button.addEventListener('click', () => showView(button.dataset.view)));
    $$('[data-go]').forEach(button => button.addEventListener('click', () => showView(button.dataset.go)));
    $('#quick-add').addEventListener('click', openProductDialog); $('#inventory-add').addEventListener('click', openProductDialog); $('#empty-add-product').addEventListener('click', openProductDialog);
    $('#close-product').addEventListener('click', () => $('#product-dialog').close()); $('#cancel-product').addEventListener('click', () => $('#product-dialog').close());
    $('#product-form').addEventListener('submit', saveProduct);
    $('#product-search').addEventListener('input', applyProductFilter);
    $('#stock-filter').addEventListener('click', () => {
      state.stockFilter = state.stockFilter === 'all' ? 'low' : state.stockFilter === 'low' ? 'out' : 'all';
      $('#stock-filter span').textContent = state.stockFilter === 'all' ? 'All stock' : state.stockFilter === 'low' ? 'Running low' : 'Out of stock'; applyProductFilter();
    });
    $('#ledger-search').addEventListener('input', renderLedger); $('#ledger-filter').addEventListener('change', renderLedger);
    $('#account-search').addEventListener('input', renderAccounts);
    $('#refresh-ledger').addEventListener('click', refresh); $('#refresh-accounts').addEventListener('click', refresh);
    $('#menu-button').addEventListener('click', () => { $('#sidebar').classList.add('open'); $('#sidebar-scrim').classList.add('show'); });
    $('#sidebar-close').addEventListener('click', () => { $('#sidebar').classList.remove('open'); $('#sidebar-scrim').classList.remove('show'); });
    $('#sidebar-scrim').addEventListener('click', () => { $('#sidebar').classList.remove('open'); $('#sidebar-scrim').classList.remove('show'); });
    $('#product-dialog').addEventListener('click', event => { if (event.target === $('#product-dialog')) $('#product-dialog').close(); });
    $('#help-button').addEventListener('click', () => $('#help-dialog').showModal());
    $('#close-help').addEventListener('click', () => $('#help-dialog').close());
    $('#help-dialog').addEventListener('click', event => { if (event.target === $('#help-dialog')) $('#help-dialog').close(); });
  }
  bindEvents();
  if (new URLSearchParams(location.search).get('preview') === '1') setDemo(true);
  else if (state.token && state.shopId) refresh(); else showSetup();
})();
