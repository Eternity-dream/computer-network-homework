"""原块与双块异或共用的数据报、反馈及控制消息。"""

import json
import socket
import struct
import time
import zlib
from dataclasses import dataclass
from itertools import combinations

from .network import DATAGRAM_SIZE
from .tiles import COUNT, SIZE

HEADER = struct.Struct("!2sBBQHIHHH")
CHECKSUM = struct.Struct("!I")
VERSION = 1
UNUSED = 65535
ALL = frozenset(range(COUNT))
LINE_LIMIT = 4096
STRATEGIES = ("baseline", "idnc")
type Block = int | tuple[int, int]


@dataclass(frozen=True)
class Timing:
    interval: float = 0.002
    grace: float = 0.030
    prepare: float = 10
    feedback: float = 2
    total: float = 30
    max_rounds: int = 20
    batch: int = 16


def xor_blocks(left: bytes, right: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(left, right, strict=True))


def encode(session: str, rnd: int, seq: int, index: Block, payload: bytes) -> bytes:
    if isinstance(index, tuple):
        index, other = index
        if rnd == 0 or other not in ALL or index >= other:
            raise ValueError("异或块号或轮次无效")
        kind = 3
    else:
        other = UNUSED
        kind = 1 if rnd == 0 else 2
    if len(payload) != SIZE or index not in ALL:
        raise ValueError("图块无效")
    head = HEADER.pack(
        b"XC",
        VERSION,
        kind,
        int(session, 16),
        rnd,
        seq,
        index,
        other,
        SIZE,
    )
    return head + CHECKSUM.pack(zlib.crc32(head + payload)) + payload


def decode(packet: bytes, session: str, current: int):
    if len(packet) != DATAGRAM_SIZE:
        raise ValueError("length")
    magic, version, kind, sid, rnd, seq, index, other, size = HEADER.unpack_from(packet)
    if (
        magic != b"XC"
        or version != VERSION
        or kind not in ((1,) if rnd == 0 else (2, 3))
    ):
        raise ValueError("type")
    if sid != int(session, 16):
        raise ValueError("session")
    if size != SIZE:
        raise ValueError("length")
    if (
        index not in ALL
        or (kind == 3 and not index < other < COUNT)
        or (kind != 3 and other != UNUSED)
    ):
        raise ValueError("block")
    payload = packet[-SIZE:]
    if CHECKSUM.unpack_from(packet, HEADER.size)[0] != zlib.crc32(
        packet[: HEADER.size] + payload
    ):
        raise ValueError("crc")
    if rnd != current:
        raise ValueError("late" if rnd < current else "future")
    return seq, (index, other) if kind == 3 else index, payload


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


def plan(
    reports: dict[str, set[int]], limit: int, strategy="baseline"
) -> list[tuple[Block, list[str]]]:
    """只读本轮快照。两块的缺失成员集合不相交时，全员都能立即解码。"""
    if strategy not in STRATEGIES:
        raise ValueError("未知重传策略")
    needed = {
        i: {role for role, missing in reports.items() if i in missing}
        for i in set().union(*reports.values())
    }
    candidates = [((i,), roles) for i, roles in needed.items()]
    if strategy == "idnc":
        for a, b in combinations(sorted(needed), 2):
            if needed[a].isdisjoint(needed[b]):
                candidates.append(((a, b), needed[a] | needed[b]))
    candidates.sort(key=lambda x: (-len(x[1]), len(x[0]), x[0]))
    used = set()
    batch = []
    for indices, roles in candidates:
        if len(batch) >= limit:
            break
        if used.isdisjoint(indices):
            used.update(indices)
            batch.append((indices[0] if len(indices) == 1 else indices, sorted(roles)))
    return batch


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
