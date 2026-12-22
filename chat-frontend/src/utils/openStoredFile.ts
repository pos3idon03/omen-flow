import { refreshSignedUrl } from '../api/storedFile';
import { useUIStore } from '../stores/uiStore';

const NOT_THERE = 'This file cannot be opened: it is not there any more, or it belongs to somebody else.';
const FAILED = 'This file could not be opened. Try again.';

/** Opens a file of the storage at a fresh address. Never at the one that was saved: that can lead anywhere. */
export async function openStoredFile(signedUrl: string, storagePath?: string): Promise<void> {
  try {
    window.open(await refreshSignedUrl({ storagePath, signedUrl }), '_blank', 'noopener,noreferrer');
  } catch (err) {
    useUIStore.getState().addToast((err as { status?: number }).status === 404 ? NOT_THERE : FAILED, 'error');
  }
}
