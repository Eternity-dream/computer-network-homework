import json
import time
from threading import Thread

import pytest
from PIL import Image

from xorcast.network import MEMBERS
from xorcast.probe import probe
from xorcast.protocol import Timing, bitmap
from xorcast.records import events
from xorcast.session import Session, losses


def test_t01_multicast(net, tmp_path):
    result = probe(net, tmp_path)
    assert result["ok"] and result["sent"] == 100
    pids = {result["sender_pid"]}
    for role in MEMBERS:
        info = result["receivers"][role]
        pids.add(info["pid"])
        assert info["unique"] == 100 and not info["missing"]
        received = [
            e for e in events(tmp_path / result["run"], role) if e["event"] == "arrive"
        ]
        assert {e["seq"] for e in received} == set(range(100))
        assert {e["size"] for e in received} == {796}
    assert len(pids) == 3


def verified(session):
    result = session.run()
    assert result["ok"], result["reason"]
    assert (
        len({p["pid"] for p in result["processes"].values()})
        == len(session.members) + 1
    )
    assert all(
        p["exitcode"] == 0 and p["finished"] for p in result["processes"].values()
    )
    assert result["udp_bytes"] == 796 * result["sent"]
    assert result["control_bytes"] == sum(
        e["size"]
        for role in ("S", *session.members)
        for e in events(session.folder, role)
        if e["event"] == "control_in"
    )
    with Image.open(session.folder / "S.png") as image:
        pixels = image.tobytes()
    for member, stats in result["receivers"].items():
        assert stats["missing"] == []
        assert stats["reports"][-1]["digest"] == result["digest"]
        with Image.open(session.folder / f"{member}.png") as image:
            assert image.tobytes() == pixels
    return result


def test_t02_clean(net, tmp_path):
    result = verified(Session(tmp_path, net, scenario="clean"))
    assert result["sent"] == 64 and not result["repairs"]


@pytest.mark.parametrize("k", range(9))
def test_overlap(net, tmp_path, k):
    result = verified(Session(tmp_path, net, scenario="overlap", k=k))
    assert result["receivers"]["A"]["reports"][0]["bitmap"] == bitmap(range(8))
    assert result["receivers"]["B"]["reports"][0]["bitmap"] == bitmap(
        [*range(k), *range(8, 16 - k)]
    )
    assert result["sent"] == 80 - k
    assert [r["block"] for r in result["repairs"]] == list(range(16 - k))


def test_t04_retry(net, tmp_path):
    result = verified(Session(tmp_path, net, scenario="retry"))
    assert [r["block"] for r in result["repairs"]] == [0, 0]
    assert [r["known"] for r in result["receivers"]["A"]["reports"]] == [63, 63, 64]
    assert [r["known"] for r in result["receivers"]["B"]["reports"]] == [64] * 3


def test_t05_first_round_lost(net, tmp_path):
    result = verified(Session(tmp_path, net, scenario="blackout"))
    assert result["sent"] == 128 and result["rounds"] == 4
    assert [r["known"] for r in result["receivers"]["A"]["reports"]] == [
        0,
        16,
        32,
        48,
        64,
    ]


def test_random(net, tmp_path):
    timings = Timing()
    a = losses("random", timings, seed=12)
    assert a == losses("random", timings, seed=12)
    assert a["A"] != a["B"]
    result = verified(Session(tmp_path, net, scenario="random", seed=12))
    for member, stats in result["receivers"].items():
        assert stats["dropped"] == [
            *a[member].first,
            *(64 + i for i in a[member].repairs if 64 + i < result["sent"]),
        ]


def test_t08_permanent_loss(net, tmp_path):
    result = Session(
        tmp_path, net, Timing(max_rounds=2), scenario="random", rate=1
    ).run()
    assert result["status"] == "failed" and "轮次上限" in result["reason"]
    assert result["elapsed_ms"] is None and result["rounds"] == 2
    assert result["receivers"]["A"]["missing"] == list(range(64))


