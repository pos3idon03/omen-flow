import type { Dispatch, SetStateAction } from 'react';
import { useKeptText } from '../../hooks/useKeptText';

interface KeptTextProps {
  text: string;
  setText: Dispatch<SetStateAction<string>>;
}

/** useKeptText for a panel that can be hidden. Only one text is kept, so only the panel that is shown renders this. */
export default function KeptText({ text, setText }: KeptTextProps) {
  useKeptText(text, setText);
  return null;
}
