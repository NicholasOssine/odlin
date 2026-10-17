import type { Report } from '../lib/report';

function profileImage(value?: string | null) {
  if (!value) return undefined;
  try {
    const url = new URL(value);
    const trusted =
      url.protocol === 'https:' &&
      (url.hostname.endsWith('.chesscomfiles.com') ||
        url.hostname.endsWith('.chess.com') ||
        url.hostname.endsWith('.lichess1.org'));
    return trusted ? value : undefined;
  } catch {
    return undefined;
  }
}

export function ReportIdentity({ report }: { report: Report }) {
  const avatar = profileImage(report.avatar);
  return (
    <div className="who account-who">
      <span className="avatar">
        <span>{report.username.slice(0, 1).toUpperCase()}</span>
        {avatar && (
          <img
            src={avatar}
            alt={`${report.username} profile`}
            onError={(event) => {
              event.currentTarget.hidden = true;
            }}
          />
        )}
      </span>
      <span className="identity">
        <b>{report.username}</b>
        {report.title && <i>{report.title}</i>}
      </span>
    </div>
  );
}
