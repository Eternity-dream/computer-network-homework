"""T01 预检。进程间只同步入组与结束信号，序号只经 UDP 组播传输。"""

import multiprocessing as mp
import os
import time
from dataclasses import asdict
from pathlib import Path

from .network import DATAGRAM_SIZE, MEMBERS, Network, publisher, subscriber
from .records import Log, events, new_run, save

COUNT = 100


def _listen(folder, role, net, ready, done):
    with Log(folder, role) as log, subscriber(net) as udp:
        log(
            "ready", port=udp.getsockname()[1], interface=net.interface, group=net.group
        )
        ready.set()
        prefix = b"XP" + bytes.fromhex(log.session)
        udp.settimeout(0.05)
        deadline = time.monotonic() + 12
        closing = False
        while time.monotonic() < deadline:
            if done.is_set() and not closing:
                deadline = time.monotonic() + 0.1
                closing = True
            try:
                packet = udp.recv(DATAGRAM_SIZE + 1)
            except TimeoutError:
                continue
            if len(packet) == DATAGRAM_SIZE and packet.startswith(prefix):
                log("arrive", seq=packet[len(prefix)], size=len(packet))


def _counts(entries):
    received = [e["seq"] for e in entries if e["event"] == "arrive"]
    expected = set(range(COUNT))
    return {
        "unique": len(set(received)),
        "duplicates": len(received) - len(set(received)),
        "missing": sorted(expected.difference(received)),
        "unexpected": sorted(set(received) - expected),
    }


def probe(net: Network, root: Path):
    folder = new_run(
        root,
        {"test": "T01", "network": asdict(net), "count": COUNT, "size": DATAGRAM_SIZE},
    )
    ctx = mp.get_context("spawn")
    done = ctx.Event()
    ready = {r: ctx.Event() for r in MEMBERS}
    workers = {}
    failure = ""
    try:
        with Log(folder, "S") as log, publisher(net) as udp:
            for role in MEMBERS:
                worker = ctx.Process(
                    target=_listen, args=(folder, role, net, ready[role], done)
                )
                worker.start()
                workers[role] = worker
            deadline = time.monotonic() + 10
            for role, signal in ready.items():
                while not signal.wait(0.05):
                    if not workers[role].is_alive() or time.monotonic() > deadline:
                        raise RuntimeError(f"{role} 入组失败或超时")
            prefix = b"XP" + bytes.fromhex(log.session)
            for seq in range(COUNT):
                packet = (prefix + bytes([seq])).ljust(DATAGRAM_SIZE, b"\0")
                size = udp.sendto(packet, net.destination)
                log("sent", seq=seq, size=size)
                time.sleep(0.002)
    except (OSError, RuntimeError) as error:
        failure = str(error)
    finally:
        done.set()
        for worker in workers.values():
            worker.join(2)
            if worker.is_alive():
                worker.kill()
                worker.join()

    receivers = {}
    for role, worker in workers.items():
        rows = events(folder, role)
        info = _counts(rows)
        receivers[role] = dict(pid=worker.pid, exitcode=worker.exitcode, **info)
        if worker.exitcode or info["missing"] or info["unexpected"]:
            reason = next(
                (e["reason"] for e in rows if e["event"] == "error"), "序号不完整"
            )
            failure = failure or f"{role} {reason}"
    sent = [e["seq"] for e in events(folder, "S") if e["event"] == "sent"]
    ok = not failure and sent == list(range(COUNT)) and len(receivers) == len(MEMBERS)
    result = {
        "run": folder.name,
        "ok": ok,
        "reason": failure,
        "sender_pid": os.getpid(),
        "sent": len(sent),
        "receivers": receivers,
    }
    save(folder / "summary.json", result)
    return result
