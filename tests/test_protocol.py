import random
import zlib

import pytest

from xorcast import tiles
from xorcast.protocol import ALL, bitmap, decode, encode, plan, validate_report

SID = "00000000000000aa"


@pytest.mark.parametrize("preset", tiles.PRESETS)
def test_shuffled_image(preset):
    image = tiles.source(tiles.PRESETS[preset])
    pieces = tiles.split(image)
    assert len(pieces) == 64 and all(len(p) == 768 for p in pieces)
    shuffled = list(enumerate(pieces))
    random.Random(1).shuffle(shuffled)
    blocks = dict(shuffled)
    assert tiles.assemble(blocks).tobytes() == image.tobytes()
    blocks.pop(19)
    incomplete = tiles.split(tiles.assemble(blocks))
    assert [i for i in ALL if incomplete[i] != pieces[i]] == [19]


def test_datagram():
    data = bytes(range(256)) * 3
    assert zlib.crc32(b"123456789") == 0xCBF43926
    packet = encode(SID, 0, 1, 2, data)
    assert len(packet) == 796
    assert decode(packet, SID, 0) == (1, 2, data)
    assert decode(encode(SID, 1, 64, 2, data), SID, 1) == (64, 2, data)


def test_report():
    assert bitmap({0, 2, 9}) == "0502000000000000"
    report = {"bitmap": bitmap({0, 2, 9}), "known": 61, "check": "pending"}
    assert validate_report(report, ALL, "abc") == {0, 2, 9}
    for invalid in [{"known": 62}, {"bitmap": "05"}, {"check": "ok"}]:
        with pytest.raises(ValueError):
            validate_report(report | invalid, ALL, "abc")
    with pytest.raises(ValueError, match="增大"):
        validate_report(report, {0, 2}, "abc")
    with pytest.raises(ValueError, match="SHA-256"):
        validate_report(
            {"bitmap": bitmap(set()), "known": 64, "digest": "other", "check": "ok"},
            ALL,
            "abc",
        )


def test_baseline():
    assert plan({"A": {0, 9, 2}, "B": {2, 9, 3}}, 3) == [
        (2, ["A", "B"]),
        (9, ["A", "B"]),
        (0, ["A"]),
    ]


def test_strict_selection():
    reports = {"A": {0}, "B": {1}, "C": {0, 1}}
    assert plan(reports, 16, "idnc") == [(0, ["A", "C"]), (1, ["B", "C"])]
    reports["C"] = {2}
    assert plan(reports, 16, "idnc") == [((0, 1), ["A", "B"]), (2, ["C"])]
    assert plan({"A": {0, 2}, "B": {1, 2}}, 1, "idnc") == [(2, ["A", "B"])]
    assert plan({"A": {0}, "B": {1}, "C": {2, 3}}, 16, "idnc") == [
        ((0, 1), ["A", "B"]),
        (2, ["C"]),
        (3, ["C"]),
    ]


def test_xor_packet_validation():
    payload = bytes(768)
    packet = encode(SID, 1, 64, (0, 63), payload)
    assert len(packet) == 796 and decode(packet, SID, 1) == (64, (0, 63), payload)
    for pair in [(1, 1), (1, 0), (63, 64)]:
        with pytest.raises(ValueError):
            encode(SID, 1, 64, pair, payload)
    with pytest.raises(ValueError):
        encode(SID, 0, 64, (0, 1), payload)
    for malformed, error in [
        (packet[:20] + b"\x00\x00" + packet[22:], "block"),
        (packet[:3] + b"\x02" + packet[4:], "block"),
        (packet[:-1] + b"\x01", "crc"),
    ]:
        with pytest.raises(ValueError, match=error):
            decode(malformed, SID, 1)


def test_t10_undecodable_then_known(tmp_path):
    from xorcast.protocol import xor_blocks
    from xorcast.receiver import Loss, Receiver
    from xorcast.records import Log, events, new_run

    folder = new_run(tmp_path, {})
    a, b = bytes(range(256)) * 3, bytes([33]) * 768
    with Log(folder, "C") as log:
        receiver = Receiver(log, Loss())
        packet = encode(log.session, 1, 64, (0, 1), xor_blocks(a, b))
        receiver.ingest(packet, 1)
        assert receiver.blocks == {}
        receiver.ingest(encode(log.session, 1, 65, 1, b), 1)
        assert receiver.blocks == {1: b}
        receiver.ingest(packet, 1)
        receiver.ingest(packet, 1)
        assert receiver.blocks == {0: a, 1: b}
    assert [
        e["event"] for e in events(folder, "C") if e["event"] not in {"start", "arrive"}
    ] == ["undecodable", "restore", "restore", "duplicate"]
