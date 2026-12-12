#!/usr/bin/env python3
"""下架一个模组：写进 blocklist.json，然后重写索引。

用法：
    python tools/takedown.py <mod_id> "<原因>"
    python tools/takedown.py --restore <mod_id>

下架只做两件事：
  1. 在 blocklist.json 里记一条（id / 原因 / 时间）；
  2. 从 index.json 里摘掉该模组 —— 新玩家看不到、也装不上。

已经装在玩家机器上的那份不动，客户端会显示成“本地”模组，玩家自己能卸载。
"""

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BLOCK = ROOT / "blocklist.json"


def load():
    if not BLOCK.is_file():
        return {"blocked": []}
    try:
        data = json.loads(BLOCK.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("blocked"), list):
            return {"blocked": []}
        return data
    except Exception:
        return {"blocked": []}


def save(data):
    BLOCK.write_text(json.dumps(data, ensure_ascii=False, indent="\t") + "\n", encoding="utf-8")


def blocked_ids():
    return {str(e.get("id", "")) for e in load().get("blocked", []) if isinstance(e, dict)}


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2

    restore = argv[1] == "--restore"
    mod_id = argv[2] if restore else argv[1]
    reason = "" if restore else (argv[2] if len(argv) > 2 else "未说明")

    data = load()
    items = [e for e in data.get("blocked", []) if isinstance(e, dict)]

    if restore:
        kept = [e for e in items if str(e.get("id")) != mod_id]
        if len(kept) == len(items):
            print("模组 %s 不在黑名单里" % mod_id)
        data["blocked"] = kept
        save(data)
        print("[restore] %s 已解封" % mod_id)
    else:
        kept = [e for e in items if str(e.get("id")) != mod_id]
        kept.append({
            "id": mod_id,
            "reason": reason,
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
        data["blocked"] = kept
        save(data)
        print("[block] %s：%s" % (mod_id, reason))

    rc = subprocess.call([sys.executable, str(ROOT / "tools" / "build_index.py")])
    if rc != 0:
        print("重建索引失败（blocklist 已写入，下次构建会生效）")
        return rc
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
