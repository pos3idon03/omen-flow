import Button from './Button';
import { reportStop, useUnsentStops } from '../../stores/unsentStops';

/** Says that something which the person has stopped may still be at work. */
export default function UnsentStops() {
  const { waiting, failure } = useUnsentStops();
  return (
    <>
      {/* Always there, so that a change in it is read aloud. */}
      <div role="status">
        {waiting > 0 && (
          <p className="border-b border-spotify-gray bg-amber-50 px-4 py-2 text-sm text-amber-800">
            The server has not confirmed your stop yet, so the work may still go on. The stop is sent until the server answers.
          </p>
        )}
      </div>
      {failure && (
        <div role="alert" className="flex items-center gap-3 border-b border-spotify-gray bg-amber-50 px-4 py-2 text-sm text-amber-800">
          <p className="min-w-0 flex-1 break-words">Something you stopped may still go on. {failure}</p>
          <Button
            size="sm"
            variant="secondary"
            className="min-h-[44px] md:min-h-0 shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
            onClick={() => reportStop('')}
          >
            Dismiss
          </Button>
        </div>
      )}
    </>
  );
}
