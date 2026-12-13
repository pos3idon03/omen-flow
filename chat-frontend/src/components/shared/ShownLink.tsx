import type { ReactNode } from 'react';
import { VisibleText } from './ActionArguments';

/** The address as the browser will use it: a look-alike host shows its real name. */
function realAddress(href?: string): string {
  if (!href) return '';
  try {
    return new URL(href, window.location.href).href;
  } catch {
    return href;
  }
}

/** A link that shows its whole address. */
export default function ShownLink({ href, children }: { href?: string; children?: ReactNode }) {
  const address = realAddress(href);
  if (!address) return <>{children}</>;
  // A character in the text before it can turn the direction around: not in here.
  const shown = <bdi dir="ltr"><VisibleText text={address} /></bdi>;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="break-all text-spotify-green underline hover:brightness-110">
      {children === address ? shown : <>{children} ({shown})</>}
    </a>
  );
}
