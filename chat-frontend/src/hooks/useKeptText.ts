import { useEffect, type Dispatch, type SetStateAction } from 'react';
import { setTyped, takeKept } from '../utils/signInEnd';

/** For the message box of a page: what stands in it when the sign-in ends is there again after the next one. */
export function useKeptText(text: string, setText: Dispatch<SetStateAction<string>>): void {
  useEffect(() => {
    const kept = takeKept();
    if (kept) setText((now) => now || kept);
    return () => setTyped('');
  }, [setText]);

  useEffect(() => setTyped(text), [text]);
}
