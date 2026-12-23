import { useEffect, useId, useRef, useState, type ComponentType, type ReactNode } from 'react';
import { Download, Loader2 } from 'lucide-react';
import { isSignedAddress, refreshSignedUrl } from '../../api/storedFile';
import { downloadStoredFile } from '../../utils/downloadStoredFile';
import Button from './Button';

const GONE = 'This video cannot be shown: it is not there any more, or you may not open it.';
const FAILED = 'This video could not be loaded.';
/** An address opens its file for an hour. What fails sooner than this has another reason, so it is not asked for again. */
const STILL_NEW_MS = 60_000;
/** As wide as the files of an agent, and 16:9 until the video says its own shape, so that little moves. */
const BOX = 'w-[28rem] max-w-full max-h-[50vh] aspect-[auto_16/9] rounded-lg border border-line bg-surface-sunken';

/** Whether a link leads to a video that the app has stored. */
export function isStoredVideo(href: string | undefined): href is string {
  return isSignedAddress(href) && /\.mp4$/i.test(href!.trim().split(/[?#]/)[0]);
}

interface ModelVideoProps {
  /** The link as it was saved. Only the own server says where its file is, so it is never loaded itself. */
  src: string;
  /** What stands there when there is no such file for this person. */
  link: ReactNode;
  /** The text of the link. */
  children?: ReactNode;
}

/**
 * A stored video in a text. The player loads it by itself and in parts, so a large one begins at once and can be
 * moved in. Made of `<span>`, because a link stands inside a paragraph.
 */
export default function ModelVideo({ src, link, children }: ModelVideoProps) {
  const id = useId();
  const [address, setAddress] = useState<string>();
  const [failure, setFailure] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [saving, setSaving] = useState<'' | 'busy' | 'failed'>('');
  const askedAt = useRef(0);
  /** Where the player was when its address ended. */
  const left = useRef<{ at: number; wasPlaying: boolean } | null>(null);

  const fail = (reason: string) => {
    setAddress(undefined);
    setFailure(reason);
  };

  useEffect(() => {
    let gone = false;
    askedAt.current = Date.now();
    refreshSignedUrl({ signedUrl: src }).then(
      (fresh) => { if (!gone) setAddress(fresh); },
      (err) => { if (!gone) fail([400, 403, 404].includes(err?.status) ? GONE : FAILED); },
    );
    return () => { gone = true; };
  }, [src, attempt]);

  const askAgain = () => {
    setFailure('');
    setAttempt((n) => n + 1);
  };

  const handleError = (video: HTMLVideoElement) => {
    if (Date.now() - askedAt.current < STILL_NEW_MS) {
      fail(FAILED);
      return;
    }
    left.current = { at: video.currentTime, wasPlaying: !video.paused };
    askAgain();
  };

  const goOn = (video: HTMLVideoElement) => {
    if (!left.current) return;
    const { at, wasPlaying } = left.current;
    left.current = null;
    video.currentTime = at;
    if (wasPlaying) video.play().catch(() => {}); // the browser may want a new press
  };

  const save = () => {
    if (saving === 'busy') return;
    setSaving('busy');
    downloadStoredFile({ file_url: src, original_name: 'generated_video.mp4' })
      .then(() => setSaving(''), () => setSaving('failed'));
  };

  if (failure === GONE) {
    return (
      <>
        {link}
        <span role="alert" className="mt-1 block text-xs text-ink-muted">{GONE}</span>
      </>
    );
  }

  return (
    <span className="my-2 block whitespace-normal">
      {failure ? (
        <span className="flex w-[28rem] max-w-full flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-line bg-canvas px-3 py-2">
          <span role="alert" className="min-w-0 flex-1 basis-40 text-sm text-ink">{failure}</span>
          <Button type="button" size="sm" variant="secondary" onClick={askAgain}>Try again</Button>
        </span>
      ) : address ? (
        <video
          src={address}
          controls
          playsInline
          preload="metadata"
          aria-labelledby={`${id}-name`}
          onError={(e) => handleError(e.currentTarget)}
          onLoadedMetadata={(e) => goOn(e.currentTarget)}
          className={`block ${BOX}`}
        />
      ) : (
        <span role="status" className={`flex items-center justify-center text-xs text-ink-muted ${BOX}`}>Loading the video...</span>
      )}
      <span className="mt-1.5 flex w-[28rem] max-w-full flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <span id={`${id}-name`} className="min-w-0 text-xs text-ink-muted [overflow-wrap:anywhere]">{children}</span>
        <Button
          type="button"
          size="sm"
          variant="secondary"
          id={`${id}-save`}
          aria-labelledby={`${id}-save ${id}-name`}
          aria-disabled={saving === 'busy'}
          onClick={save}
          className="shrink-0 aria-disabled:opacity-50"
        >
          {saving === 'busy'
            ? <Loader2 size={12} aria-hidden className="animate-spin motion-reduce:animate-none" />
            : <Download size={12} aria-hidden />}
          Download
        </Button>
      </span>
      {saving === 'failed' && (
        <span role="alert" className="mt-1 block text-xs text-danger">The video could not be downloaded. Try again.</span>
      )}
    </span>
  );
}

export interface LinkProps {
  href?: string;
  children?: ReactNode;
}

/** For the links of a text: the link, or the player when it leads to a stored video. Call it outside a component. */
export const linkOr = (Link: ComponentType<LinkProps>) => ({ href, children }: LinkProps) => {
  const link = <Link href={href}>{children}</Link>;
  return isStoredVideo(href) ? <ModelVideo src={href} link={link}>{children}</ModelVideo> : link;
};
