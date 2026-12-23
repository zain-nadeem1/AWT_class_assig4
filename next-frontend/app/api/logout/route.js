import { cookies } from 'next/headers';
import { sameOrigin } from '../../../lib/security';
export async function POST() {
  if (!await sameOrigin()) return Response.json({ error: 'Forbidden' }, { status: 403 });
  (await cookies()).delete('dukaan_session');
  return Response.json({ ok: true });
}
