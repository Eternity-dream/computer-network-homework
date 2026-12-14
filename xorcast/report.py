"""从批次目录中的原始日志校验逐场数据，按配对编号汇总。"""

import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import mean, median, quantiles

from .charts import charts
from .experiments import cases
from .history import read
from .protocol import STRATEGIES, bitmap
from .records import events
from .session import summarize


def verify(root, sample):
    folder = root / sample["run"]
    config = read(folder, "config.json")
    result = read(folder, "summary.json")
    pair = read(folder, "comparison.json")
    stats = summarize(folder, config["members"])
    logs = events(folder, "S")
    sent = [e for e in logs if e["event"] == "sent"]
    if [e["seq"] for e in sent] != list(range(len(sent))) or any(
        e["size"] != 796 for e in sent
    ):
        raise ValueError(f"{folder.name} 发送序列或长度异常")
    if sample["status"] == "success":
        if not logs or logs[-1]["event"] != "finish" or not logs[-1]["ok"]:
            raise ValueError(f"{folder.name} 发送端未成功结束")
        reports = [
            e["message"]
            for e in logs
            if e["event"] == "control_in" and e["message"]["type"] == "REPORT"
        ]
        for role in config["members"]:
            observed = [msg for msg in reports if msg["member"] == role]
            if (
                not observed
                or observed[-1]["digest"] != stats["digest"]
                or observed[-1]["bitmap"] != bitmap([])
            ):
                raise ValueError(f"{folder.name} {role} 未完成校验")
            if observed[0]["bitmap"] != bitmap(config["losses"][role]["first"]):
                raise ValueError(f"{folder.name} {role} 首轮缺块与预设不一致")
            if stats["receivers"][role]["reports"] != observed:
                raise ValueError(f"{folder.name} {role} 收发日志中的报告不一致")
        if sample["group"] == "E1":
            count = 16 - config["k"] if config["strategy"] == "baseline" else 8
            if len(stats["repairs"]) != count:
                raise ValueError(f"{folder.name} 实测补包与理论值不符")
    expected = {
        "run": result["run"],
        "status": result["status"],
        "reason": result["reason"],
        "eligible": int(pair["ok"]),
        "members": len(config["members"]),
        "k": config["k"],
        "rate": config["rate"],
        "seed": config["seed"],
        "strategy": config["strategy"],
        "pair_id": config["pair_id"],
        "repairs": len(stats["repairs"]),
        "restored": sum(len(r["actual"]) for r in stats["repairs"]),
        "first": len(sent) - len(stats["repairs"]),
    }
    for key in (
        "sent",
        "rounds",
        "original_repairs",
        "xor_repairs",
        "udp_bytes",
        "control_bytes",
        "total_bytes",
        "scheduling_ns",
        "elapsed_ms",
        "digest",
    ):
        expected[key] = stats[key]
    for key, value in expected.items():
        if sample[key] != ("" if value is None else str(value)):
            raise ValueError(f"{folder.name} 的 {key} 与日志不一致")
    return {k: v for k, v in config.items() if k != "strategy"}


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def paired(root):
    with (root / "runs.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    specs = list(cases())
    if len(rows) != 2 * len(specs) or len({r["run"] for r in rows}) != len(rows):
        raise ValueError("批次缺少运行记录或存在重复运行")
    result = []
    for n, (group, params) in enumerate(specs, 1):
        first, second = rows[2 * n - 2 : 2 * n]
        if (first["position"], second["position"]) != ("1", "2"):
            raise ValueError(f"第 {n} 对的执行次序错误")
        a, b = (second, first) if n % 2 == 0 else (first, second)
        if (a["strategy"], b["strategy"]) != STRATEGIES or a["pair_id"] != b["pair_id"]:
            raise ValueError(f"第 {n} 对的策略顺序或配对编号错误")
        config = verify(root, a)
        if config != verify(root, b) or any(config[k] != v for k, v in params.items()):
            raise ValueError(f"第 {n} 对的实验条件不一致")
        if any(r["group"] != group or int(r["pair"]) != n for r in (a, b)):
            raise ValueError(f"第 {n} 对分组错误")
        valid = all(r["status"] == "success" and r["eligible"] == "1" for r in (a, b))
        if valid and a["digest"] != b["digest"]:
            raise ValueError(f"第 {n} 对源图不一致")
        result.append((a, b, valid))
    return result


def differences(pairs):
    rows = []
    for a, b, valid in pairs:
        row = {key: a[key] for key in ("group", "k", "rate", "seed", "pair_id")}
        row.update(baseline=a["run"], idnc=b["run"], valid=int(valid))
        for key in (
            "repairs",
            "total_bytes",
            "control_bytes",
            "elapsed_ms",
            "rounds",
            "scheduling_ns",
        ):
            row[key + "_saved"] = (
                round(float(a[key]) - float(b[key]), 3) if valid else None
            )
        row["repair_reduction"] = (
            round(row["repairs_saved"] / int(a["repairs"]), 6)
            if valid and int(a["repairs"])
            else None
        )
        rows.append(row)
    return rows


def p95(samples):
    if len(samples) < 2:
        return samples[0] if samples else None
    return round(quantiles(samples, n=100, method="inclusive")[94], 3)


def grouped(pairs):
    by_condition = defaultdict(list)
    for a, b, valid in pairs:
        by_condition[(a["group"], a["k"], a["rate"])].append((a, b, valid))
    rows = []
    for (group, k, rate), items in by_condition.items():
        good = [(a, b) for a, b, valid in items if valid]
        row = {
            "group": group,
            "k": k,
            "rate": rate,
            "pairs": len(items),
            "valid": len(good),
        }
        for i, label in enumerate(STRATEGIES):
            row[label + "_success"] = sum(
                item[i]["status"] == "success" for item in items
            )
            times = [float(item[i]["elapsed_ms"]) for item in good]
            for key in ("repairs", "rounds", "total_bytes", "control_bytes"):
                row[label + "_" + key] = (
                    round(mean(int(item[i][key]) for item in good), 3) if good else None
                )
            row[label + "_p50_ms"] = round(median(times), 3) if times else None
            row[label + "_p95_ms"] = p95(times)
        for key in ("repairs", "total_bytes", "control_bytes", "elapsed_ms"):
            delta = [float(a[key]) - float(b[key]) for a, b in good]
            row["mean_saved_" + key] = round(mean(delta), 3) if delta else None
        rows.append(row)
    return rows


def report(root):
    pairs = paired(root)
    summary = grouped(pairs)
    write_csv(root / "pairs.csv", differences(pairs))
    write_csv(root / "groups.csv", summary)
    charts(root, pairs, summary)
    return pairs, summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    batches, groups = report(parser.parse_args().folder)
    print(f"已复核 {len(batches) * 2} 场，汇总 {len(groups)} 个实验条件。")
