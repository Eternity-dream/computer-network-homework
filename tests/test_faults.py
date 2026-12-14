"""用真实套接字控制对端的消息顺序，覆盖时序与错误分支。"""

import socket
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from xorcast import tiles
from xorcast.network import publisher
from xorcast.protocol import Channel, Timing, bitmap, encode
from xorcast.receiver import Loss, receive
from xorcast.records import Log, events, new_run
from xorcast.sender import send


def test_t03_t06_t07_invalid_late_duplicate(net, tmp_path):
    folder = new_run(tmp_path, {})
    image = tiles.source(tiles.PRESETS["spectrum"])
    blocks = tiles.split(image)
    expected = tiles.digest(image)
    timing = Timing(grace=0.1, total=2)
    with (
        Log(folder, "S") as sender,
        Log(folder, "A") as receiver,
        socket.create_server(net.control) as listener,
        publisher(net) as udp,
        ThreadPoolExecutor(max_workers=1) as executor,
    ):
        sid = sender.session
        future = executor.submit(receive, receiver, net, timing, Loss())
        listener.settimeout(3)
        with listener.accept()[0] as conn:
            control = Channel(conn, sender, "A")
            deadline = time.monotonic() + 3
            control.receive(deadline, ("JOIN",))
            control.send(
                "META",
                group=net.group,
                port=net.port,
                side=128,
                tile=16,
                count=64,
                digest=expected,
            )
            control.receive(deadline, ("READY",))

            def transmit(data):
                udp.sendto(data, net.destination)

            packets = [encode(sid, 0, i, i, p) for i, p in enumerate(blocks)]
            for i, p in enumerate(packets):
                if i not in (0, 1, 2, 9):
                    transmit(p)
            transmit(packets[3])
            transmit(packets[0][:-1])
            transmit(packets[0][:-1] + bytes([packets[0][-1] ^ 1]))
            transmit(packets[2][:18] + b"\x00\x40" + packets[2][20:])
            transmit(encode(f"{int(sid, 16) ^ 1:016x}", 0, 9, 9, blocks[9]))
            control.send("ROUND_END", round=0, first=0, last=63, count=64)
            time.sleep(0.02)
            transmit(packets[1])
            report = control.receive(deadline, ("REPORT",), 0)
            assert report["known"] == 61 and report["bitmap"] == "0502000000000000"
            transmit(packets[0])
            for seq, i in enumerate([0, 2, 9], 64):
                transmit(encode(sid, 1, seq, i, blocks[i]))
            control.send("ROUND_END", round=1, first=64, last=66, count=3)
            report = control.receive(deadline, ("REPORT",), 1)
            assert report["digest"] == expected
            control.send("FINISH", ok=True, round=1, reason="", pending=[])
            future.result(3)
    rows = events(folder, "A")
    assert [e["reason"] for e in rows if e["event"] == "invalid"] == [
        "length",
        "crc",
        "block",
        "session",
        "late",
    ]
    assert [e["block"] for e in rows if e["event"] == "duplicate"] == [3]
    assert len([e for e in rows if e["event"] == "restore"]) == 64


@pytest.mark.parametrize(
    ("fault", "reason"),
    [("ready", "准备超时"), ("silent", "反馈超时"), ("pixel", "SHA-256")],
)
def test_t08_t09_bad_feedback(net, tmp_path, fault, reason):
    folder = new_run(tmp_path, {})
    timing = Timing(prepare=0.5, feedback=0.25)
    listening = Event()
    image = tiles.source(tiles.PRESETS["alpine"])
    digest = tiles.digest(image)
    image.putpixel((0, 0), (0, 0, 0))
    with (
        Log(folder, "S") as log,
        Log(folder, "A") as a,
        Log(folder, "B") as b,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        future = pool.submit(send, log, net, timing, tiles.PRESETS["alpine"], listening)
        assert listening.wait(2)
        with (
            socket.create_connection(net.control) as ca,
            socket.create_connection(net.control) as cb,
        ):
            first, second = Channel(ca, a, "A"), Channel(cb, b, "B")
            first.send("JOIN")
            second.send("JOIN")
            deadline = time.monotonic() + 3
            for link in (first, second):
                link.receive(deadline, ("META",))
                if link == second or fault != "ready":
                    link.send("READY")
            if fault != "ready":
                first.receive(deadline, ("ROUND_END",))
                second.receive(deadline, ("ROUND_END",))
            if fault == "silent":
                second.send(
                    "REPORT",
                    round=0,
                    bitmap=bitmap([]),
                    known=64,
                    check="ok",
                    digest=digest,
                )
            if fault == "pixel":
                first.send(
                    "REPORT",
                    round=0,
                    bitmap=bitmap([]),
                    known=64,
                    check="failed",
                    digest=tiles.digest(image),
                )
            finish = first.receive(deadline, ("FINISH",))
            assert not finish["ok"] and reason in finish["reason"]
            assert "A" in finish["pending"]
            if fault == "silent":
                assert finish["pending"] == ["A"]
            if fault == "ready":
                assert "B" not in finish["reason"]
            future.result(3)
    assert not any(e["event"] == "complete" for e in events(folder, "S"))
