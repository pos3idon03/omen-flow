import { useEffect, useState } from 'react';

/** The width below which the app is laid out for a phone: Tailwind's `md` breakpoint. */
export const MOBILE_QUERY = '(max-width: 767px)';

/** Whether the window matches a media query, kept up to date as it is resized. */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => window.matchMedia?.(query).matches ?? false);

  useEffect(() => {
    const list = window.matchMedia?.(query);
    if (!list) return;
    const onChange = () => setMatches(list.matches);
    onChange();
    list.addEventListener('change', onChange);
    return () => list.removeEventListener('change', onChange);
  }, [query]);

  return matches;
}
