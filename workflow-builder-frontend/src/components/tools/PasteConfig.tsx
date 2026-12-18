import { useRef, useState } from 'react';
import { ClipboardPaste } from 'lucide-react';
import Button from '../shared/Button';
import SaveError from '../shared/SaveError';
import Select from '../shared/Select';
import TextArea from '../shared/TextArea';
import { findServers, readServer } from '../../utils/mcpConfig';
import type { PastedServer } from '../../utils/mcpConfig';

/** Fills the tool form from the JSON that MCP servers have in their documentation. The text can hold keys: it is only kept here. */
export default function PasteConfig({ onFill }: { onFill: (name: string, server: PastedServer) => void }) {
  const toggleRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  const [names, setNames] = useState<string[]>([]);
  const [chosen, setChosen] = useState('');
  const [error, setError] = useState('');
  const [filled, setFilled] = useState(false);

  const edit = (value: string) => {
    setText(value);
    setNames([]); setChosen(''); setError('');
  };

  const fill = () => {
    setError('');
    try {
      const servers = findServers(text);
      if (servers.length > 1 && !names.length) {
        setNames(servers.map(([name]) => name));
        return;
      }
      const [name, server] = servers.length > 1 ? servers.find(([n]) => n === chosen)! : servers[0];
      onFill(name, readServer(server));
      edit('');
      setOpen(false);
      setFilled(true);
      // The button that had the focus goes away.
      toggleRef.current?.querySelector('button')?.focus();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <div className="shrink-0 space-y-3">
      <div ref={toggleRef} className="flex flex-wrap items-center gap-3">
        <Button
          type="button" size="sm" variant="secondary" aria-expanded={open}
          onClick={() => { setOpen(!open); setFilled(false); edit(''); }}
        >
          <ClipboardPaste size={14} /> Paste JSON config
        </Button>
        <p role="status" className="text-sm text-spotify-silver">
          {filled && 'The form is filled in. Check it, then save.'}
          {names.length > 0 && `This config has ${names.length} servers. Choose the one to add.`}
        </p>
      </div>
      {open && (
        <div className="space-y-3">
          <TextArea
            label="JSON config"
            placeholder={'{"mcpServers": {"alpaca": {"command": "uvx", "args": ["alpaca-mcp-server"]}}}'}
            value={text}
            onChange={(e) => edit(e.target.value)}
            rows={6}
            className="font-mono text-sm"
            autoFocus
            autoComplete="off"
            spellCheck={false}
          />
          {names.length > 0 && (
            <Select
              label="Server"
              value={chosen}
              onChange={(e) => { setChosen(e.target.value); setError(''); }}
              options={[{ value: '', label: 'Choose a server' }, ...names.map((name) => ({ value: name, label: name }))]}
            />
          )}
          <SaveError text={error} />
          <Button type="button" size="sm" onClick={fill} disabled={!text.trim() || (names.length > 0 && !chosen)}>
            Fill in the form
          </Button>
        </div>
      )}
    </div>
  );
}
