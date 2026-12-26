#!/usr/bin/env python3
"""Transparent asyncio TCP capturing proxy with optional Host/SNI-based upstream routing.

Supports HTTP, WebSocket, raw TCP, and TLS passthrough.
Saves raw client->server and server->client streams per connection and writes concise
JSONL summaries (including HTTP preview or TLS SNI) to --log-file.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import signal
import struct
from pathlib import Path


def parse_tls_sni(data: bytes) -> str | None:
    if len(data) < 43 or data[0] != 0x16 or data[5] != 0x01:
        return None
    try:
        off = 5 + 4 + 2 + 32
        off += 1 + data[off]
        cs_len = struct.unpack("!H", data[off : off + 2])[0]
        off += 2 + cs_len
        off += 1 + data[off]
        ext_len = struct.unpack("!H", data[off : off + 2])[0]
        off += 2
        end = min(len(data), off + ext_len)
        while off + 4 <= end:
            etype, elen = struct.unpack("!HH", data[off : off + 4])
            off += 4
            if etype == 0 and elen >= 5:
                sni_len = struct.unpack("!H", data[off + 3 : off + 5])[0]
                return data[off + 5 : off + 5 + sni_len].decode("ascii", errors="replace").lower()
            off += elen
    except Exception:
        return None
    return None


def parse_http_host(data: bytes) -> str | None:
    head = data[:2048].decode("latin-1", errors="ignore")
    for line in head.split("\r\n"):
        if line.lower().startswith("host:"):
            val = line.split(":", 1)[1].strip().lower()
            return val.split(":", 1)[0]
    return None


def make_preview(data: bytes, limit: int = 1536) -> str:
    if not data:
        return ""
    return data[:limit].decode("utf-8", errors="replace")


def detect_proto(c2s: bytes) -> str:
    if not c2s:
        return "empty"
    if c2s[0] == 0x16 and len(c2s) > 5 and c2s[5] == 0x01:
        return "tls"
    if any(c2s.startswith(m) for m in (b"GET ", b"POST ", b"PUT ", b"HEAD ", b"DELETE ", b"PATCH ", b"OPTIONS ")):
        if b"upgrade: websocket" in c2s.lower():
            return "websocket"
        return "http"
    return "tcp"


class CaptureProxy:
    def __init__(
        self,
        listen_port: int,
        default_upstream: tuple[str, int],
        routes: dict[str, tuple[str, int]],
        log_file: Path,
        capture_dir: Path,
        max_save_bytes: int = 5 * 1024 * 1024,
    ) -> None:
        self.listen_port = listen_port
        self.default_upstream = default_upstream
        self.routes = routes
        self.log_file = log_file
        self.capture_dir = capture_dir
        self.max_save_bytes = max_save_bytes
        self._conn_id = 0
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        self.capture_dir.mkdir(parents=True, exist_ok=True)

    def _select_upstream(self, first_chunk: bytes) -> tuple[str, int, str | None, str | None]:
        proto = detect_proto(first_chunk)
        host_hint: str | None = None
        sni: str | None = None
        if proto in ("http", "websocket"):
            host_hint = parse_http_host(first_chunk)
        elif proto == "tls":
            sni = parse_tls_sni(first_chunk)
            host_hint = sni
        if host_hint and host_hint in self.routes:
            uh, up = self.routes[host_hint]
            return uh, up, host_hint, sni
        return self.default_upstream[0], self.default_upstream[1], host_hint, sni

    async def handle_client(
        self,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        self._conn_id += 1
        cid = self._conn_id
        peer = client_writer.get_extra_info("peername")
        client_ip = peer[0] if peer else "unknown"
        client_port = peer[1] if peer and len(peer) > 1 else 0
        ts = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")

        c2s_path = self.capture_dir / f"p{self.listen_port}_conn_{cid:04d}_c2s.bin"
        s2c_path = self.capture_dir / f"p{self.listen_port}_conn_{cid:04d}_s2c.bin"

        try:
            first_chunk = await asyncio.wait_for(client_reader.read(65536), timeout=5.0)
        except asyncio.TimeoutError:
            first_chunk = b""

        up_host, up_port, host_hint, sni = self._select_upstream(first_chunk)
        proto = detect_proto(first_chunk)
        c2s_head = bytearray(first_chunk[:4096])
        s2c_head = bytearray()
        c2s_bytes = len(first_chunk)
        s2c_bytes = 0
        error: str | None = None

        if not first_chunk:
            client_writer.close()
            try:
                await client_writer.wait_closed()
            except Exception:
                pass
            self._append_log({
                "ts": ts,
                "port": self.listen_port,
                "conn_id": cid,
                "client": f"{client_ip}:{client_port}",
                "proto": "empty",
                "c2s_bytes": 0,
                "s2c_bytes": 0,
            })
            return

        try:
            up_reader, up_writer = await asyncio.wait_for(
                asyncio.open_connection(up_host, up_port),
                timeout=8.0,
            )
        except Exception as exc:
            error = f"upstream_connect_error:{type(exc).__name__}:{exc}"
            c2s_path.write_bytes(first_chunk)
            client_writer.close()
            try:
                await client_writer.wait_closed()
            except Exception:
                pass
            self._append_log({
                "ts": ts,
                "port": self.listen_port,
                "conn_id": cid,
                "client": f"{client_ip}:{client_port}",
                "host": host_hint,
                "upstream": f"{up_host}:{up_port}",
                "proto": proto,
                "c2s_bytes": c2s_bytes,
                "c2s_preview": make_preview(bytes(c2s_head)),
                "error": error,
            })
            return

        with c2s_path.open("wb") as f:
            f.write(first_chunk[: self.max_save_bytes])
        up_writer.write(first_chunk)
        await up_writer.drain()

        async def pipe(
            reader: asyncio.StreamReader,
            writer: asyncio.StreamWriter,
            out_path: Path,
            head_buf: bytearray,
            is_c2s: bool,
            initial_saved: int,
        ) -> None:
            nonlocal c2s_bytes, s2c_bytes
            saved = initial_saved
            mode = "ab" if initial_saved > 0 else "wb"
            with out_path.open(mode) as f:
                try:
                    while True:
                        chunk = await reader.read(65536)
                        if not chunk:
                            break
                        if is_c2s:
                            c2s_bytes += len(chunk)
                        else:
                            s2c_bytes += len(chunk)
                        if len(head_buf) < 4096:
                            head_buf.extend(chunk[: 4096 - len(head_buf)])
                        if saved < self.max_save_bytes:
                            to_write = chunk[: self.max_save_bytes - saved]
                            f.write(to_write)
                            saved += len(to_write)
                        writer.write(chunk)
                        await writer.drain()
                except Exception:
                    pass
                finally:
                    try:
                        if writer.can_write_eof():
                            writer.write_eof()
                    except Exception:
                        pass

        try:
            await asyncio.gather(
                pipe(client_reader, up_writer, c2s_path, c2s_head, True, min(len(first_chunk), self.max_save_bytes)),
                pipe(up_reader, client_writer, s2c_path, s2c_head, False, 0),
            )
        finally:
            for w in (client_writer, up_writer):
                w.close()
                try:
                    await w.wait_closed()
                except Exception:
                    pass

        c2s_b = bytes(c2s_head)
        s2c_b = bytes(s2c_head)
        self._append_log({
            "ts": ts,
            "port": self.listen_port,
            "conn_id": cid,
            "client": f"{client_ip}:{client_port}",
            "host": host_hint,
            "upstream": f"{up_host}:{up_port}",
            "proto": proto,
            "c2s_bytes": c2s_bytes,
            "s2c_bytes": s2c_bytes,
            "sni": sni,
            "c2s_preview": make_preview(c2s_b) if proto in ("http", "websocket") else "",
            "s2c_preview": make_preview(s2c_b) if proto in ("http", "websocket") else "",
            "c2s_file": str(c2s_path),
            "s2c_file": str(s2c_path),
            "error": error,
        })

    def _append_log(self, rec: dict) -> None:
        with self.log_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def parse_route(raw: str) -> tuple[str, tuple[str, int]]:
    if "=" not in raw:
        raise argparse.ArgumentTypeError(f"Expected host=ip:port, got: {raw}")
    host, target = raw.split("=", 1)
    ip, port_s = target.rsplit(":", 1)
    return host.lower().rstrip("."), (ip, int(port_s))


async def run_server(args: argparse.Namespace) -> None:
    routes = dict(args.route)
    proxy = CaptureProxy(
        listen_port=args.listen_port,
        default_upstream=(args.upstream_host, args.upstream_port),
        routes=routes,
        log_file=Path(args.log_file),
        capture_dir=Path(args.capture_dir),
    )
    server = await asyncio.start_server(proxy.handle_client, args.bind, args.listen_port, reuse_address=True)
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)

    print(
        f"PROXY_CAPTURE READY listen={args.bind}:{args.listen_port} "
        f"default={args.upstream_host}:{args.upstream_port} routes={routes} log={args.log_file}",
        flush=True,
    )
    await stop_event.wait()
    server.close()
    await server.wait_closed()
    print("PROXY_CAPTURE STOPPED", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Transparent TCP/HTTP/WS/TLS capturing proxy with Host/SNI routing")
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--listen-port", type=int, default=80)
    parser.add_argument("--upstream-host", default="47.83.165.42", help="Default real server IP")
    parser.add_argument("--upstream-port", type=int, default=80)
    parser.add_argument("--route", action="append", type=parse_route, default=[], help="Route host=ip:port")
    parser.add_argument("--log-file", default="/tmp/proxy_capture.jsonl")
    parser.add_argument("--capture-dir", default="/tmp/printer_captures")
    args = parser.parse_args()
    asyncio.run(run_server(args))


if __name__ == "__main__":
    main()
