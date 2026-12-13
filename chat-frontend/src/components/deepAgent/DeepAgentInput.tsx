import { useState, useRef, useCallback, type KeyboardEvent } from 'react';
import { Send, Sparkles, Loader2 } from 'lucide-react';
import { useDeepAgentStore } from '../../stores/deepAgentStore';
import { useKeptText } from '../../hooks/useKeptText';

export default function DeepAgentInput() {
  const [text, setText] = useState('');
  useKeptText(text, setText);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const running = useDeepAgentStore((s) => s.running);
  const sendMessage = useDeepAgentStore((s) => s.sendMessage);

  const canSend = text.trim().length > 0 && !running;

  const handleSend = useCallback(() => {
    if (!canSend) return;
    sendMessage(text.trim());
    setText('');
    setTimeout(() => textareaRef.current?.focus(), 0);
  }, [canSend, text, sendMessage]);

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleInput = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 120)}px`;
  };

  return (
    <div className="w-full max-w-2xl mx-auto mt-8">
      <div className="flex items-center gap-2 mb-2 px-1">
        <Sparkles size={14} className="text-spotify-green" />
        <span className="text-xs text-spotify-silver">
          Deep Agent — orchestrate multiple agents for ad-hoc tasks
        </span>
      </div>
      <div className="rounded-2xl border border-spotify-gray bg-spotify-darkgray shadow-lg px-4 py-3
        has-[textarea:focus-visible]:ring-2 has-[textarea:focus-visible]:ring-spotify-green">
        <textarea
          ref={textareaRef}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onInput={handleInput}
          onKeyDown={handleKeyDown}
          placeholder="Ask anything — I'll plan and execute across your agents..."
          aria-label="Message"
          rows={1}
          disabled={running}
          className="w-full resize-none min-h-[40px] max-h-[120px] py-2 px-1
            bg-transparent text-spotify-white placeholder-spotify-lightgray
            focus:outline-none text-sm"
        />
        <div className="flex items-center justify-end pt-1">
          {text.trim() && (
            <button
              type="button"
              aria-label="Send"
              onClick={handleSend}
              disabled={!canSend}
              className="shrink-0 w-11 h-11 md:w-9 md:h-9 flex items-center justify-center rounded-full
                focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green focus-visible:ring-offset-2
                bg-spotify-green text-white
                hover:bg-spotify-green-light active:scale-95
                disabled:opacity-50 disabled:pointer-events-none
                transition-opacity duration-200"
            >
              {running ? (
                <Loader2 size={16} className="animate-spin" />
              ) : (
                <Send size={16} />
              )}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
