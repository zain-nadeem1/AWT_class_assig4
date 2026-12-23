import { cookies } from 'next/headers';
import { z } from 'zod';
import { matchesToken, sameOrigin } from '../../../lib/security';
const schema = z.object({ token: z.string().min(1).max(256) }).strict();
export async function POST(request) {
  if (!await sameOrigin()) return Response.json({ error: 'Forbidden' }, { status: 403 });
  const parsed = schema.safeParse(await request.json().catch(() => null));
  if (!parsed.success) return Response.json({ error: 'Invalid input' }, { status: 400 });
  if (!matchesToken(parsed.data.token)) return Response.json({ error: 'Invalid credentials' }, { status: 401 });
  (await cookies()).set('dukaan_session', parsed.data.token, { httpOnly: true, secure: process.env.NODE_ENV === 'production', sameSite: 'strict', path: '/', maxAge: 3600 });
  return Response.json({ ok: true });
}
