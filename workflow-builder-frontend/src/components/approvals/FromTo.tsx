import type { Approval } from '../../types/approval';
import { recipientOf, senderOf, UNKNOWN_SENDER } from '../../utils/approvalText';
import { VisibleText } from '../shared/ActionArguments';

/** From whom an approval comes and to whom it goes, so that the reviewer can reach the sender. */
export default function FromTo({ approval }: { approval: Approval }) {
  const { name, email } = senderOf(approval);
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-sm">
      <dt className="text-spotify-silver">From</dt>
      <dd className="break-words text-spotify-white">
        {name && <VisibleText text={name} />}
        {name && email && ' · '}
        {email && (
          <a
            href={`mailto:${encodeURIComponent(email).replace('%40', '@')}`}
            className="rounded py-1 text-spotify-green underline focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
          >
            <VisibleText text={email} />
          </a>
        )}
        {!name && !email && UNKNOWN_SENDER}
      </dd>
      <dt className="text-spotify-silver">To</dt>
      <dd className="break-words text-spotify-white"><VisibleText text={recipientOf(approval)} /></dd>
    </dl>
  );
}
