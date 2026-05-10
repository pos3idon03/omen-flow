/**
 * Ensure a post-login redirect path is a safe relative path.
 *
 * Rejects absolute URLs and protocol-relative URLs (`//evil.com`)
 * that could be abused for open-redirect attacks.
 */
export function sanitizeRedirectPath(path: string | undefined | null): string {
  if (!path || !path.startsWith('/') || path.startsWith('//')) {
    return '/';
  }
  return path;
}
