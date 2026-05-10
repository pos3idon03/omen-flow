import { useState, useRef, useCallback, useEffect } from 'react';
import { Mic, Square } from 'lucide-react';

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

  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      recorderRef.current?.stream.getTracks().forEach((t) => t.stop());
    };
  }, []);

  const start = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream, { mimeType: 'audio/webm' });
      chunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };

      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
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
      onClick={recording ? stop : start}
      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs
        transition-all duration-150 active:scale-95 disabled:opacity-50 disabled:pointer-events-none
        ${
          recording
            ? 'bg-spotify-red text-white animate-pulse'
            : 'bg-spotify-gray text-spotify-silver hover:text-spotify-white hover:bg-spotify-lightgray/30'
        }`}
    >
      {recording ? (
        <>
          <Square size={12} />
          <span>{fmt(elapsed)}</span>
        </>
      ) : (
        <>
          <Mic size={12} />
          <span>Record</span>
        </>
      )}
    </button>
  );
}
