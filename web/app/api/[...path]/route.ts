import { NextRequest, NextResponse } from 'next/server';

const BACKEND_BASE = (process.env.BACKEND_API_URL ?? 'http://127.0.0.1:8000').replace(/\/$/, '');

async function proxy(request: NextRequest, context: { params: Promise<{ path: string[] }> }): Promise<NextResponse> {
  const { path } = await context.params;
  const search = request.nextUrl.search;
  const targetUrl = `${BACKEND_BASE}/api/${path.join('/')}${search}`;

  const forwardHeaders = new Headers();
  const cookie = request.headers.get('cookie');
  if (cookie) forwardHeaders.set('cookie', cookie);
  const contentType = request.headers.get('content-type');
  if (contentType) forwardHeaders.set('content-type', contentType);
  const origin = request.headers.get('origin');
  if (origin) forwardHeaders.set('origin', origin);

  const method = request.method.toUpperCase();
  const hasBody = method !== 'GET' && method !== 'HEAD';
  const body = hasBody ? await request.arrayBuffer() : undefined;

  let backendRes: Response;
  try {
    backendRes = await fetch(targetUrl, {
      method,
      headers: forwardHeaders,
      body,
      cache: 'no-store',
      redirect: 'manual',
    });
  } catch {
    return NextResponse.json(
      { detail: 'Không thể kết nối tới backend API.' },
      { status: 502 }
    );
  }

  const resHeaders = new Headers();
  const resType = backendRes.headers.get('content-type');
  if (resType) resHeaders.set('content-type', resType);

  const setCookies = backendRes.headers.getSetCookie();
  for (const sc of setCookies) {
    resHeaders.append('set-cookie', sc);
  }

  const resBody = await backendRes.arrayBuffer();
  return new NextResponse(resBody, {
    status: backendRes.status,
    headers: resHeaders,
  });
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
