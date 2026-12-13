import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type { ReactNode } from 'react';
import { isDocumentUrl, isSupabaseSignedUrl, suggestedDownloadFilename } from '../../utils/markdownLinks';
import { refreshSignedUrl } from '../../api/chat';
import { VisibleText } from './ActionArguments';

interface MarkdownContentProps {
  content?: string;
  text?: string;
  className?: string;
  variant?: 'default' | 'compact';
  /** The text can come from anywhere: loads no image, and shows the real address of each link. */
  untrusted?: boolean;
}

function handleSignedLinkClick(href: string, e: React.MouseEvent<HTMLAnchorElement>) {
  e.preventDefault();
  const anchor = e.currentTarget;
  anchor.style.opacity = '0.5';
  refreshSignedUrl({ signedUrl: href })
    .then((freshUrl) => window.open(freshUrl, '_blank', 'noopener,noreferrer'))
    .catch(() => window.open(href, '_blank', 'noopener,noreferrer'))
    .finally(() => { anchor.style.opacity = ''; });
}

/** The address as the browser will use it: a look-alike host shows its real name. */
function realAddress(href?: string): string {
  if (!href) return '';
  try {
    return new URL(href, window.location.href).href;
  } catch {
    return href;
  }
}

function ShownLink({ href, children }: { href?: string; children?: ReactNode }) {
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

const untrustedComponents = {
  a: ShownLink,
  img: ({ src, alt }: { src?: string; alt?: string }) => (
    <ShownLink href={src}>Image, not loaded{alt ? `: ${alt}` : ''}</ShownLink>
  ),
};

export default function MarkdownContent({
  content,
  text,
  className,
  variant = 'default',
  untrusted = false,
}: MarkdownContentProps) {
  const resolvedContent = content ?? text ?? '';
  const containerClass = className
    ?? (variant === 'compact' ? 'max-w-none break-words text-xs' : 'max-w-none break-words text-sm');

  return (
    <div className={containerClass}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }: { href?: string; children?: ReactNode }) => {
            const doc = isDocumentUrl(href);
            const signed = isSupabaseSignedUrl(href);
            const downloadName = doc && href ? suggestedDownloadFilename(href) : undefined;

            if (signed && href) {
              return (
                <a
                  href={href}
                  onClick={(e) => handleSignedLinkClick(href, e)}
                  {...(downloadName ? { download: downloadName } : {})}
                  {...(doc ? { title: 'Download file' } : {})}
                  className="text-spotify-green underline hover:brightness-110 transition-opacity"
                >
                  {children}
                </a>
              );
            }

            return (
              <a
                href={href}
                target="_blank"
                rel="noopener noreferrer"
                {...(downloadName ? { download: downloadName } : {})}
                {...(doc ? { title: 'Download file' } : {})}
                className="text-spotify-green underline hover:brightness-110"
              >
                {children}
              </a>
            );
          },
          h1: ({ children }: { children?: ReactNode }) => (
            <h1 className="text-xl font-bold mb-3 mt-4 first:mt-0 text-spotify-white">{children}</h1>
          ),
          h2: ({ children }: { children?: ReactNode }) => (
            <h2 className="text-lg font-bold mb-2 mt-3 first:mt-0 text-spotify-white">{children}</h2>
          ),
          h3: ({ children }: { children?: ReactNode }) => (
            <h3 className="text-base font-semibold mb-2 mt-3 first:mt-0 text-spotify-white">{children}</h3>
          ),
          h4: ({ children }: { children?: ReactNode }) => (
            <h4 className="text-sm font-semibold mb-1.5 mt-2 first:mt-0 text-spotify-white">{children}</h4>
          ),
          h5: ({ children }: { children?: ReactNode }) => (
            <h5 className="text-xs font-semibold mb-1 mt-2 first:mt-0 text-spotify-lightgray">{children}</h5>
          ),
          h6: ({ children }: { children?: ReactNode }) => (
            <h6 className="text-xs font-medium mb-1 mt-2 first:mt-0 text-spotify-lightgray">{children}</h6>
          ),
          p: ({ children }: { children?: ReactNode }) => (
            <p className="text-sm mb-2 leading-relaxed last:mb-0 whitespace-pre-wrap">{children}</p>
          ),
          ul: ({ children }: { children?: ReactNode }) => (
            <ul className="text-sm list-disc pl-5 mb-2 space-y-1 marker:text-spotify-lightgray">{children}</ul>
          ),
          ol: ({ children }: { children?: ReactNode }) => (
            <ol className="text-sm list-decimal pl-5 mb-2 space-y-1 marker:text-spotify-lightgray">{children}</ol>
          ),
          li: ({ children }: { children?: ReactNode }) => (
            <li className="text-sm leading-relaxed">{children}</li>
          ),
          blockquote: ({ children }: { children?: ReactNode }) => (
            <blockquote className="border-l-2 border-spotify-gray pl-3 my-2 text-spotify-lightgray italic">
              {children}
            </blockquote>
          ),
          hr: () => <hr className="border-spotify-gray/60 my-3" />,
          strong: ({ children }: { children?: ReactNode }) => (
            <strong className="font-semibold text-spotify-white">{children}</strong>
          ),
          em: ({ children }: { children?: ReactNode }) => <em className="italic">{children}</em>,
          del: ({ children }: { children?: ReactNode }) => <del className="opacity-80">{children}</del>,
          code: ({ children, className: codeClassName }: { children?: ReactNode; className?: string }) => {
            // Also one without a language: only a block keeps its line breaks.
            const isBlock = codeClassName?.startsWith('language-') || String(children).includes('\n');
            if (isBlock) {
              return (
                <pre className="bg-spotify-black/50 rounded-lg p-3 overflow-x-auto my-2 text-xs">
                  <code className={codeClassName}>{children}</code>
                </pre>
              );
            }
            return <code className="bg-spotify-black/50 rounded px-1 py-0.5 text-xs">{children}</code>;
          },
          pre: ({ children }: { children?: ReactNode }) => <>{children}</>,
          table: ({ children }: { children?: ReactNode }) => (
            <div className="overflow-x-auto my-2">
              <table className="text-xs border-collapse w-full">{children}</table>
            </div>
          ),
          thead: ({ children }: { children?: ReactNode }) => (
            <thead className="bg-spotify-darkgray">{children}</thead>
          ),
          tbody: ({ children }: { children?: ReactNode }) => <tbody>{children}</tbody>,
          th: ({ children }: { children?: ReactNode }) => (
            <th className="border border-spotify-gray px-2 py-1 text-left font-semibold">
              {children}
            </th>
          ),
          td: ({ children }: { children?: ReactNode }) => (
            <td className="border border-spotify-gray px-2 py-1 align-top">{children}</td>
          ),
          input: ({ checked, disabled, type }: { checked?: boolean; disabled?: boolean; type?: string }) => {
            if (type !== 'checkbox') return null;
            return (
              <input
                type="checkbox"
                checked={checked}
                disabled={disabled ?? true}
                readOnly
                className="mr-2 accent-spotify-green align-middle"
              />
            );
          },
          img: ({ src, alt }: { src?: string; alt?: string }) => (
            <a href={src} target="_blank" rel="noopener noreferrer" className="block my-2">
              <img
                src={src}
                alt={alt || 'Generated image'}
                className="max-w-full rounded-lg border border-spotify-gray shadow-md"
                loading="lazy"
              />
            </a>
          ),
          ...(untrusted ? untrustedComponents : {}),
        }}
      >
        {resolvedContent}
      </ReactMarkdown>
    </div>
  );
}
