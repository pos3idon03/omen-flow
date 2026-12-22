import { useCallback } from 'react';
import { defaultUrlTransform } from 'react-markdown';
import { isSignedAddress, refreshSignedUrl } from '../../api/storedFile';
import { usePicture } from '../../hooks/usePicture';
import { VisibleText } from './ActionArguments';
import ShownLink from './ShownLink';

interface ImageProps {
  src?: string;
  alt?: string;
}

const LOOK = 'max-w-full rounded-lg border border-spotify-gray shadow-md';

const isInText = (src?: string) => /^data:image\//i.test(src ?? '');

/** For `urlTransform` of ReactMarkdown, which drops pictures that are in the text itself. */
export function keepInlineImages(url: string, key: string): string {
  return key === 'src' && isInText(url) ? url : defaultUrlTransform(url);
}

/** An image that is not loaded: nothing asks its server before somebody follows the link. */
export function ImageLink({ src, alt }: ImageProps) {
  return <ShownLink href={src}>Image, not loaded{alt && <>: <VisibleText text={alt} /></>}</ShownLink>;
}

/** The app's own server says where the file is. It does not know what is somebody else's. */
function StoredImage({ src, alt }: { src: string; alt?: string }) {
  const find = useCallback(() => refreshSignedUrl({ signedUrl: src }), [src]);
  const picture = usePicture(find);
  if (picture.failed) return <ImageLink src={src} alt={alt} />;
  if (!picture.src) return <span className="my-2 block text-xs text-spotify-silver">Loading the image...</span>;
  return (
    <a href={picture.address} target="_blank" rel="noopener noreferrer" className="my-2 block">
      <img src={picture.src} alt={alt || 'Generated image'} className={LOOK} />
    </a>
  );
}

/**
 * An image in the text of a model. What the model has read can have told it to write one whose address carries
 * data to another server, so only a file of the app's own storage, or an image in the text itself, is shown.
 */
export default function ModelImage({ src, alt }: ImageProps) {
  if (isInText(src)) return <img src={src} alt={alt || 'Generated image'} className={`my-2 ${LOOK}`} />;
  if (src && isSignedAddress(src)) return <StoredImage src={src} alt={alt} />;
  return <ImageLink src={src} alt={alt} />;
}
