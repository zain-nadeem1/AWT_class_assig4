import { timingSafeEqual } from 'node:crypto';
import { cookies, headers } from 'next/headers';
export function matchesToken(value) {
  const expected = process.env.ADMIN_TOKEN;
  if (!expected || typeof value !== 'string') return false;
  const a = Buffer.from(value); const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}
export async function authorized() {
  return matchesToken((await cookies()).get('dukaan_session')?.value);
}
export async function sameOrigin() {
  const h = await headers();
  const origin = h.get('origin');
  const host = h.get('host');
  if (!origin || !host) return false;
  try { return new URL(origin).host === host; } catch { return false; }
}
