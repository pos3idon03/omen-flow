/**
 * For a button that takes the place of the one that was just pressed: it does nothing for the second press of a
 * double click, which was meant for the other. `detail` counts the presses, and is 0 for the keyboard.
 */
export const firstPress = (act: () => void) => (e: { detail: number }) => {
  if (e.detail < 2) act();
};
