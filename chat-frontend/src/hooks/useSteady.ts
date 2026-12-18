import { useEffect, useRef, useState } from 'react';

/** The newest value, but each one stays for a while, so that it does not flicker. What came in between is left out. */
export function useSteady<T>(value: T, ms = 1000): T {
  const [shown, setShown] = useState(value);
  const since = useRef(Date.now());
  useEffect(() => {
    if (value === shown) return;
    const timer = setTimeout(() => {
      since.current = Date.now();
      setShown(value);
    }, Math.max(0, since.current + ms - Date.now()));
    return () => clearTimeout(timer);
  }, [value, shown, ms]);
  return shown;
}
