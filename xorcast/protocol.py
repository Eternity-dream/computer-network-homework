"""首版数据报、反馈及控制消息。"""

import json
import socket
import struct
import time
import zlib
from dataclasses import dataclass

from .network import DATAGRAM_SIZE
from .tiles import COUNT, SIZE

HEADER = struct.Struct("!2sBBQHIHHH")
CHECKSUM = struct.Struct("!I")
VERSION = 1
UNUSED = 65535
ALL = frozenset(range(COUNT))
LINE_LIMIT = 4096


@dataclass(frozen=True)
class Timing:
    interval: float = 0.002
    grace: float = 0.030
    prepare: float = 10
    feedback: float = 2
    total: float = 30
    max_rounds: int = 20
    batch: int = 16


def encode(session: str, rnd: int, seq: int, index: int, payload: bytes) -> bytes:
    if len(payload) != SIZE or index not in ALL:
        raise ValueError("图块无效")
    head = HEADER.pack(
        b"XC",
        VERSION,
        1 if rnd == 0 else 2,
        int(session, 16),
        rnd,
        seq,
        index,
        UNUSED,
        SIZE,
    )
    return head + CHECKSUM.pack(zlib.crc32(head + payload)) + payload


def decode(packet: bytes, session: str, current: int):
    if len(packet) != DATAGRAM_SIZE:
        raise ValueError("length")
    magic, version, kind, sid, rnd, seq, index, other, size = HEADER.unpack_from(packet)
    if magic != b"XC" or version != VERSION or kind != (1 if rnd == 0 else 2):
        raise ValueError("type")
    if sid != int(session, 16):
        raise ValueError("session")
    if size != SIZE:
        raise ValueError("length")
    if index not in ALL or other != UNUSED:
        raise ValueError("block")
    payload = packet[-SIZE:]
    if CHECKSUM.unpack_from(packet, HEADER.size)[0] != zlib.crc32(
        packet[: HEADER.size] + payload
    ):
        raise ValueError("crc")
    if rnd != current:
        raise ValueError("late" if rnd < current else "future")
    return seq, index, payload


def bitmap(missing) -> str:
    return sum(1 << index for index in missing).to_bytes(COUNT // 8, "little").hex()


def validate_report(msg, previous, expected_digest):
    bits = msg.get("bitmap")
    if not isinstance(bits, str) or len(bits) != COUNT // 4:
        raise ValueError("缺块位图长度错误")
    mask = int.from_bytes(bytes.fromhex(bits), "little")
    missing = {idx for idx in ALL if mask & (1 << idx)}
    if (
        bitmap(missing) != bits.lower()
        or type(msg.get("known")) is not int
        or msg["known"] != COUNT - len(missing)
    ):
        raise ValueError("位图和已知块计数不一致")
    if not missing <= previous:
        raise ValueError("缺块集合增大")
    if missing:
        if msg.get("digest") is not None or msg.get("check") != "pending":
            raise ValueError("未收齐时摘要状态错误")
    elif msg.get("digest") != expected_digest or msg.get("check") != "ok":
        raise ValueError("整图 SHA-256 校验失败")
    return missing


def plan(reports: dict[str, set[int]], limit: int):
    """每批取缺块并集，先补需要人数多的块，同分按块号升序。"""
    needed = {
        i: [role for role, missing in reports.items() if i in missing]
        for i in set().union(*reports.values())
    }
    return sorted(needed.items(), key=lambda pair: (-len(pair[1]), pair[0]))[:limit]


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("等待超时")
    return seconds


class Channel:
    """每个连接维护独立缓冲区，按绝对截止时间接收完整 JSON 行。"""

    def __init__(self, sock: socket.socket, log, member=None):
        self.sock = sock
        self.log = log
        self.member = member
        self.buffer = bytearray()
        self.last_round = None

    def send(self, kind, **fields):
        msg = dict(
            type=kind,
            version=VERSION,
            session=None if kind == "JOIN" else self.log.session,
            member=self.member,
            **fields,
        )
        data = (
            json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n"
        ).encode()
        if len(data) > LINE_LIMIT:
            raise ValueError("控制消息过长")
        self.sock.settimeout(2)
        self.sock.sendall(data)
        if kind == "ROUND_END":
            self.last_round = fields["round"]
        self.log("control_out", size=len(data), message=msg)

    def receive(self, deadline, expected, rnd=None):
        while b"\n" not in self.buffer:
            if len(self.buffer) >= LINE_LIMIT:
                raise ValueError("控制消息过长")
            self.sock.settimeout(remaining(deadline))
            data = self.sock.recv(LINE_LIMIT - len(self.buffer))
            if not data:
                raise ConnectionError(f"{self.member or '未知成员'} 控制连接断开")
            self.buffer.extend(data)
        line, _, self.buffer = self.buffer.partition(b"\n")
        msg = json.loads(line.decode("utf-8"))
        if not isinstance(msg, dict) or msg.get("type") not in expected:
            raise ValueError("控制消息类型错误")
        sid = None if msg["type"] == "JOIN" else self.log.session
        if (
            msg.get("version") != VERSION
            or "session" not in msg
            or msg["session"] != sid
        ):
            raise ValueError("协议版本或会话错误")
        if self.member is not None and msg.get("member") != self.member:
            raise ValueError("成员 ID 错误")
        if rnd is not None and msg.get("round") != rnd:
            raise ValueError("反馈轮次错误")
        self.log("control_in", size=len(line) + 1, message=msg)
        return msg
