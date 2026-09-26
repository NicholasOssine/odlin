import Link from 'next/link';

export default function NotFound() {
  return (
    <main className="not-found">
      <h1>Page not found</h1>
      <p>The address may be mistyped, or the page has moved.</p>
      <Link href="/">Back to player analysis</Link>
    </main>
  );
}
