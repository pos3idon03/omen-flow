import { useCallback, useState, type ComponentType, type MouseEvent, type ReactNode } from 'react';
import { Download, Loader2 } from 'lucide-react';
import { defaultUrlTransform } from 'react-markdown';
import { isSignedAddress, refreshSignedUrl } from '../../api/storedFile';
import { usePicture } from '../../hooks/usePicture';
import { downloadStoredFile } from '../../utils/downloadStoredFile';
import { VisibleText } from './ActionArguments';
import Button from './Button';
import type { LinkProps } from './ModelVideo';
import ShownLink from './ShownLink';

interface ImageProps {
  src?: string;
  alt?: string;
}

const LOOK = 'max-w-full rounded-lg border border-line shadow-float';

/** The endings of what `usePicture` shows. */
const PICTURE = /\.(png|jpe?g|gif|webp|avif|bmp)$/i;

const isInText = (src?: string) => /^data:image\//i.test(src ?? '');

/** For `urlTransform` of ReactMarkdown, which drops pictures that are in the text itself. */
export function keepInlineImages(url: string, key: string): string {
  return key === 'src' && isInText(url) ? url : defaultUrlTransform(url);
}

/** What is used here of a node of the parsed text. */
interface Node {
  type: string;
  value?: string;
  tagName?: string;
  properties?: Record<string, unknown>;
  children?: Node[];
}

/** The path of a file in the storage: its query is another one each time it is signed. */
function storedPath(address: unknown): string | undefined {
  return typeof address === 'string' && isSignedAddress(address) ? new URL(address, window.location.href).pathname : undefined;
}

const textOf = (node: Node): string => node.value ?? node.children?.map(textOf).join('') ?? '';
const hasImage = (node: Node): boolean => node.tagName === 'img' || !!node.children?.some(hasImage);

/**
 * For `rehypePlugins`: shows the picture that a link leads to, unless the text shows that file already. It takes the
 * place of a bare address. A link with words stays, as its sentence needs them, and the picture ends the paragraph.
 * Not for a text from outside, which loads no image.
 */
export function showLinkedPictures() {
  return function show(tree: Node) {
    const shown = new Set<string>();
    const visit = (node: Node, see: (node: Node, parent: Node) => void) => {
      node.children?.forEach((child) => {
        see(child, node);
        visit(child, see);
      });
    };
    visit(tree, (node) => {
      const path = node.tagName === 'img' && storedPath(node.properties?.src);
      if (path) shown.add(path);
    });
    visit(tree, (node, parent) => {
      if (node.tagName !== 'a' || hasImage(node)) return;
      const src = node.properties?.href;
      const path = storedPath(src);
      if (!path || !PICTURE.test(path) || shown.has(path)) return;
      shown.add(path);
      const words = textOf(node);
      if (isSignedAddress(words)) {
        Object.assign(node, { tagName: 'img', properties: { src, dataLink: 'address' }, children: [] });
      } else {
        parent.children!.push({ type: 'element', tagName: 'img', properties: { src, alt: words, dataLink: 'words' }, children: [] });
      }
    });
  };
}

/** An image that is not loaded: nothing asks its server before somebody follows the link. */
export function ImageLink({ src, alt }: ImageProps) {
  return <ShownLink href={src}>Image, not loaded{alt && <>: <VisibleText text={alt} /></>}</ShownLink>;
}

/** Made of `<span>`, because an image stands inside a paragraph. */
function DownloadImage({ file, alt }: { file: string; alt?: string }) {
  const [saving, setSaving] = useState<'' | 'busy' | 'failed'>('');

  const save = (e: MouseEvent) => {
    // The picture can stand in a link, which is not to be followed.
    e.preventDefault();
    e.stopPropagation();
    if (saving === 'busy') return;
    setSaving('busy');
    downloadStoredFile({ file_url: file, original_name: `generated_image${PICTURE.exec(file)?.[0].toLowerCase() ?? ''}` })
      .then(() => setSaving(''), () => setSaving('failed'));
  };

  return (
    <>
      <Button
        type="button"
        size="sm"
        variant="ghost"
        aria-label={alt ? `Download image: ${alt}` : 'Download image'}
        title="Download image"
        aria-disabled={saving === 'busy'}
        onClick={save}
        className="mt-1 aria-disabled:opacity-50 [@media(pointer:coarse)]:min-w-11"
      >
        {saving === 'busy'
          ? <Loader2 size={16} aria-hidden className="animate-spin motion-reduce:animate-none" />
          : <Download size={16} aria-hidden />}
      </Button>
      {saving === 'failed' && (
        <span role="alert" className="mt-1 block text-xs text-danger">The image could not be downloaded. Try again.</span>
      )}
    </>
  );
}

/** The app's own server says where the file is. It does not know what is somebody else's. */
function StoredImage({ src, alt, fallback }: { src: string; alt?: string; fallback: ReactNode }) {
  // The server needs only the path. The query still grows while the text arrives, and would ask again each time.
  const file = src.split(/[?#]/)[0];
  const find = useCallback(() => refreshSignedUrl({ signedUrl: file }), [file]);
  const picture = usePicture(find);
  if (picture.failed) return <>{fallback}</>;
  if (!picture.src) return <span className="my-2 block text-xs text-ink-muted">Loading the image...</span>;
  return (
    <span className="my-2 block">
      <a href={picture.address} target="_blank" rel="noopener noreferrer" className="block">
        <img src={picture.src} alt={alt || 'Generated image'} className={LOOK} />
      </a>
      <DownloadImage file={file} alt={alt} />
    </span>
  );
}

/**
 * An image in the text of a model. What the model has read can have told it to write one whose address carries
 * data to another server, so only a file of the app's own storage, or an image in the text itself, is shown.
 */
export default function ModelImage({ src, alt, fallback = <ImageLink src={src} alt={alt} /> }: ImageProps & { fallback?: ReactNode }) {
  if (isInText(src)) return <img src={src} alt={alt || 'Generated image'} className={`my-2 ${LOOK}`} />;
  if (src && isSignedAddress(src)) return <StoredImage src={src} alt={alt} fallback={fallback} />;
  return <>{fallback}</>;
}

/**
 * For the images of a text, with those of `showLinkedPictures`: one that cannot be loaded leaves the link that it was
 * made from, which each app opens in its own way. Call it outside a component.
 */
export const imageOr = (Link: ComponentType<LinkProps>) =>
  ({ src, alt, 'data-link': link }: ImageProps & { 'data-link'?: 'address' | 'words' }) => (
    <ModelImage
      src={src}
      alt={alt}
      fallback={link === 'address' ? <Link href={src}>{src}</Link> : link === 'words' ? null : undefined}
    />
  );
