"""工作目录的 .env：读、写。值只在这里进出，不打印、不回给前端。环境变量优先于 .env（和 adapters/env.py 一致）。"""
from __future__ import annotations

import os
import re
from pathlib import Path


def read(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        m = re.match(r"\s*(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*)$", line)
        if not m:
            continue
        v = m[2].strip()
        if v[:1] not in ("'", '"'):
            v = "" if v.startswith("#") else v.split(" #", 1)[0].strip()
        out[m[1]] = v.strip("'\"")
    return {k: os.environ.get(k) or v for k, v in out.items()} | {k: v for k, v in os.environ.items() if v and k not in out}


def write(path: Path, values: dict[str, str]) -> None:
    """改几个值，其余的行原样留着；值为空就是清掉。"""
    for v in values.values():
        if re.search(r"[\x00-\x1f'\"]| #", v) or v.startswith("#"):
            raise ValueError("里面有换行、引号或 #，请重新复制一次")
    lines, left = path.read_text(encoding="utf-8").splitlines() if path.exists() else [], dict(values)
    for i, line in enumerate(lines):
        m = re.match(r"\s*(?:export\s+)?([A-Za-z_]\w*)\s*=", line)
        if m and m[1] in left:
            lines[i] = f"{m[1]}={left.pop(m[1])}"
    lines += [f"{k}={v}" for k, v in left.items()]
    tmp = path.with_name(".env.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
