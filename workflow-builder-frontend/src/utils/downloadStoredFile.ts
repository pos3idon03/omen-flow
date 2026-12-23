import { refreshSignedUrl } from '../api/storedFile';
import type { Attachment } from '../types/execution';

/** Has the browser save a stored file. Asks for a new address each time: the one in a message ends after an hour. */
export async function downloadStoredFile(
  { storage_path, file_url, original_name }: Pick<Attachment, 'storage_path' | 'file_url' | 'original_name'>,
): Promise<void> {
  const a = document.createElement('a');
  a.href = await refreshSignedUrl({ storagePath: storage_path, signedUrl: file_url });
  a.download = original_name;
  // A storage on another host can show the file instead of saving it: not in place of the app.
  a.target = '_blank';
  a.rel = 'noopener noreferrer';
  document.body.appendChild(a);
  a.click();
  a.remove();
}
