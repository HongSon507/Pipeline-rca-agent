import type { Metadata } from 'next';
import { cookies } from 'next/headers';
import '@fontsource/public-sans/400.css';
import '@fontsource/public-sans/500.css';
import '@fontsource/public-sans/600.css';
import '@fontsource/public-sans/700.css';
import '@fontsource/jetbrains-mono/400.css';
import './globals.css';

export const metadata: Metadata = {
  title: 'VSF Pipeline — Giám sát & RCA',
  description: 'Giám sát pipeline dữ liệu, phân tích nguyên nhân gốc có trích dẫn và phê duyệt HITL an toàn.',
};

const VALID_THEMES = new Set(['light dark', 'light', 'dark']);

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const cookieStore = await cookies();
  const rawTheme = cookieStore.get('vsf_theme')?.value ?? 'light dark';
  const theme = VALID_THEMES.has(rawTheme) ? rawTheme : 'light dark';

  return (
    <html lang="vi">
      <head>
        <meta name="color-scheme" content={theme} />
      </head>
      <body>{children}</body>
    </html>
  );
}
