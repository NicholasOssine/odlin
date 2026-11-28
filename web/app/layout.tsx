import type { Metadata } from 'next';
import '@fontsource-variable/manrope';
import './globals.css';
import './home.css';
import './report.css';
import './account.css';
import './pages.css';
import { ScanLimitDialog } from './scan-limit-dialog';
import { SiteFooter } from './site-footer';

export const metadata: Metadata = {
  title: 'Odlin - Chess fair-play analysis',
  description:
    'Analyze public Chess.com and Lichess account history for patterns associated with suspicious play.',
  icons: { icon: '/favicon.svg' },
};

const theme = `(() => {
  const light = matchMedia('(prefers-color-scheme: light)');
  const apply = () => {
    let choice;
    try { choice = localStorage.getItem('odlin-theme'); } catch {}
    document.documentElement.dataset.theme = choice || (light.matches ? 'light' : 'dark');
  };
  apply();
  light.addEventListener('change', apply);
})()`;

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" data-theme="dark" suppressHydrationWarning>
      <body>
        <script dangerouslySetInnerHTML={{ __html: theme }} />
        {children}
        <SiteFooter />
        <ScanLimitDialog />
      </body>
    </html>
  );
}