@pytest.mark.parametrize("action", ["stop", "disconnect"])
def test_s03_stop_exit_restart(net, tmp_path, action):
    session = Session(tmp_path, net, Timing(interval=0.015))
    thread = Thread(target=session.run)
    thread.start()
    deadline = time.monotonic() + 5
    while session.snapshot()["sent"] < 2:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    if action == "stop":
        session.cancelled.set()
    else:
        session.workers["A"].kill()
    thread.join(5)
    assert not thread.is_alive()
    assert all(not p.is_alive() for p in session.workers.values())
    result = json.loads((session.folder / "summary.json").read_text())
    assert result["status"] == ("cancelled" if action == "stop" else "failed")
    assert result["reason"]
    if action == "disconnect":
        assert "接收端甲" in result["reason"]
    again = verified(Session(tmp_path, net, scenario="clean"))
    assert again["run"] != result["run"] and again["sent"] == 64


@pytest.mark.parametrize("k", range(9))
def test_coded_overlap(net, tmp_path, k):
    session = Session(tmp_path, net, scenario="overlap", k=k, strategy="idnc")
    result = verified(session)
    assert result["sent"] == 72 and result["rounds"] == 1
    assert result["original_repairs"] == k and result["xor_repairs"] == 8 - k
    assert result["receivers"]["A"]["reports"][0]["bitmap"] == bitmap(range(8))
    assert result["receivers"]["B"]["reports"][0]["bitmap"] == bitmap(
        [*range(k), *range(8, 16 - k)]
    )
    for i, repair in enumerate(result["repairs"]):
        assert repair["block"] == i
        other = 8 + i - k if i >= k else None
        assert repair["other"] == other
        assert (
            repair["expected"]
            == repair["restored"]
            == {"A": i, "B": other if i >= k else i}
        )


@pytest.mark.parametrize(
    ("scenario", "strategy", "packets"),
    [
        ("conflict", "idnc", [(0, None), (1, None)]),
        ("compatible", "baseline", [(0, None), (1, None), (2, None)]),
        ("compatible", "idnc", [(0, 1), (2, None)]),
    ],
)
def test_t10_t11_third_receiver(net, tmp_path, scenario, strategy, packets):
    result = verified(Session(tmp_path, net, scenario=scenario, strategy=strategy))
    assert len(result["receivers"]) == 3
    assert [(r["block"], r["other"]) for r in result["repairs"]] == packets


def test_t12_lost_xor(net, tmp_path):
    result = verified(Session(tmp_path, net, scenario="xor_retry", strategy="idnc"))
    first, second = result["repairs"]
    assert first["expected"] == {"A": 0, "B": 1} and first["restored"] == {"B": 1}
    assert (second["round"], second["block"], second["other"]) == (2, 0, None)
    assert second["restored"] == {"A": 0}


def test_compare_cancel(net, tmp_path):
    from xorcast.comparison import Comparison

    pair = Comparison(tmp_path, net, Timing(interval=0.025), scenario="complement")
    thread = Thread(target=pair.run)
    thread.start()
    deadline = time.monotonic() + 5
    while not pair.current.snapshot()["sent"]:
        assert time.monotonic() < deadline
        time.sleep(0.03)
    pair.cancelled.set()
    thread.join(5)
    assert pair.result["status"] == "cancelled"
    assert len(pair.sessions) == 1


@pytest.mark.parametrize("scenario", ["random", "clean"])
def test_three_member_pair(scenario, net, tmp_path):
    from xorcast.comparison import Comparison

    pair = Comparison(
        tmp_path, net, Timing(), scenario=scenario, receivers=3, seed=50, reverse=True
    )
    result = pair.run()
    assert result["ok"]
    first, second = pair.sessions
    assert first.config["strategy"] == "idnc"
    assert first.config["losses"] == second.config["losses"]
    if scenario == "clean":
        assert result["repair_reduction"] is None
