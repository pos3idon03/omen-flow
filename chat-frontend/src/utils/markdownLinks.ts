const DOCUMENT_EXTENSIONS = new Set([
  'pdf',
  'doc',
  'docx',
  'xls',
  'xlsx',
  'ppt',
  'pptx',
  'txt',
  'csv',
  'zip',
  'rtf',
  'odt',
]);

function pathnameExtension(pathname: string): string | null {
  const lastDot = pathname.lastIndexOf('.');
  if (lastDot === -1) return null;
  return pathname.slice(lastDot + 1).toLowerCase();
}

/** True when URL pathname ends with a known document extension (query string ignored). */
export function isDocumentUrl(href: string | undefined): boolean {
  if (!href?.trim()) return false;
  try {
    const url = new URL(href);
    const ext = pathnameExtension(url.pathname);
    return ext !== null && DOCUMENT_EXTENSIONS.has(ext);
  } catch {
    return false;
  }
}

/** True when URL points to a Supabase Storage signed object. */
export function isSupabaseSignedUrl(href: string | undefined): boolean {
  if (!href?.trim()) return false;
  try {
    const url = new URL(href);
    return url.pathname.includes('/storage/v1/object/sign/');
  } catch {
    return false;
  }
}

/** Basename from path for the `download` attribute; undefined if not derivable. */
export function suggestedDownloadFilename(href: string): string | undefined {
  try {
    const url = new URL(href);
    const segments = url.pathname.split('/').filter(Boolean);
    const last = segments.pop();
    if (!last) return undefined;
    return decodeURIComponent(last);
  } catch {
    return undefined;
  }
}
