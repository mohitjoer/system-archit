import { cookies } from 'next/headers';

export const BACKEND_URL =
  process.env.BACKEND_URL ||
  process.env.NEXT_PUBLIC_API_URL ||
  'http://127.0.0.1:8000';

export async function backendFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const cookieStore = await cookies();
  const cookieHeader = cookieStore.toString();
  const headers = new Headers(init.headers);

  if (cookieHeader) {
    headers.set('cookie', cookieHeader);
  }

  return fetch(`${BACKEND_URL}${path}`, {
    ...init,
    headers,
    cache: init.cache ?? 'no-store',
  });
}
