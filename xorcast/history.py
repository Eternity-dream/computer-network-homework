"""只读已落盘的传输记录。预检与进行中的会话没有可回放结果。"""

import json
import re
from pathlib import Path

from .session import summarize
from .tiles import PRESETS

RUN_NAME = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{16}")
PREVIEWS = {"S.png", *(f"{role}{s}.png" for role in "ABC" for s in ("", "-0"))}


def saved(root: Path, name: str):
    folder = root / name
    if (
        not RUN_NAME.fullmatch(name)
        or folder.is_symlink()
        or not (folder / "summary.json").is_file()
    ):
        raise FileNotFoundError(name)
    return folder


def read(folder, filename):
    return json.loads((folder / filename).read_text(encoding="utf-8"))


def session_info(folder, config, data, archive=False):
    network = config["network"]
    base = "archive" if archive else "view"
    previews = {}
    for name in PREVIEWS:
        path = folder / name
        if path.is_file():
            previews[name] = f"/{base}/{folder.name}/{name}?v={path.stat().st_mtime_ns}"
    return data | {
        "network": network | {"tcp": network["tcp_port"]},
        "config": config,
        "previews": previews,
    }


def replay(root, name):
    folder = saved(root, name)
    config = read(folder, "config.json")
    if "strategy" not in config:
        raise FileNotFoundError(name)
    data = read(folder, "summary.json")
    if "xor_repairs" not in data:
        # 早期记录只保存了实际受益端，从接收日志还原每端恢复的块号。
        details = summarize(folder, config["members"])
        for key in (
            "repairs",
            "receivers",
            "original_repairs",
            "xor_repairs",
            "scheduling_ns",
        ):
            data[key] = details[key]
    if (folder / "comparison.json").exists():
        data["comparison"] = read(folder, "comparison.json")
    return session_info(folder, config, data, archive=True)


def history(root):
    if not root.is_dir():
        return []
    items = []
    seen = set()
    for entry in sorted(
        root.iterdir(), key=lambda p: p.stat().st_mtime_ns, reverse=True
    ):
        try:
            folder = saved(root, entry.name)
            config = read(folder, "config.json")
            if "strategy" not in config:
                continue
            pair_id = config.get("pair_id")
            if pair_id and pair_id in seen:
                continue
            paired = (folder / "comparison.json").exists()
            if pair_id and not paired:
                continue
            result = read(folder, "comparison.json" if paired else "summary.json")
            if paired:
                seen.add(pair_id)
            items.append(
                {
                    "run": folder.name,
                    "strategy": "compare" if paired else config["strategy"],
                    "scenario": config["scenario"],
                    "count": len(config["members"]),
                    "image": config["image"] if config["image"] in PRESETS else None,
                    "k": config["k"],
                    "rate": config["rate"],
                    "status": result["status"],
                }
            )
        except (OSError, ValueError, KeyError):
            continue
    return items
