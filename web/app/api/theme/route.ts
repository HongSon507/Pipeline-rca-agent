import { NextRequest, NextResponse } from 'next/server';

const ALLOWED_THEMES = new Set(['light dark', 'light', 'dark']);

export async function POST(request: NextRequest): Promise<NextResponse> {
  const payload = (await request.json().catch(() => null)) as { theme?: string } | null;
  const theme = payload?.theme ?? 'light dark';
  if (!ALLOWED_THEMES.has(theme)) {
    return NextResponse.json({ detail: 'Invalid theme preference' }, { status: 400 });
  }
  const response = NextResponse.json({ theme });
  response.cookies.set('vsf_theme', theme, {
    path: '/',
    maxAge: 60 * 60 * 24 * 365,
    sameSite: 'lax',
    httpOnly: false,
  });
  return response;
}
