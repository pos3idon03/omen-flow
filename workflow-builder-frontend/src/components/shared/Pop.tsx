import { useRef, type HTMLAttributes } from 'react';
import { useExit } from '../../theme/exit';

/** Something that floats and closes with motion: give it the class `menu`, `tip` or `toast` of theme.css. */
export default function Pop(props: HTMLAttributes<HTMLDivElement>) {
  const ref = useRef<HTMLDivElement>(null);
  useExit(ref);
  return <div ref={ref} {...props} />;
}
