import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type { ReactNode } from 'react';
import { isDocumentUrl, suggestedDownloadFilename } from '../../utils/markdownLinks';
import { isSignedAddress } from '../../api/storedFile';
import { openStoredFile } from '../../utils/openStoredFile';
import { ImageLink, imageOr, keepInlineImages, showLinkedPictures } from './ModelImage';
import { linkOr, type LinkProps } from './ModelVideo';
import ShownLink from './ShownLink';
import { markHidden } from '../../utils/untrustedMarkdown';

interface MarkdownContentProps {
  content?: string;
  text?: string;
  className?: string;
  variant?: 'default' | 'compact';
  /** The text can come from anywhere: loads no image, marks hidden characters, and shows the real address of each link. */
  untrusted?: boolean;
}

function handleSignedLinkClick(href: string, e: React.MouseEvent<HTMLAnchorElement>) {
  e.preventDefault();
  const anchor = e.currentTarget;
  anchor.style.opacity = '0.5';
  void openStoredFile(href).finally(() => { anchor.style.opacity = ''; });
}

function PlainLink({ href, children }: LinkProps) {
  const doc = isDocumentUrl(href);
  const signed = isSignedAddress(href);
  const downloadName = doc && href ? suggestedDownloadFilename(href) : undefined;

  if (signed && href) {
    return (
      <a
        href={href}
        onClick={(e) => handleSignedLinkClick(href, e)}
        {...(downloadName ? { download: downloadName } : {})}
        {...(doc ? { title: 'Download file' } : {})}
        className="text-accent-ink underline hover:bg-accent-hover transition-opacity"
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
      className="text-accent-ink underline hover:bg-accent-hover"
    >
      {children}
    </a>
  );
}

// Outside the component: a new function at each render would load each image again.
const markdownComponents = {
  a: linkOr(PlainLink),
  h1: ({ children }: { children?: ReactNode }) => (
    <h1 className="text-xl font-semibold mb-3 mt-4 first:mt-0 text-ink">{children}</h1>
  ),
  h2: ({ children }: { children?: ReactNode }) => (
    <h2 className="text-lg font-semibold mb-2 mt-3 first:mt-0 text-ink">{children}</h2>
  ),
  h3: ({ children }: { children?: ReactNode }) => (
    <h3 className="text-base font-semibold mb-2 mt-3 first:mt-0 text-ink">{children}</h3>
  ),
  h4: ({ children }: { children?: ReactNode }) => (
    <h4 className="text-sm font-semibold mb-1.5 mt-2 first:mt-0 text-ink">{children}</h4>
  ),
  h5: ({ children }: { children?: ReactNode }) => (
    <h5 className="text-xs font-semibold mb-1 mt-2 first:mt-0 text-ink-subtle">{children}</h5>
  ),
  h6: ({ children }: { children?: ReactNode }) => (
    <h6 className="text-xs font-medium mb-1 mt-2 first:mt-0 text-ink-subtle">{children}</h6>
  ),
  p: ({ children }: { children?: ReactNode }) => (
    <p className="text-sm mb-2 leading-relaxed last:mb-0 whitespace-pre-wrap">{children}</p>
  ),
  ul: ({ children }: { children?: ReactNode }) => (
    <ul className="text-sm list-disc pl-5 mb-2 space-y-1 marker:text-ink-subtle">{children}</ul>
  ),
  ol: ({ children, start }: { children?: ReactNode; start?: number }) => (
    <ol
      start={start}
      // A long number has no room in the usual space on the left.
      style={start && start > 99 ? { paddingLeft: `${String(start).length + 2}ch` } : undefined}
      className="text-sm list-decimal pl-5 mb-2 space-y-1 marker:text-ink-subtle"
    >
      {children}
    </ol>
  ),
  li: ({ children }: { children?: ReactNode }) => (
    <li className="text-sm leading-relaxed">{children}</li>
  ),
  blockquote: ({ children }: { children?: ReactNode }) => (
    <blockquote className="border-l-2 border-line pl-3 my-2 text-ink-subtle italic">
      {children}
    </blockquote>
  ),
  hr: () => <hr className="border-line my-3" />,
  strong: ({ children }: { children?: ReactNode }) => (
    <strong className="font-semibold text-ink">{children}</strong>
  ),
  em: ({ children }: { children?: ReactNode }) => <em className="italic">{children}</em>,
  del: ({ children }: { children?: ReactNode }) => <del className="opacity-80">{children}</del>,
  code: ({ children, className: codeClassName }: { children?: ReactNode; className?: string }) => {
    // Also one without a language: only a block keeps its line breaks.
    const isBlock = codeClassName?.startsWith('language-') || String(children).includes('\n');
    if (isBlock) {
      return (
        <pre className="bg-canvas rounded-lg p-3 overflow-x-auto my-2 text-xs">
          <code className={codeClassName}>{children}</code>
        </pre>
      );
    }
    return <code className="bg-canvas rounded px-1 py-0.5 text-xs">{children}</code>;
  },
  pre: ({ children }: { children?: ReactNode }) => <>{children}</>,
  table: ({ children }: { children?: ReactNode }) => (
    <div className="overflow-x-auto my-2">
      <table className="text-xs border-collapse w-full">{children}</table>
    </div>
  ),
  thead: ({ children }: { children?: ReactNode }) => (
    <thead className="bg-surface">{children}</thead>
  ),
  tbody: ({ children }: { children?: ReactNode }) => <tbody>{children}</tbody>,
  th: ({ children }: { children?: ReactNode }) => (
    <th className="border border-line px-2 py-1 text-left font-semibold">
      {children}
    </th>
  ),
  td: ({ children }: { children?: ReactNode }) => (
    <td className="border border-line px-2 py-1 align-top">{children}</td>
  ),
  input: ({ checked, disabled, type }: { checked?: boolean; disabled?: boolean; type?: string }) => {
    if (type !== 'checkbox') return null;
    return (
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled ?? true}
        readOnly
        className="mr-2 accent-accent align-middle"
      />
    );
  },
  img: imageOr(PlainLink),
};

const untrustedComponents = { ...markdownComponents, a: linkOr(ShownLink), img: ImageLink };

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
        rehypePlugins={[untrusted ? markHidden : showLinkedPictures]}
        urlTransform={untrusted ? undefined : keepInlineImages}
        components={untrusted ? untrustedComponents : markdownComponents}
      >
        {resolvedContent}
      </ReactMarkdown>
    </div>
  );
}
