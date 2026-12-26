#!/usr/bin/env python3
"""Transparent UDP DNS forwarding relay with optional per-client domain overrides.

All other LAN clients receive unmodified responses from upstream DNS servers.
Queries and responses are logged as compact JSONL to --log-file.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import signal
import socket
import socketserver
import struct
import sys
import threading
from pathlib import Path

QTYPE_NAMES = {
    1: "A",
    2: "NS",
    5: "CNAME",
    12: "PTR",
    15: "MX",
    16: "TXT",
    28: "AAAA",
    33: "SRV",
    65: "HTTPS",
}


def parse_dns_name(buf: bytes, offset: int) -> tuple[str, int]:
    labels: list[str] = []
    jumped = False
    orig_offset = offset
    seen: set[int] = set()
    while offset < len(buf) and offset not in seen:
        seen.add(offset)
        length = buf[offset]
        if length == 0:
            offset += 1
            break
        if (length & 0xC0) == 0xC0:
            if offset + 1 >= len(buf):
                break
            ptr = ((length & 0x3F) << 8) | buf[offset + 1]
            if not jumped:
                orig_offset = offset + 2
                jumped = True
            offset = ptr
            continue
        offset += 1
        labels.append(buf[offset : offset + length].decode("ascii", errors="replace"))
        offset += length
    return ".".join(labels), (orig_offset if jumped else offset)


def parse_question(pkt: bytes) -> tuple[str, int, int] | None:
    if len(pkt) < 12:
        return None
    _tid, _flags, qdcount, _anc, _nsc, _arc = struct.unpack("!HHHHHH", pkt[:12])
    if qdcount < 1:
        return None
    qname, end_off = parse_dns_name(pkt, 12)
    if end_off + 4 > len(pkt):
        return None
    qtype, _qclass = struct.unpack("!HH", pkt[end_off : end_off + 4])
    return qname.lower().rstrip("."), qtype, end_off + 4


def parse_answer_ips(resp: bytes) -> list[str]:
    ips: list[str] = []
    if len(resp) < 12:
        return ips
    _tid, _flags, qdcount, ancount, _nsc, _arc = struct.unpack("!HHHHHH", resp[:12])
    off = 12
    for _ in range(qdcount):
        if off >= len(resp):
            return ips
        _qname, off = parse_dns_name(resp, off)
        off += 4
    for _ in range(ancount):
        if off >= len(resp):
            break
        _aname, off = parse_dns_name(resp, off)
        if off + 10 > len(resp):
            break
        atype, _aclass, _ttl, rdlen = struct.unpack("!HHIH", resp[off : off + 10])
        off += 10
        rdata = resp[off : off + rdlen]
        off += rdlen
        if atype == 1 and rdlen == 4:
            ips.append(socket.inet_ntop(socket.AF_INET, rdata))
        elif atype == 28 and rdlen == 16:
            ips.append(socket.inet_ntop(socket.AF_INET6, rdata))
    return ips


def build_override_response(req: bytes, qend: int, qtype: int, ipv4: str, ttl: int = 30) -> bytes:
    tid = req[:2]
    question = req[12:qend]
    if qtype == 1:  # A record
        flags = struct.pack("!H", 0x8180)  # QR=1, RD=1, RA=1, NOERROR
        counts = struct.pack("!HHHH", 1, 1, 0, 0)
        answer = (
            b"\xc0\x0c"  # pointer to qname at offset 12
            + struct.pack("!HHIH", 1, 1, ttl, 4)
            + socket.inet_pton(socket.AF_INET, ipv4)
        )
        return tid + flags + counts + question + answer
    # NODATA for AAAA/HTTPS/etc. on overridden host so IPv4 is selected immediately.
    flags = struct.pack("!H", 0x8180)
    counts = struct.pack("!HHHH", 1, 0, 0, 0)
    return tid + flags + counts + question


def forward_query(data: bytes, upstreams: list[tuple[str, int]], timeout: float = 2.0) -> bytes | None:
    for host, port in upstreams:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            try:
                sock.sendto(data, (host, port))
                resp, _ = sock.recvfrom(4096)
                return resp
            except OSError:
                continue
    return None


class RelayState:
    def __init__(
        self,
        upstreams: list[tuple[str, int]],
        target_ips: set[str],
        overrides: dict[str, str],
        log_path: Path,
        ttl: int,
    ) -> None:
        self.upstreams = upstreams
        self.target_ips = target_ips
        self.overrides = overrides
        self.log_path = log_path
        self.ttl = ttl
        self._lock = threading.Lock()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, record: dict) -> None:
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with self._lock:
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(line)


class DNSRelayHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        data, sock = self.request
        client_ip = self.client_address[0]
        state: RelayState = self.server.relay_state  # type: ignore[attr-defined]
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")

        parsed = parse_question(data)
        if parsed is None:
            resp = forward_query(data, state.upstreams)
            if resp:
                sock.sendto(resp, self.client_address)
            return

        qname, qtype, qend = parsed
        qtype_str = QTYPE_NAMES.get(qtype, str(qtype))

        should_override = (
            qname in state.overrides
            and (not state.target_ips or client_ip in state.target_ips)
        )
        if should_override:
            target_v4 = state.overrides[qname]
            resp = build_override_response(data, qend, qtype, target_v4, ttl=state.ttl)
            sock.sendto(resp, self.client_address)
            state.log({
                "ts": now,
                "client": client_ip,
                "qname": qname,
                "qtype": qtype_str,
                "action": "override",
                "answers": [target_v4] if qtype == 1 else [],
            })
            return

        resp = forward_query(data, state.upstreams)
        if resp:
            sock.sendto(resp, self.client_address)
            state.log({
                "ts": now,
                "client": client_ip,
                "qname": qname,
                "qtype": qtype_str,
                "action": "forward",
                "answers": parse_answer_ips(resp),
            })
        else:
            state.log({
                "ts": now,
                "client": client_ip,
                "qname": qname,
                "qtype": qtype_str,
                "action": "upstream_timeout",
                "answers": [],
            })


class ThreadingUDPServerReuse(socketserver.ThreadingUDPServer):
    allow_reuse_address = True
    daemon_threads = True


def parse_upstream(raw: str) -> tuple[str, int]:
    if ":" in raw:
        host, port_s = raw.rsplit(":", 1)
        return host, int(port_s)
    return raw, 53


def parse_override(raw: str) -> tuple[str, str]:
    if "=" not in raw:
        raise argparse.ArgumentTypeError(f"Expected domain=ipv4, got: {raw}")
    domain, ip = raw.split("=", 1)
    socket.inet_pton(socket.AF_INET, ip)
    return domain.lower().rstrip("."), ip


def main() -> None:
    parser = argparse.ArgumentParser(description="Transparent UDP DNS relay with selective overrides")
    parser.add_argument("--bind", default="0.0.0.0", help="Bind IP (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=53, help="Bind UDP port (default: 53)")
    parser.add_argument(
        "--upstream",
        action="append",
        dest="upstreams",
        help="Upstream DNS ip[:port] (repeatable; default: 192.168.0.1:53 and 1.1.1.1:53)",
    )
    parser.add_argument(
        "--target-ip",
        action="append",
        default=[],
        help="Apply --override only to this client IP (repeatable). Empty = all clients.",
    )
    parser.add_argument(
        "--override",
        action="append",
        type=parse_override,
        default=[],
        help="Selective override domain=ipv4 (repeatable)",
    )
    parser.add_argument("--ttl", type=int, default=30, help="Override TTL in seconds (default: 30)")
    parser.add_argument("--log-file", default="/tmp/dns_relay.jsonl", help="JSONL log file path")
    args = parser.parse_args()

    upstreams = [parse_upstream(u) for u in args.upstreams] if args.upstreams else [
        ("192.168.0.1", 53),
        ("1.1.1.1", 53),
    ]
    overrides = dict(args.override)
    state = RelayState(
        upstreams=upstreams,
        target_ips=set(args.target_ip),
        overrides=overrides,
        log_path=Path(args.log_file),
        ttl=args.ttl,
    )

    server = ThreadingUDPServerReuse((args.bind, args.port), DNSRelayHandler)
    server.relay_state = state  # type: ignore[attr-defined]

    def _stop(_sig, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    print(
        f"DNS_RELAY READY bind={args.bind}:{args.port} upstreams={upstreams} "
        f"targets={sorted(state.target_ips)} overrides={overrides} log={state.log_path}",
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
        print("DNS_RELAY STOPPED", flush=True)


if __name__ == "__main__":
    main()
