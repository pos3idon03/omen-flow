import apiClient from './client';

/**
 * Whether the address has the form of a file in the storage of the app: on a web server, or beginning with one `/`
 * on this one. Any server can have such addresses, so it is only good for asking `refreshSignedUrl`.
 */
export function isSignedAddress(href: string | undefined): boolean {
  const address = href?.trim() ?? '';
  const isWhole = /^https?:\/\//i.test(address);
  if (!isWhole && !/^\/(?![/\\])/.test(address)) return false;
  try {
    const { origin, pathname } = new URL(address, window.location.href);
    // The browser leaves out a tab or a line break, which can hide a second `/`.
    return (isWhole || origin === window.location.origin) && pathname.includes('/storage/v1/object/sign/');
  } catch {
    return false;
  }
}

/** The server's own new address for a file. Only the path of `signedUrl` is used, never its host. */
export async function refreshSignedUrl(params: { storagePath?: string; signedUrl?: string }): Promise<string> {
  const { data } = await apiClient.post<{ signed_url: string }>('/attachments/refresh-url', {
    storage_path: params.storagePath,
    signed_url: params.signedUrl,
  });
  return data.signed_url;
}
