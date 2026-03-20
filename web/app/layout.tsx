import type { Metadata } from 'next';
import './globals.css';
export const metadata: Metadata = {
  title: 'Fairplay Lab',
  description:
    'A local workspace for evidence-based chess player-history analysis.',
  robots: { index: false, follow: false },
};
const theme =
  "try{var t=localStorage.getItem('fairplay-theme');if(t==='light'||t==='dark')document.documentElement.dataset.theme=t}catch(e){}";
export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" data-theme="dark">
      <body>
        <script dangerouslySetInnerHTML={{ __html: theme }} />
        {children}
      </body>
    </html>
  );
}
