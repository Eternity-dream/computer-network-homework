"""独立接收进程。只有当前进程持有自己的丢弃清单和图块缓存。"""

import select
import socket
import time
from dataclasses import dataclass

from . import tiles
from .network import DATAGRAM_SIZE, subscriber
from .protocol import ALL, Channel, bitmap, decode, xor_blocks
from .records import Log


@dataclass(frozen=True)
class Loss:
    first: tuple[int, ...] = ()
    repairs: tuple[int, ...] = ()
    permanent: tuple[int, ...] = ()

    def discards(self, rnd, seq, block):
        indices = block if isinstance(block, tuple) else (block,)
        if any(i in self.permanent for i in indices):
            return True
        return block in self.first if rnd == 0 else seq - tiles.COUNT in self.repairs


class Receiver:
    def __init__(self, log: Log, loss: Loss, previews=True):
        self.log = log
        self.loss = loss
        self.previews = previews
        self.blocks = {}
        self.last_preview = 0

    def preview(self, snapshot=None):
        image = tiles.assemble(self.blocks)
        path = self.log.folder / f"{self.log.role}.png"
        tmp = path.with_suffix(".tmp")
        image.save(tmp, format="PNG")
        tmp.replace(path)
        if snapshot is not None:
            image.save(self.log.folder / f"{self.log.role}-{snapshot}.png")
        self.last_preview = time.monotonic()
        return image

    def ingest(self, packet, rnd):
        try:
            seq, index, payload = decode(packet, self.log.session, rnd)
        except ValueError as error:
            self.log("invalid", round=rnd, size=len(packet), reason=str(error))
            return
        indices = index if isinstance(index, tuple) else (index,)
        info = {"round": rnd, "seq": seq, "block": indices[0]}
        if len(indices) == 2:
            info["other"] = indices[1]
        self.log("arrive", **info, size=len(packet))
        if self.loss.discards(rnd, seq, index):
            self.log("drop", **info)
            return
        missing = [i for i in indices if i not in self.blocks]
        if not missing:
            self.log("duplicate", **info)
            return
        if len(missing) == 2:
            self.log("undecodable", **info, reason="缺少两个参与块")
            return
        recovered = missing[0]
        known = None
        if len(indices) == 2:
            known = indices[1] if recovered == indices[0] else indices[0]
            payload = xor_blocks(payload, self.blocks[known])
        self.blocks[recovered] = payload
        self.log("restore", round=rnd, seq=seq, block=recovered, using=known)
        if self.previews and time.monotonic() - self.last_preview >= 0.08:
            self.preview()

    def report(self, rnd, expected):
        missing = ALL.difference(self.blocks)
        image = self.preview(rnd) if self.previews else None
        digest = None if missing else tiles.digest(image or tiles.assemble(self.blocks))
        check = "pending" if missing else ("ok" if digest == expected else "failed")
        return {
            "round": rnd,
            "bitmap": bitmap(missing),
            "known": len(self.blocks),
            "digest": digest,
            "check": check,
        }


def collect_round(receiver, udp, channel, rnd, timing):
    # TCP 与 UDP 没有跨连接到达顺序。轮次通知只启动收尾计时。
    deadline = time.monotonic() + timing.total + timing.feedback
    ending = False
    while True:
        if ending and time.monotonic() >= deadline:
            return None
        sockets = [udp] if ending else [udp, channel.sock]
        if not ending and b"\n" in channel.buffer:
            readable = [channel.sock]
        else:
            readable, _, _ = select.select(
                sockets, [], [], max(0, deadline - time.monotonic())
            )
        if not readable:
            if ending:
                return None
            raise TimeoutError("接收端等待轮次通知超时")
        if channel.sock in readable:
            msg = channel.receive(deadline, ("ROUND_END", "FINISH"))
            if msg["type"] == "FINISH":
                return msg
            if msg.get("round") != rnd:
                raise ValueError("轮次通知错误")
            ending = True
            deadline = time.monotonic() + timing.grace
        if udp in readable:
            receiver.ingest(udp.recv(DATAGRAM_SIZE + 1), rnd)


def receive(log, net, timing, loss, previews=True):
    with socket.create_connection(net.control, timeout=timing.prepare) as sock:
        control = Channel(sock, log, log.role)
        control.send("JOIN")
        meta = control.receive(time.monotonic() + timing.prepare, ("META", "FINISH"))
        if meta["type"] == "FINISH":
            log("finish", ok=False, reason=meta["reason"])
            return
        if (meta["group"], meta["port"], meta["side"], meta["tile"], meta["count"]) != (
            net.group,
            net.port,
            tiles.SIDE,
            tiles.TILE,
            tiles.COUNT,
        ):
            raise ValueError("不支持的会话参数")
        receiver = Receiver(log, loss, previews)
        with subscriber(net) as udp:
            log(
                "ready",
                interface=net.interface,
                group=net.group,
                port=udp.getsockname()[1],
            )
            control.send("READY")
            rnd = 0
            while True:
                finish = collect_round(receiver, udp, control, rnd, timing)
                if finish is not None:
                    if not previews:
                        receiver.preview()
                    log("finish", ok=finish["ok"], reason=finish["reason"])
                    return
                control.send("REPORT", **receiver.report(rnd, meta["digest"]))
                rnd += 1
