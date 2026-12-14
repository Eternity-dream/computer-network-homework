"""E1、E2 串行实验与可独立复算的逐场记录。"""

import csv
import hashlib
import os
import platform
from dataclasses import asdict
from pathlib import Path

from .comparison import Comparison, metrics
from .protocol import Timing
from .records import events, new_run, save


def cases():
    for k in range(9):
        for index in range(3):
            yield "E1", {"scenario": "overlap", "k": k, "seed": index}
    for rate in (0, 0.05, 0.15, 0.30):
        for seed in range(20):
            yield "E2", {"scenario": "random", "rate": rate, "seed": seed}


def load():
    try:
        return round(os.getloadavg()[0], 3)
    except (OSError, AttributeError):
        return None


def row(session, group, number, position, paired):
    result = session.result
    config = session.config
    logs = events(session.folder, "S")
    start = next((e["time_ns"] for e in logs if e["event"] == "timer_start"), None)
    failure_ms = (
        round((logs[-1]["time_ns"] - start) / 1e6, 3)
        if start and not result["ok"]
        else None
    )
    return {
        "group": group,
        "pair": number,
        "position": position,
        "pair_id": config["pair_id"],
        "eligible": int(paired),
        "k": config["k"],
        "rate": config["rate"],
        "seed": config["seed"],
        "strategy": config["strategy"],
        "members": len(config["members"]),
        "digest": result["digest"],
        **metrics(result),
        "first": result["sent"] - len(result["repairs"]),
        "restored": sum(len(e["actual"]) for e in result["repairs"]),
        "failure_ms": failure_ms,
        "load_1min": load(),
    }


def run_batch(root, net, plan=None):
    timing = Timing()
    sources = Path(__file__).parent
    version = hashlib.sha256(
        b"".join(p.read_bytes() for p in sorted(sources.glob("*.py")))
    ).hexdigest()
    folder = new_run(
        root / "batches",
        {
            "system": platform.system(),
            "release": platform.release(),
            "architecture": platform.machine(),
            "python": platform.python_version(),
            "code_sha256": version,
            "cpus": os.cpu_count(),
            "load_1min": load(),
            "network": asdict(net),
            "timing": asdict(timing),
            "previews": False,
        },
    )
    print(folder, flush=True)
    rows = []
    with (folder / "runs.csv").open("w", encoding="utf-8", newline="") as stream:
        for n, (group, params) in enumerate(cases() if plan is None else plan, 1):
            pair = Comparison(
                folder, net, timing, reverse=n % 2 == 0, previews=False, **params
            )
            data = pair.run()
            for pos, session in enumerate(pair.sessions, 1):
                sample = row(session, group, n, pos, data["ok"])
                if not rows:
                    writer = csv.DictWriter(
                        stream, fieldnames=list(sample), lineterminator="\n"
                    )
                    writer.writeheader()
                writer.writerow(sample)
                rows.append(sample)
            stream.flush()
            if n % 10 == 0 or not data["ok"]:
                print(f"{group} 已记录 {len(rows)} 场", data["reason"], flush=True)
            if data["status"] == "cancelled":
                break
    result = {
        "folder": str(folder),
        "runs": len(rows),
        "ok": all(r["eligible"] for r in rows),
        "success": sum(r["status"] == "success" for r in rows),
    }
    save(folder / "summary.json", result)
    return result
