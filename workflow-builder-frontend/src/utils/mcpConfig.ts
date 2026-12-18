import { isStdioCommand, STDIO_COMMANDS } from '../types/tool';
import type { StdioCommand } from '../types/tool';

export type PastedServer =
  | { transport: 'stdio'; command: StdioCommand; args: string[]; env: Record<string, string> }
  | { transport: 'http' | 'sse'; url: string; headers: Record<string, string> };

type Json = Record<string, unknown>;

const URL_TRANSPORTS = new Map<string, 'http' | 'sse'>([
  ['http', 'http'], ['streamable-http', 'http'], ['streamable_http', 'http'], ['sse', 'sse'],
]);

/** What an editor fills in itself, like ${input:key} of VS Code. Here the person has to enter it. */
const PLACEHOLDER = /\$\{[^}]*\}/;

const isObject = (value: unknown): value is Json =>
  typeof value === 'object' && value !== null && !Array.isArray(value);
const isPlain = (value: unknown) => ['string', 'number', 'boolean'].includes(typeof value);

/** The servers of a pasted config by name. One that stands alone has the name ''. No message repeats a pasted value. */
export function findServers(text: string): [string, unknown][] {
  let config: unknown;
  try {
    config = JSON.parse(text);
  } catch {
    throw new Error('This is not valid JSON. Check for a missing brace or quote, a comment, or a comma after the last entry.');
  }
  if (isObject(config)) {
    const block = config.mcpServers ?? config.servers;
    if (isObject(block) && Object.keys(block).length > 0) return Object.entries(block);
    if (!block && (config.command || config.url)) return [['', config]];
  }
  throw new Error('No server found. Paste a block with "mcpServers" or "servers", or one server with a "command" or a "url".');
}

function readValues(values: unknown, field: string): Record<string, string> {
  if (values == null) return {};
  if (!isObject(values)) throw new Error(`"${field}" must be an object with names and values.`);
  return Object.fromEntries(Object.entries(values).map(([name, value]) => {
    if (!isPlain(value)) throw new Error(`The value of "${name}" in "${field}" must be a text.`);
    return [name, PLACEHOLDER.test(String(value)) ? '' : String(value)];
  }));
}

function readArgs(args: unknown): string[] {
  if (args == null) return [];
  if (!Array.isArray(args)) throw new Error('"args" must be a list.');
  return args.map((arg, i) => {
    const text = String(arg);
    // The form has one argument per line.
    if (!isPlain(arg) || !text || text !== text.trim() || /[\r\n]/.test(text)) {
      throw new Error(`Argument ${i + 1} must be a text on one line, without spaces around it.`);
    }
    return text;
  });
}

/** One server of a config as the tool form holds it. Throws what the person has to change. */
export function readServer(server: unknown): PastedServer {
  if (isObject(server) && typeof server.command === 'string' && server.command.trim()) {
    const command = server.command.trim().split(/[\\/]/).pop()!.replace(/\.(exe|cmd)$/i, '');
    if (!isStdioCommand(command)) {
      const supported = STDIO_COMMANDS.map((c) => c.value);
      throw new Error(`Only ${supported.join(' and ')} are supported, not ${command}. Look for a ${supported.join(', ')} or URL setup in the server's documentation.`);
    }
    return { transport: 'stdio', command, args: readArgs(server.args), env: readValues(server.env, 'env') };
  }
  if (isObject(server) && typeof server.url === 'string' && server.url.trim()) {
    const type = String(server.type ?? server.transport ?? 'http').toLowerCase();
    const transport = URL_TRANSPORTS.get(type);
    if (!transport) {
      throw new Error(`The type "${type}" is not supported for a server with a URL. Use http or sse.`);
    }
    return { transport, url: server.url.trim(), headers: readValues(server.headers, 'headers') };
  }
  throw new Error('This server has neither a "command" nor a "url".');
}
