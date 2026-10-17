'use client';

import { AtSign, Download, Link as LinkIcon, Mail, MessageCircle, Send, Share2, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { outcome, reportURL, type Report } from '../lib/report';
import { makeShareImage } from '../lib/share-image';

function socialLinks(url: string, title: string, text: string) {
  const query = (values: Record<string, string>) =>
    Object.entries(values).map(([key, value]) => `${key}=${encodeURIComponent(value)}`).join('&');
  return [
    { label: 'X', Icon: AtSign, href: `https://twitter.com/intent/tweet?${query({ text, url })}` },
    { label: 'Facebook', Icon: MessageCircle, href: `https://www.facebook.com/sharer/sharer.php?${query({ u: url })}` },
    { label: 'LinkedIn', Icon: LinkIcon, href: `https://www.linkedin.com/sharing/share-offsite/?${query({ url })}` },
    { label: 'Reddit', Icon: MessageCircle, href: `https://www.reddit.com/submit?${query({ url, title })}` },
    { label: 'WhatsApp', Icon: Send, href: `https://wa.me/?${query({ text: `${text}\n${url}` })}` },
    { label: 'Email', Icon: Mail, href: `mailto:?${query({ subject: title, body: `${text}\n\n${url}` })}` },
  ];
}

function toClipboard(text: string, done: (ok: boolean) => void) {
  navigator.clipboard
    ?.writeText(text)
    .then(() => done(true))
    .catch(() => done(false));
}

export function ShareDialog({ report, pool, close }: { report: Report; pool: string; close: () => void }) {
  const [status, setStatus] = useState('');
  const lead = report.pools[pool];
  const score = lead.scoring.score;
  const shown = score === null ? '—' : String(Math.floor(score));
  const url = reportURL(report, pool);
  const title = `${report.username} · Odlin`;
  const text = `${report.username} · ${report.platform} · ${pool} · ${score === null ? 'Score unavailable' : `Model score ${shown}/100`}`;
  const canNativeShare =
    typeof navigator !== 'undefined' &&
    typeof (
      navigator as Navigator & { share?: (data?: ShareData) => Promise<void> }
    ).share === 'function';
  useEffect(() => {
    const key = (event: KeyboardEvent) => event.key === 'Escape' && close();
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, [close]);
  const nativeShare = async () => {
    try {
      const blob = await makeShareImage(report, pool);
      const file = blob
        ? new File([blob], `odlin-${report.username}.png`, {
            type: 'image/png',
          })
        : null;
      const data: ShareData = {
        title,
        text,
        url,
      };
      if (file && navigator.canShare?.({ files: [file] })) data.files = [file];
      await navigator.share(data);
      setStatus('Shared');
    } catch (error) {
      if ((error as DOMException)?.name !== 'AbortError')
        setStatus('Sharing is unavailable here');
    }
  };
  const download = async () => {
    const blob = await makeShareImage(report, pool);
    if (!blob) return;
    const href = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = href;
    link.download = `odlin-${report.username}.png`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
    setStatus('Image saved');
  };
  return (
    <div className="share-backdrop">
      <dialog open className="share-dialog" aria-labelledby="share-title">
        <button
          type="button"
          className="dialog-close"
          onClick={close}
          aria-label="Close share dialog"
        >
          <X size={18} />
        </button>
        <h2 id="share-title">Share report</h2>
        <div className="share-preview">
          <span>ODLIN</span>
          <b>{report.username}</b>
          <strong>
            {shown}
          </strong>
        <i>{outcome(lead)}</i>
          <small>
            {report.platform} · {pool}
          </small>
        </div>
        <div className="share-actions">
          {canNativeShare && (
            <button type="button" onClick={() => void nativeShare()}>
              <Share2 size={16} /> Share…
            </button>
          )}
          <button
            type="button"
            onClick={() =>
              toClipboard(url, (ok) =>
                setStatus(ok ? 'Link copied' : 'Could not copy'),
              )
            }
          >
            <LinkIcon size={16} /> Copy link
          </button>
          <button type="button" onClick={() => void download()}>
            <Download size={16} /> Save image
          </button>
          {socialLinks(url, title, text).map(({ label, Icon, href }) => (
            <button
              key={label}
              type="button"
              onClick={() => window.open(href, '_blank', 'noopener,noreferrer,width=720,height=640')}
            >
              <Icon size={16} /> {label}
            </button>
          ))}
        </div>
        <p className="share-status" aria-live="polite">
          {status}
        </p>
      </dialog>
    </div>
  );
}
