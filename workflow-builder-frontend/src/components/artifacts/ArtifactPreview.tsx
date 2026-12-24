import { useCallback, useEffect, useRef, useState } from 'react';
import { FileText, ImageOff } from 'lucide-react';
import { usePicture } from '../../hooks/usePicture';
import type { Artifact, PaletteColor } from '../../types/template';
import { isPicture } from '../../utils/artifacts';

/** Whether it has been on the screen. The pictures are whole files, so those further down are not loaded yet. */
function useSeen() {
  const ref = useRef<HTMLSpanElement>(null);
  const [isSeen, setSeen] = useState(() => typeof IntersectionObserver === 'undefined');
  useEffect(() => {
    if (isSeen || !ref.current) return;
    const watch = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) setSeen(true);
    });
    watch.observe(ref.current);
    return () => watch.disconnect();
  }, [isSeen]);
  return { ref, isSeen };
}

/** What an artifact looks like, beside its name. */
export default function ArtifactPreview({ artifact }: { artifact: Artifact }) {
  const { id, category, updated_at, signed_url, colors } = artifact;
  const { ref, isSeen } = useSeen();
  // Each time the list is loaded the address is another one, for the same picture.
  const address = useRef(signed_url);
  address.current = signed_url;
  const find = useCallback(
    async () => address.current,
    // eslint-disable-next-line react-hooks/exhaustive-deps -- another file only then
    [id, updated_at],
  );
  const { src, failed } = usePicture(isSeen && isPicture(category) && signed_url ? find : undefined);

  if (category === 'palette') {
    return (
      <span aria-hidden className="flex h-12 w-12 shrink-0 overflow-hidden rounded-md border border-line">
        {colors.map(({ hex }, index) => <span key={index} className="flex-1" style={{ backgroundColor: hex }} />)}
      </span>
    );
  }
  let shown = isPicture(category) ? null : <FileText size={20} />;
  if (src) shown = <img src={src} alt="" className={`h-full w-full ${category === 'logo' ? 'object-contain p-0.5' : 'object-cover'}`} />;
  else if (failed) shown = <ImageOff size={20} />;
  return (
    <span
      ref={ref}
      aria-hidden
      className={`flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-md border border-line text-ink-muted ${
        category === 'logo' ? 'checkered' : 'bg-surface-sunken'}`}
    >
      {shown}
    </span>
  );
}

/** The colors of a palette with their names and codes. */
export function Swatches({ colors }: { colors: PaletteColor[] }) {
  return (
    <span className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-ink-muted">
      {colors.map(({ name, hex }, index) => (
        <span key={index} className="inline-flex min-w-0 items-center gap-1.5">
          <span aria-hidden className="h-3.5 w-3.5 shrink-0 rounded-sm border border-line-strong" style={{ backgroundColor: hex }} />
          <span className="min-w-0 break-words">{name}</span> <span className="font-mono">{hex}</span>
        </span>
      ))}
    </span>
  );
}
