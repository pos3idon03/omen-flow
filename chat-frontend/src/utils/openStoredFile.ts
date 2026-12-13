import { refreshSignedUrl } from '../api/storedFile';
import { useUIStore } from '../stores/uiStore';

const NOT_THERE = 'This file cannot be opened: it is not there any more, or it belongs to somebody else.';

/** Opens a file of the storage at a fresh address. The one that was saved is tried when the server cannot give one. */
export async function openStoredFile(signedUrl: string, storagePath?: string): Promise<void> {
  let address = signedUrl;
  try {
    address = await refreshSignedUrl({ storagePath, signedUrl });
  } catch (err) {
    if ((err as { status?: number }).status === 404) {
      useUIStore.getState().addToast(NOT_THERE, 'error');
      return;
    }
  }
  window.open(address, '_blank', 'noopener,noreferrer');
}
