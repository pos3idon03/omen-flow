import { useEffect, useState } from 'react';

interface Picture {
  /** Where the picture is. */
  address?: string;
  /** The picture as a file of this page, for `<img>`. */
  src?: string;
  failed?: boolean;
}

/**
 * Loads a picture from an address that the server gave. The policy of the page (nginx.conf) lets `<img>` load
 * from no other server, so that no text can make it do so: this is the only way in.
 * `find` must stay the same function while it means the same picture. Without it there is none.
 */
export function usePicture(find?: () => Promise<string>): Picture {
  const [picture, setPicture] = useState<Picture>({});

  useEffect(() => {
    let gone = false;
    let src: string | undefined;
    setPicture({});
    if (!find) return;
    const load = async () => {
      const address = await find();
      if (gone) return;
      const response = await fetch(address, { credentials: 'omit', referrerPolicy: 'no-referrer' });
      if (!response.ok) throw new Error(`The picture could not be loaded: ${response.status}`);
      const file = await response.blob();
      if (gone) return;
      src = URL.createObjectURL(file);
      setPicture({ address, src });
    };
    load().catch(() => { if (!gone) setPicture({ failed: true }); });
    return () => {
      gone = true;
      if (src) URL.revokeObjectURL(src);
    };
  }, [find]);

  return picture;
}
