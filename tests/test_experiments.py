import csv
from pathlib import Path

import pytest

from xorcast import report
from xorcast.experiments import cases, run_batch


def test_batch_plan():
    specs = list(cases())
    assert len(specs) == 107
    assert [params["k"] for name, params in specs if name == "E1"] == [
        k for k in range(9) for _ in range(3)
    ]
    assert [
        (params["rate"], params["seed"]) for name, params in specs if name == "E2"
    ] == [(rate, seed) for rate in (0, 0.05, 0.15, 0.3) for seed in range(20)]


def test_batch_verify_and_recalculate(net, tmp_path, monkeypatch):
    specs = list(cases())
    plan = [specs[0], specs[27]]
    batch = run_batch(tmp_path, net, plan)
    folder = Path(batch["folder"])
    assert batch["ok"] and batch["runs"] == 4
    assert len(list(folder.glob("*/A.png"))) == 4
    assert not list(folder.glob("*/A-0.png"))
    monkeypatch.setattr(report, "cases", lambda: plan)
    pairs, groups = report.report(folder)
    assert groups[0]["mean_saved_repairs"] == 8
    assert groups[1]["mean_saved_total_bytes"] == 0
    assert report.differences(pairs)[1]["repair_reduction"] is None
    assert (folder / "E1.svg").is_file() and (folder / "E2.svg").is_file()
    with (folder / "runs.csv").open(newline="") as file:
        rows = list(csv.DictReader(file))
    assert [r["strategy"] for r in rows] == ["baseline", "idnc", "idnc", "baseline"]
    rows[0]["sent"] = "79"
    report.write_csv(folder / "runs.csv", rows)
    with pytest.raises(ValueError, match="sent"):
        report.report(folder)


def test_failed_pair():
    a = {"group": "E2", "rate": "0.3", "k": "", "status": "failed"}
    b = {"status": "success"}
    row = report.grouped([(a, b, False)])[0]
    assert (
        row["valid"] == 0 and row["baseline_success"] == 0 and row["idnc_success"] == 1
    )
    assert row["mean_saved_elapsed_ms"] is None and row["baseline_p95_ms"] is None
    assert report.p95([10, 20, 30]) == 29
