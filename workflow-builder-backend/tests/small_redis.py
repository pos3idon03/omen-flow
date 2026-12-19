"""A Redis on a real socket with the few commands that arq's worker sends, which can drop a connection at any of them."""

import asyncio
import time
from typing import Any


class SmallRedis:
    """``drop_at`` is the number of the command whose connection is cut: ``done`` or not, its sender hears nothing."""

    def __init__(self) -> None:
        self.values: dict[bytes, bytes] = {}
        self.queue: dict[bytes, float] = {}
        self.sent: list[bytes] = []
        self.drop_at: int | None = None
        self.done = False
        self.port = 0
        self._versions: dict[bytes, int] = {}
        self._server: asyncio.Server | None = None
        self._open: set[asyncio.StreamWriter] = set()

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        self._server.close()
        for writer in list(self._open):
            writer.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._open.add(writer)
        watched: dict[bytes, int] = {}
        waiting: list[list[bytes]] | None = None  # the commands since MULTI
        try:
            while line := await reader.readline():
                args = []
                for _ in range(int(line[1:])):
                    size = int((await reader.readline())[1:])
                    args.append((await reader.readexactly(size + 2))[:-2])
                name = args[0].upper()
                self.sent.append(name)
                is_dropped = len(self.sent) == self.drop_at
                if is_dropped and not self.done:
                    return
                if name == b"WATCH":
                    watched, answer = {key: self._versions.get(key, 0) for key in args[1:]}, "OK"
                elif name == b"UNWATCH":
                    watched, answer = {}, "OK"
                elif name == b"MULTI":
                    waiting, answer = [], "OK"
                elif name == b"EXEC":
                    is_same = all(self._versions.get(key, 0) == seen for key, seen in watched.items())
                    answer = [self._do(*one) for one in waiting] if is_same else None
                    watched, waiting = {}, None
                elif waiting is not None:
                    waiting.append(args)
                    answer = "QUEUED"
                else:
                    answer = self._do(*args)
                if is_dropped:
                    return
                writer.write(_encoded(answer))
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self._open.discard(writer)
            writer.close()

    def _set(self, key: bytes, value: bytes) -> str:
        self.values[key] = value
        self._versions[key] = self._versions.get(key, 0) + 1
        return "OK"

    def _do(self, name: bytes, *args: bytes) -> Any:
        match name.upper().decode():
            case "PING":
                return "PONG"
            case "CLIENT":
                return "OK"
            case "INFO":
                return b"redis_version:7"
            case "DBSIZE":
                return len(self.values)
            case "ZADD":
                self.queue[args[2]] = float(args[1])
                return 1
            case "ZRANGEBYSCORE":
                return [job for job, score in self.queue.items() if score <= time.time() * 1000]
            case "ZSCORE":
                return str(self.queue[args[1]]).encode() if args[1] in self.queue else None
            case "ZCARD":
                return len(self.queue)
            case "ZREM":
                return int(args[0] == b"arq:queue" and self.queue.pop(args[1], None) is not None)
            case "GET":
                return self.values.get(args[0])
            case "SET":
                return self._set(args[0], args[1])
            case "PSETEX":
                return self._set(args[0], args[2])
            case "INCR" | "INCRBY":
                self._set(args[0], str(int(self.values.get(args[0], 0)) + 1).encode())
                return int(self.values[args[0]])
            case "EXPIRE":
                return 1
            case "EXISTS":
                return sum(key in self.values for key in args)
            case "SCAN":
                return [b"0", [key for key in self.values if key.startswith(args[2].rstrip(b"*"))]]
            case "DEL":
                return sum(self.values.pop(key, None) is not None for key in args)
        raise AssertionError(f"SmallRedis does not know {name!r}")


def _encoded(answer: Any) -> bytes:
    if answer is None:
        return b"$-1\r\n"
    if isinstance(answer, str):
        return f"+{answer}\r\n".encode()
    if isinstance(answer, int):
        return f":{answer}\r\n".encode()
    if isinstance(answer, bytes):
        return b"$%d\r\n%s\r\n" % (len(answer), answer)
    return b"*%d\r\n" % len(answer) + b"".join(map(_encoded, answer))
