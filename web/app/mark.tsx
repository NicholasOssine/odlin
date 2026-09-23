type MarkState = 'idle' | 'detected' | 'analyzing' | 'complete';

export function OdlinMark({
  state = 'idle',
  className = '',
}: {
  state?: MarkState;
  className?: string;
}) {
  return (
    <svg
      className={`odlin-mark is-${state} ${className}`.trim()}
      viewBox="0 0 64 64"
      aria-hidden="true"
      focusable="false"
    >
      <rect width="64" height="64" rx="14" fill="#0b0d10" />
      <g transform="translate(-10.92 -8.43) scale(1.244)">
        <path fill="#eef0f3" d="M17 20Q24.5 12 32 12L32 28Q24.5 28 17 20Z" />
        <path fill="#ff4438" d="M32 14C28.69 14 26 16.69 26 20C26 23.31 28.69 26 32 26Z" />
        <path fill="#0b0d10" d="M32 17.6C30.67 17.6 29.6 18.67 29.6 20C29.6 21.33 30.67 22.4 32 22.4Z" />
        <path fill="#eef0f3" d="M32 32L29 32L24 47L32 47Z" />
        <path fill="#eef0f3" d="M32 47L21 47Q19 47 19 49L19 51Q19 53 21 53L32 53Z" />
        <g className="robot">
          <path fill="#eef0f3" d="M33 13h8v6h-8z" />
          <path fill="#ff4438" d="M33 21h6v6h-6z" />
          <path fill="#eef0f3" d="M43 17h6v6h-6z" />
          <path fill="#eef0f3" d="M33 32h6v7h-6z" />
          <path fill="#eef0f3" d="M33 41h8v5h-8z" />
          <path fill="#eef0f3" d="M33 47h11v6h-11z" />
        </g>
        <path className="sparks" fill="#ff4438" d="M47 47h5v6h-5z" />
      </g>
    </svg>
  );
}
