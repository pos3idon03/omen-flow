/** What of a canvas text is needed here: its text, and its width as drawn. */
interface Measured {
  text: string;
  readonly width: number;
}

/**
 * Cuts the text of a label with an ellipsis so that it is no wider than `maxWidth`, and says whether it had to.
 * The width is read from the label itself, so any font and size work. A canvas has no hover or reader of its own:
 * the caller shows the full name where a person points, and the list of departments names it in full.
 */
export function fitLabel(label: Measured, full: string, maxWidth: number): boolean {
  label.text = full;
  if (label.width <= maxWidth) return false;
  let kept = 0;
  let low = 0;
  let high = full.length;
  while (low <= high) {
    const mid = Math.floor((low + high) / 2);
    label.text = `${full.slice(0, mid).trimEnd()}…`;
    if (label.width <= maxWidth) {
      kept = mid;
      low = mid + 1;
    } else {
      high = mid - 1;
    }
  }
  label.text = `${full.slice(0, kept).trimEnd()}…`;
  return true;
}
