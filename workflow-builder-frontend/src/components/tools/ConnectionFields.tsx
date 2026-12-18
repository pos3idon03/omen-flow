import Input from '../shared/Input';
import Select from '../shared/Select';
import TextArea from '../shared/TextArea';
import NameValueRows from './NameValueRows';
import { isStdioCommand, STDIO_COMMANDS } from '../../types/tool';
import type { TransportType } from '../../types/tool';
import type { Connection, ConnectionProblem } from '../../utils/toolConnection';

/** How a custom tool is reached. The auth method and headers of a URL are in the form after it. */
export default function ConnectionFields({
  value, onChange, enterAgain, invalid,
}: {
  value: Connection;
  onChange: (value: Connection) => void;
  enterAgain: string;
  invalid: ConnectionProblem | null;
}) {
  return (
    <>
      <Select
        label="Connection"
        value={value.transport}
        onChange={(e) => onChange({ ...value, transport: e.target.value as TransportType })}
        options={[
          { value: 'http', label: 'HTTP (streamable)' },
          { value: 'sse', label: 'SSE (older servers)' },
          { value: 'stdio', label: 'Command (uvx / npx)' },
        ]}
      />
      {value.transport === 'stdio' ? (
        <>
          <Select
            label="Command"
            value={value.command}
            onChange={(e) => onChange({ ...value, command: e.target.value })}
            options={[
              ...(isStdioCommand(value.command) ? [] : [{ value: value.command, label: `${value.command || 'None'} (not supported)` }]),
              ...STDIO_COMMANDS,
            ]}
            className={invalid?.at === 'command' ? 'border-spotify-red' : ''}
            aria-invalid={invalid?.at === 'command' || undefined}
          />
          <div className="space-y-1.5">
            <TextArea
              id="tool-args"
              label="Arguments (one per line)"
              placeholder="alpaca-mcp-server"
              value={value.args}
              onChange={(e) => onChange({ ...value, args: e.target.value })}
              rows={3}
              className={`font-mono text-sm ${invalid?.at === 'args' ? 'border-spotify-red' : ''}`}
              aria-invalid={invalid?.at === 'args' || undefined}
              aria-describedby="tool-args-hint"
              spellCheck={false}
            />
            <p id="tool-args-hint" className="text-sm text-spotify-silver">
              Every builder can see the arguments. Put keys and passwords in environment variables.
            </p>
          </div>
          <NameValueRows
            legend="Environment variables (optional)"
            noun="variable"
            rows={value.env}
            onChange={(env) => onChange({ ...value, env })}
            enterAgain={enterAgain}
            invalid={invalid}
          />
        </>
      ) : (
        <Input
          label="MCP Server URL"
          placeholder="https://mcp-server.example.com/mcp"
          value={value.url}
          onChange={(e) => onChange({ ...value, url: e.target.value })}
          className={invalid?.at === 'url' ? 'border-spotify-red' : ''}
          aria-invalid={invalid?.at === 'url' || undefined}
        />
      )}
    </>
  );
}
