import csv
import json
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

from xorcast.console import Console


def request(server, path, body=None, expected=200):
    client = HTTPConnection(*server.server_address, timeout=5)
    try:
        if body is None:
            client.request("GET", path)
        else:
            client.request(
                "POST", path, json.dumps(body), {"Content-Type": "application/json"}
            )
        response = client.getresponse()
        assert response.status == expected
        raw = response.read()
        return (
            json.loads(raw)
            if response.headers.get_content_type() == "application/json"
            else raw
        )
    finally:
        client.close()


def test_console_lifecycle(net, tmp_path):
    port = 0
    for n in range(3):
        with Console(net, tmp_path, port) as server:
            port = server.server_port
            thread = Thread(target=server.serve_forever, args=(0.03,))
            thread.start()
            try:
                assert request(server, "/api/state")["status"] == "idle"
                assert b"XORCast" in request(server, "/")
                request(server, "/api/start", {"scenario": "random", "rate": 2}, 400)
                request(server, "/api/start", {"scenario": "single", "interval": 6})
                request(server, "/api/start", {}, 409)
                state = request(server, "/api/state")
                assert state["status"] == "running"
                run = state["run"]
                server.thread.join(5)
                state = request(server, "/api/state")
                assert state["status"] == "success" and state["run"] == run
                assert state["repairs"][0]["actual"] == ["A"]
                assert len(state["repairs"]) == 1
                first = request(server, state["previews"]["A-0.png"])
                final = request(server, state["previews"]["A.png"])
                assert first != final and final == request(
                    server, state["previews"]["B.png"]
                )
                request(server, "/api/reset", {})
                assert request(server, "/api/state")["status"] == "idle"
                request(server, state["previews"]["A.png"], expected=404)
                if n == 2:
                    request(server, "/api/start", {})
                request(server, "/api/exit", {})
                thread.join(2)
                assert not thread.is_alive() and not server.thread.is_alive()
            finally:
                server.shutdown()
                thread.join()


def test_s04_comparison_and_history(net, tmp_path):
    with Console(net, tmp_path, 0) as server:
        thread = Thread(target=server.serve_forever, args=(0.03,))
        thread.start()
        try:
            request(
                server,
                "/api/start",
                {"scenario": "complement", "strategy": "compare", "interval": 2},
            )
            server.thread.join(6)
            data = request(server, "/api/state")
            pair = data["comparison"]
            assert pair["ok"] and pair["repair_reduction"] == 0.5
            a, b = pair["results"]["baseline"], pair["results"]["idnc"]
            assert a["run"] != b["run"] and (a["sent"], b["sent"]) == (80, 72)
            request(server, "/api/reset", {})
            request(
                server,
                "/api/start",
                {
                    "scenario": "conflict",
                    "strategy": "idnc",
                    "interval": 2,
                    "receivers": 3,
                },
            )
            server.thread.join(5)
            third = request(server, "/api/state")
            assert third["ok"] and third["xor_repairs"] == 0
            assert request(server, third["previews"]["C.png"]) == request(
                server, third["previews"]["S.png"]
            )
            assert [i["strategy"] for i in request(server, "/api/history")] == [
                "idnc",
                "compare",
            ]
            files = {p: p.stat().st_mtime_ns for p in tmp_path.glob("*/*.jsonl")}
            results = [request(server, "/api/history/" + x["run"]) for x in (a, b)]
            assert results[0]["config"]["losses"] == results[1]["config"]["losses"]
            assert results[0]["digest"] == results[1]["digest"]
            for r in results:
                assert r["comparison"] == pair
                assert request(server, r["previews"]["A-0.png"])
                assert r["run"] != third["run"]
                sent = [
                    json.loads(row)
                    for row in (tmp_path / r["run"] / "S.jsonl")
                    .read_text()
                    .splitlines()
                ]
                assert r["sent"] == sum(e["event"] == "sent" for e in sent)
            assert files == {
                p: p.stat().st_mtime_ns for p in tmp_path.glob("*/*.jsonl")
            }
            assert request(server, "/api/state")["run"] == third["run"]
        finally:
            server.shutdown()
            thread.join()


def test_experiment_summary(net, tmp_path):
    with Console(net, tmp_path, 0) as server:
        thread = Thread(target=server.serve_forever, args=(0.03,))
        thread.start()
        try:
            result = request(server, "/api/experiments")
            assert len(result) == 13 and sum(int(row["pairs"]) for row in result) == 107
            repository = Path(__file__).resolve().parents[1]
            with (repository / "docs" / "results" / "groups.csv").open(
                encoding="utf-8", newline=""
            ) as stream:
                assert result == list(csv.DictReader(stream))
            assert (repository / "results" / "console.png").is_file()
            assert (repository / "results" / "xorcast.gif").is_file()
            assert (repository / "docs" / "results" / "E1.svg").is_file()
            assert (repository / "XORCast.pdf").is_file()
            from PIL import Image

            with Image.open(repository / "results" / "xorcast.gif") as animation:
                assert animation.n_frames == 17
                assert animation.info["loop"] == 0
            with Image.open(repository / "results" / "xorcast.png") as still:
                assert still.size == (1280, 448)
            assert request(server, "/api/state")["status"] == "idle"
        finally:
            server.shutdown()
            thread.join()
