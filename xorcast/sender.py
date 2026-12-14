"""仅依据本轮所有成员的反馈安排下一批原块。"""

import select
import socket
import time
from contextlib import ExitStack

from . import tiles
from .network import MEMBERS, publisher
from .protocol import ALL, Channel, encode, plan, remaining, validate_report


def responses(channels, kind, deadline, rnd=None):
    """先处理已有数据的成员，避免某一端沉默时漏记其他端的反馈。"""
    pending = {link.sock: link for link in channels.values()}
    while pending:
        readable = [sock for sock, link in pending.items() if b"\n" in link.buffer]
        if not readable:
            readable, _, _ = select.select(list(pending), [], [], remaining(deadline))
        if not readable:
            raise TimeoutError("等待成员超时")
        for sock in readable:
            link = pending.pop(sock)
            yield link.member, link.receive(deadline, (kind,), rnd)


def prepare(stack, listener, log, channels, net, timing, digest, listening):
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(net.control)
    listener.listen(len(MEMBERS))
    log("listening", port=net.tcp_port)
    listening.set()
    deadline = time.monotonic() + timing.prepare
    ready = set()
    try:
        while len(channels) < len(MEMBERS):
            listener.settimeout(remaining(deadline))
            sock, _ = listener.accept()
            link = Channel(stack.enter_context(sock), log)
            member = link.receive(deadline, ("JOIN",)).get("member")
            if member not in MEMBERS or member in channels:
                raise ValueError(f"成员 ID 未登记或重复 {member}")
            link.member = member
            channels[member] = link
        listener.close()
        for link in channels.values():
            link.send(
                "META",
                group=net.group,
                port=net.port,
                side=tiles.SIDE,
                tile=tiles.TILE,
                count=tiles.COUNT,
                digest=digest,
                condition=log.folder.name,
            )
        for role, _ in responses(channels, "READY", deadline):
            ready.add(role)
    except TimeoutError as exc:
        raise TimeoutError(
            f"准备超时，未就绪成员 {','.join(sorted(set(MEMBERS) - ready))}"
        ) from exc
    log("ready", interface=net.interface, group=net.group, port=net.port, digest=digest)


def transfer(log, net, timing, udp, channels, blocks, digest, reports):
    batch = [(i, list(MEMBERS)) for i in range(tiles.COUNT)]
    seq = 0
    start = time.monotonic()
    deadline = start + timing.total
    for rnd in range(timing.max_rounds + 1):
        first = seq
        for index, beneficiaries in batch:
            if seq:
                time.sleep(min(max(0, deadline - time.monotonic()), timing.interval))
            if time.monotonic() >= deadline:
                raise TimeoutError("超过传输总时限")
            data = encode(log.session, rnd, seq, index, blocks[index])
            sent = udp.sendto(data, net.destination)
            log(
                "sent",
                round=rnd,
                seq=seq,
                block=index,
                size=sent,
                targets=beneficiaries,
            )
            seq += 1
        cutoff = min(deadline, time.monotonic() + timing.feedback)
        for link in channels.values():
            link.send(
                "ROUND_END", round=rnd, first=first, last=seq - 1, count=seq - first
            )
        waiting = set(channels)
        try:
            for role, msg in responses(channels, "REPORT", cutoff, rnd):
                try:
                    reports[role] = validate_report(msg, reports[role], digest)
                except ValueError as exc:
                    raise ValueError(f"{role} {exc}") from exc
                waiting.remove(role)
        except TimeoutError as exc:
            if cutoff == deadline:
                raise TimeoutError("超过传输总时限") from exc
            raise TimeoutError(f"{','.join(sorted(waiting))} 反馈超时") from exc
        received = time.monotonic()
        if received > deadline:
            raise TimeoutError("超过传输总时限")
        if not any(reports.values()):
            log("complete", round=rnd, elapsed_ms=round((received - start) * 1000, 3))
            return
        if rnd == timing.max_rounds:
            raise TimeoutError("达到补发轮次上限")
        batch = plan(reports, timing.batch)
        log(
            "plan",
            round=rnd + 1,
            blocks=[i for i, _ in batch],
            duration_ns=round((time.monotonic() - received) * 1e9),
        )


def send(log, net, timing, path, listening):
    image = tiles.source(path)
    image.save(log.folder / "S.png")
    digest = tiles.digest(image)
    channels = {}
    reports = {role: ALL for role in MEMBERS}
    with ExitStack() as stack:
        udp = stack.enter_context(publisher(net))
        listener = stack.enter_context(
            socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        )
        reason = ""
        try:
            prepare(stack, listener, log, channels, net, timing, digest, listening)
            transfer(
                log, net, timing, udp, channels, tiles.split(image), digest, reports
            )
        except (OSError, ValueError) as error:
            reason = str(error)
        pending = [r for r in MEMBERS if reports[r]]
        for role, link in channels.items():
            try:
                link.send(
                    "FINISH",
                    ok=not reason,
                    reason=reason,
                    pending=pending,
                    round=link.last_round,
                )
            except OSError:
                reason = reason or f"{role} 完成通知失败"
        log("finish", ok=not reason, reason=reason, pending=pending)
