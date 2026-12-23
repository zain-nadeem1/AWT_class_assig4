import { authorized } from '../../../../../lib/security';
const resources = new Set(['summary', 'products', 'entries', 'balances']);
export async function GET(_request, { params }) {
  if (!await authorized()) return Response.json({ error: 'Unauthorized' }, { status: 401 });
  const { shopId, resource } = await params;
  if (!/^[1-9]\d{0,9}$/.test(shopId) || !resources.has(resource)) return Response.json({ error: 'Invalid request' }, { status: 400 });
  try {
    const base = process.env.BACKEND_URL || 'http://127.0.0.1:8000';
    const upstream = await fetch(`${base}/admin/shops/${shopId}/${resource}`, {
      headers: { 'X-Admin-Token': process.env.ADMIN_TOKEN }, cache: 'no-store',
    });
    if (!upstream.ok) return Response.json({ error: 'Unable to load shop data' }, { status: upstream.status === 404 ? 404 : 502 });
    return Response.json(await upstream.json(), { headers: { 'Cache-Control': 'private, no-store' } });
  } catch { return Response.json({ error: 'Backend unavailable' }, { status: 502 }); }
}
