import { useState, useRef, useCallback, useEffect } from 'react';
import { Mic, Square } from 'lucide-react';
import { firstPress } from '../../utils/firstPress';

interface VoiceRecorderProps {
  onRecorded: (file: File) => void;
  disabled?: boolean;
}

export default function VoiceRecorder({ onRecorded, disabled }: VoiceRecorderProps) {
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<ReturnType<typeof setInterval>>();

  const leftRef = useRef(false);

  useEffect(() => {
    leftRef.current = false;
    return () => {
      leftRef.current = true;
      if (timerRef.current) clearInterval(timerRef.current);
      recorderRef.current?.stream.getTracks().forEach((t) => t.stop());
    };
  }, []);

  const start = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (leftRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const recorder = new MediaRecorder(stream, { mimeType: 'audio/webm' });
      chunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };

      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        // To turn the microphone off also ends the recording.
        if (leftRef.current) return;
        const blob = new Blob(chunksRef.current, { type: 'audio/webm' });
        const name = `voice_${Date.now()}.webm`;
        onRecorded(new File([blob], name, { type: 'audio/webm' }));
      };

      recorder.start();
      recorderRef.current = recorder;
      setRecording(true);
      setElapsed(0);
      timerRef.current = setInterval(() => setElapsed((s) => s + 1), 1000);
    } catch {
      /* microphone not available */
    }
  }, [onRecorded]);

  const stop = useCallback(() => {
    recorderRef.current?.stop();
    recorderRef.current = null;
    setRecording(false);
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = undefined;
    }
  }, []);

  const fmt = (s: number) => {
    const m = Math.floor(s / 60);
    const sec = s % 60;
    return `${m}:${sec.toString().padStart(2, '0')}`;
  };

  return (
    <button
      type="button"
      disabled={disabled}
      onClick={firstPress(recording ? stop : start)}
      aria-label={recording ? `Stop recording, ${fmt(elapsed)}` : undefined}
      className={`inline-flex min-h-[44px] min-w-[44px] md:min-h-0 md:min-w-0 justify-center items-center gap-1.5 px-3 py-1.5
        rounded-full text-xs focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green
        transition-all duration-150 active:scale-95 disabled:opacity-50 disabled:pointer-events-none
        ${
          recording
            ? 'bg-spotify-red text-white animate-pulse'
            : 'bg-spotify-gray text-spotify-silver hover:text-spotify-white hover:bg-spotify-line/30'
        }`}
    >
      {recording ? (
        <>
          <Square size={12} aria-hidden />
          <span>{fmt(elapsed)}</span>
        </>
      ) : (
        <>
          <Mic size={12} aria-hidden />
          <span>Record</span>
        </>
      )}
    </button>
  );
}
