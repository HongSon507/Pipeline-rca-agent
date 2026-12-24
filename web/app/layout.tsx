import type { Metadata } from 'next';
import '@fontsource/public-sans/400.css';
import '@fontsource/public-sans/500.css';
import '@fontsource/public-sans/600.css';
import '@fontsource/public-sans/700.css';
import '@fontsource/jetbrains-mono/400.css';
import './globals.css';
export const metadata: Metadata = { title: 'Giám sát pipeline', description: 'Giám sát pipeline dữ liệu và phân tích nguyên nhân gốc khi lỗi.' };
export default function Layout({ children }: { children: React.ReactNode }) { return <html lang="vi"><body>{children}</body></html>; }
