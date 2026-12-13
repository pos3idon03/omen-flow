import apiClient from './client';

/** Whether the address has the form of a file in the storage of the app. Any server can have such addresses. */
export function isSignedAddress(href: string | undefined): boolean {
  if (!href?.trim()) return false;
  try {
    return new URL(href).pathname.includes('/storage/v1/object/sign/');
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
