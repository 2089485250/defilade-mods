#!/usr/bin/env python3
"""扫描 mods_src/，打包模组并生成 index.json。

目录约定：
    mods_src/<mod_id>/manifest.json   必填（id/name/version/author/summary/tags/depends）
    mods_src/<mod_id>/**              原样打进 zip 根目录（不含 .uid 之类的编辑器副产物）

产物：
    packs/<mod_id>-<version>.zip      确定性打包（固定时间戳、固定顺序），同一份源码永远同一个哈希
    index.json                        合并历史版本后重写；latest 取版本号最大的那个

只用标准库，CI 上直接 `python tools/build_index.py`。
"""

import hashlib
import json
import os
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "mods_src"
PACKS = ROOT / "packs"
INDEX = ROOT / "index.json"
REPO = os.environ.get("GITHUB_REPOSITORY", "2089485250/defilade-mods")
CDN = "https://fastly.jsdelivr.net/gh/" + REPO + "@registry/packs/"
DEFAULT_CHANNEL = os.environ.get("MODHUB_CHANNEL", "demo-0.1.212")
FIXED_TIME = (2020, 1, 1, 0, 0, 0)
SKIP_SUFFIX = (".uid",)


def log(msg):
    print(msg, flush=True)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def ver_key(ver):
    nums = [int(x) for x in re.findall(r"\d+", str(ver))]
    return nums or [0]


def read_manifest(mod_dir):
    p = mod_dir / "manifest.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        log("[warn] %s 解析失败：%s" % (p, exc))
        return None


def source_files(mod_dir):
    out = []
    for f in sorted(mod_dir.rglob("*")):
        if not f.is_file():
            continue
        if f.suffix in SKIP_SUFFIX:
            continue
        rel = f.relative_to(mod_dir).as_posix()
        if rel.startswith("."):
            continue
        out.append((rel, f))
    return out


def build_pack(mod_id, version, files):
    PACKS.mkdir(parents=True, exist_ok=True)
    out = PACKS / ("%s-%s.zip" % (mod_id, version))

    listing = {}
    for rel, path in files:
        listing[rel] = sha256_bytes(path.read_bytes())

    tmp = out.with_name(out.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, path in files:
            info = zipfile.ZipInfo(rel, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, path.read_bytes())
        info = zipfile.ZipInfo("filelist.json", FIXED_TIME)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        z.writestr(info, json.dumps(listing, ensure_ascii=False, indent=2, sort_keys=True))
    tmp.replace(out)
    return out, len(files) + 1


def load_index():
    if INDEX.is_file():
        try:
            data = json.loads(INDEX.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("mods", [])
                return data
        except Exception as exc:
            log("[warn] 现有 index.json 读不了，重建：%s" % exc)
    return {"schema": 1, "updated": "", "game_channel": DEFAULT_CHANNEL, "mods": []}


def main():
    if not SRC.is_dir():
        log("没有 mods_src/ 目录，跳过")
        return 0

    index = load_index()
    by_id = {str(m.get("id", "")): m for m in index["mods"] if isinstance(m, dict)}
    changed = False

    for mod_dir in sorted(p for p in SRC.iterdir() if p.is_dir()):
        man = read_manifest(mod_dir)
        if man is None:
            continue
        mod_id = str(man.get("id") or mod_dir.name).strip()
        ver = str(man.get("version", "")).strip()
        if mod_id != mod_dir.name:
            log("[warn] %s 的 manifest.id=%s 与目录名不一致，按 manifest 走" % (mod_dir.name, mod_id))
        if not mod_id or not ver:
            log("[warn] %s 缺 id 或 version，跳过" % mod_dir)
            continue

        files = source_files(mod_dir)
        if not files:
            log("[warn] %s 没有可打包的文件，跳过" % mod_dir)
            continue

        zip_path, n = build_pack(mod_id, ver, files)
        digest = sha256_bytes(zip_path.read_bytes())
        size = zip_path.stat().st_size

        entry = by_id.get(mod_id)
        if entry is None:
            entry = {"id": mod_id, "versions": []}
            by_id[mod_id] = entry
            index["mods"].append(entry)

        entry["name"] = str(man.get("name") or mod_id)
        entry["author"] = str(man.get("author") or "")
        entry["summary"] = str(man.get("summary") or "")
        entry["tags"] = [str(t) for t in (man.get("tags") or [])]
        if man.get("depends"):
            entry["depends"] = man["depends"]

        versions = [v for v in entry.get("versions", []) if isinstance(v, dict)]
        versions = [v for v in versions if str(v.get("v", "")) != ver]
        versions.append({
            "v": ver,
            "url": CDN + zip_path.name,
            "size": size,
            "sha256": digest,
        })
        versions.sort(key=lambda v: ver_key(v.get("v", "0")))
        entry["versions"] = versions
        entry["latest"] = str(versions[-1]["v"])

        log("[pack] %s %s -> %s (%d files, %d B, %s)" % (mod_id, ver, zip_path.name, n, size, digest[:12]))
        changed = True

    if not changed:
        log("没有新版本，index.json 保持原样")
        return 0

    index["schema"] = 1
    if DEFAULT_CHANNEL:
        index["game_channel"] = DEFAULT_CHANNEL
    from datetime import datetime, timezone
    index["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    index["mods"].sort(key=lambda m: str(m.get("id", "")))

    INDEX.write_text(json.dumps(index, ensure_ascii=False, indent="\t") + "\n", encoding="utf-8")
    log("[index] %d mods -> %s" % (len(index["mods"]), INDEX))
    return 0


if __name__ == "__main__":
    sys.exit(main())
