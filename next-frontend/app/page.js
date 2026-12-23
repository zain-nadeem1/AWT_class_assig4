'use client';
import { useState } from 'react';
const sample = { shop: { name: 'Noor General Store' }, metrics: { sales_today_pkr: 18450, expenses_today_pkr: 3200, product_count: 48, receivables_pkr: 12800 }, products: [{ id: 1, name: 'Cooking oil', stock: 3, unit: 'liter' }, { id: 2, name: 'Basmati rice', stock: 4, unit: 'kg' }] };
const money = value => `PKR ${Number(value || 0).toLocaleString('en-PK')}`;
export default function Home() {
  const [token, setToken] = useState(''), [shopId, setShopId] = useState('');
  const [summary, setSummary] = useState(null), [products, setProducts] = useState([]), [error, setError] = useState(''), [demo, setDemo] = useState(false);
  async function connect(e) {
    e.preventDefault(); setError('');
    if (!/^[1-9]\d{0,9}$/.test(shopId)) { setError('Enter a valid shop ID.'); return; }
    try {
      const login = await fetch('/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token }) });
      setToken(''); if (!login.ok) throw new Error('Unable to sign in. Check the admin key.');
      const responses = await Promise.all(['summary', 'products'].map(r => fetch(`/api/shops/${shopId}/${r}`)));
      if (responses.some(r => !r.ok)) throw new Error('Unable to load the shop. Check its ID and backend connection.');
      const [s, p] = await Promise.all(responses.map(r => r.json())); setSummary(s); setProducts(p); setDemo(false);
    } catch (err) { setError(err.message); }
  }
  async function disconnect() { await fetch('/api/logout', { method: 'POST' }); setSummary(null); setProducts([]); setDemo(false); }
  if (!summary) return <main className="welcome"><section className="welcome-card"><div className="brand"><span>d.</span> dukaan.</div><p className="eyebrow">YOUR BUSINESS, IN YOUR VOICE</p><h1>One clear view<br/>of your shop.</h1><p>Connect your WhatsApp assistant and keep stock, sales and balances in one calm place.</p><form onSubmit={connect}><label>Admin access key<input type="password" value={token} onChange={e => setToken(e.target.value)} autoComplete="current-password" required /></label><label>Existing shop ID<input value={shopId} onChange={e => setShopId(e.target.value)} inputMode="numeric" required /></label><button>Connect my shop ↗</button></form>{error && <p role="alert" className="error">{error}</p>}<button className="text-button" onClick={() => { setSummary(sample); setProducts(sample.products); setDemo(true); }}>Take a look around with sample data →</button><p className="footnote">Your key is held in an HttpOnly session cookie.</p></section><aside className="art"><div>“Aaj 10 kilo cheeni bechi.”<small>Sales recorded. Stock updated.</small></div></aside></main>;
  const m = summary.metrics || {}, items = Array.isArray(products) ? products : [];
  return <div className="dashboard"><aside className="sidebar"><div className="brand"><span>d.</span> dukaan.</div><p className="eyebrow">WORKSPACE</p><div className="nav-active">◫ &nbsp; Overview</div><p>▦ &nbsp; Inventory</p><div className="sidebar-bottom">✳ Your voice assistant<br/><small>Speak naturally on WhatsApp.</small></div><button className="text-button" onClick={disconnect}>Disconnect</button></aside><main className="content"><header><div><p className="eyebrow">YOUR BUSINESS AT A GLANCE</p><h1>Good to see you.</h1><p>Here’s what’s happening at {summary.shop?.name || 'your shop'} today.</p></div><span className="badge">{demo ? 'SAMPLE DATA' : 'CONNECTED'}</span></header><div className="metrics">{[['Sales today', money(m.sales_today_pkr)], ['Expenses today', money(m.expenses_today_pkr)], ['Products', m.product_count ?? 0], ['Customer dues', money(m.receivables_pkr)]].map(([label,value]) => <article key={label}><p>{label}</p><strong>{value}</strong></article>)}</div><section className="panel"><h2>Inventory overview</h2><p>Products and their current recorded stock.</p><div>{items.length ? items.map((item,i) => <div className="row" key={item.id ?? i}><span>{item.name}</span><strong>{item.stock} {item.unit}</strong></div>) : <p>No products to show.</p>}</div></section><p className="footnote">{demo ? 'Preview only. No real transactions are shown or changed.' : 'Read-only dashboard. Manage transactions through the assistant.'}</p></main></div>;
}
