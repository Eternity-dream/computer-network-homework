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
