#!/usr/bin/env python3
"""从举报 Issue 的正文里抠出模组 id，并判断它还在不在索引里。

GitHub Issue 表单渲染出来的正文长这样：

    ### 模组 id

    hello_mod

    ### 问题类型

    恶意代码

    ...

所以按 "### 标题" 分段解析，不靠正则猜。
结果写进 $GITHUB_OUTPUT，供 workflow 里下一步做评论。
"""

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "index.json"

ID_KEYS = ["模组 id", "模组id", "mod id", "modid", "模组"]
TYPE_KEYS = ["问题类型", "类型", "type"]
EVIDENCE_KEYS = ["复现步骤", "证据", "说明", "steps"]


def split_sections(body):
    """按 `### 标题` 切开，返回 {标题: 内容}。"""
    out = {}
    cur = None
    buf = []
    for line in str(body or "").splitlines():
        m = re.match(r"^#{2,4}\s*(.+?)\s*$", line)
        if m:
            if cur:
                out[cur] = "\n".join(buf).strip()
            cur = m.group(1).strip()
            buf = []
        elif cur:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf).strip()
    return out


def pick(sections, keys):
    for name, value in sections.items():
        low = name.lower()
        for k in keys:
            if k.lower() in low:
                return value
    return ""


def clean_id(text):
    text = str(text or "").strip()
    if not text:
        return ""
    first = text.splitlines()[0].strip()
    first = first.strip("`*_ -")
    m = re.search(r"[a-z][a-z0-9_]{1,39}", first.lower())
    return m.group(0) if m else ""


def load_index():
    if not INDEX.is_file():
        return {}
    try:
        data = json.loads(INDEX.read_text(encoding="utf-8"))
        return {str(m.get("id")): m for m in data.get("mods", []) if isinstance(m, dict)}
    except Exception:
        return {}


def main():
    body = os.environ.get("ISSUE_BODY", "")
    sections = split_sections(body)
    mod_id = clean_id(pick(sections, ID_KEYS))
    kind_raw = pick(sections, TYPE_KEYS)
    kind = kind_raw.splitlines()[0].strip() if kind_raw else ""
    evidence = pick(sections, EVIDENCE_KEYS)

    mods = load_index()
    found = mod_id in mods
    latest = str(mods.get(mod_id, {}).get("latest", "")) if found else ""
    has_evidence = len(evidence.strip()) >= 8

    lines = [
        "mod_id=" + mod_id,
        "found=" + ("true" if found else "false"),
        "latest=" + latest,
        "kind=" + kind.replace("\n", " "),
        "evidence=" + ("true" if has_evidence else "false"),
    ]

    text = "\n".join(lines) + "\n"
    out_path = os.environ.get("GITHUB_OUTPUT")
    if out_path:
        with open(out_path, "a", encoding="utf-8") as f:
            f.write(text)
    print(text, end="")

    if not mod_id:
        print("没解析出模组 id，需要人工补充")
    return 0


if __name__ == "__main__":
    sys.exit(main())
