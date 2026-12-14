"""各进程独立写日志，管理器只读取已经完整写入的行。"""

import json
import os
import secrets
import time
from datetime import datetime
from pathlib import Path


def save(path: Path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def new_run(root: Path, config: dict) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = root / f"{stamp}-{secrets.token_hex(8)}"
    folder.mkdir(parents=True)
    save(folder / "config.json", config)
    return folder


def events(folder: Path, role: str) -> list[dict]:
    path = folder / f"{role}.jsonl"
    if not path.exists():
        return []
    with path.open("rb") as stream:
        return [json.loads(line) for line in stream if line.endswith(b"\n")]


class Log:
    def __init__(self, folder: Path, role: str):
        self.folder = folder
        self.role = role
        self.session = folder.name.split("-")[-1]
        self.file = (folder / f"{role}.jsonl").open("x", encoding="utf-8", buffering=1)

    def __enter__(self):
        self("start")
        return self

    def __call__(self, event, **fields):
        entry = dict(
            run=self.folder.name,
            session=self.session,
            role=self.role,
            pid=os.getpid(),
            time_ns=time.monotonic_ns(),
            event=event,
            **fields,
        )
        self.file.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def __exit__(self, kind, error, traceback):
        if error:
            self("error", reason=str(error) or kind.__name__)
        self.file.close()
