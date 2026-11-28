'use client';

import { useEffect } from 'react';

export function OpenTarget() {
  useEffect(() => {
    const show = () => {
      const target = location.hash && document.getElementById(location.hash.slice(1));
      if (!target) return;
      if (target instanceof HTMLDetailsElement) target.open = true;
      target.scrollIntoView();
    };
    const timer = setTimeout(show, 50);
    window.addEventListener('hashchange', show);
    return () => {
      clearTimeout(timer);
      window.removeEventListener('hashchange', show);
    };
  }, []);
  return null;
}
