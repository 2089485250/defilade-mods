#!/usr/bin/env python3
"""扫描 mods_src/，打包模组并生成 index.json。

目录约定：
    mods_src/<mod_id>/manifest.json   必填（id/name/version/author/summary/tags/depends）
    mods_src/<mod_id>/**              原样打进 zip 根目录（不含 .uid 之类的编辑器副产物）

产物：
    packs/<mod_id>-<version>-<sha8>.zip   小包，进 git，走 jsDelivr
    dist/<mod_id>-<version>.zip           大包，不进 git，由 CI 传到 GitHub Release
    index.json                            合并历史版本后重写；latest 取版本号最大的那个
    release_assets.json                   本次需要上传 Release 的包清单（CI 读它）

为什么要带 sha8：
    jsDelivr 的边缘缓存是按路径缓存的，同一版本号改了内容，路径不变就会一直发旧包
    （实测即便回源新了，部分节点仍然要等缓存过期）。把内容前 8 位 sha 拼进文件名，
    内容一变路径就变，新路径没有旧缓存，彻底绕开这个问题。旧的同版本文件会被清掉。

为什么 url 用 @refs/heads/registry：
    实测 @registry 会被 jsDelivr 当成“版本号/tag”解析，三个节点都还停在十几个小时前
    那份带 raw.githubusercontent 旧 url 的老索引，永远不更新。显式写成 refs/heads 才可靠。

分发阈值：
    单包 ≤ MODHUB_JS_MAX（默认 20 MB）走 packs/ + jsDelivr；
    超过就落到 dist/，索引里的 url 直接指向 Release asset。
    环境变量留空或非法时一律回退到 20 MB。

黑名单：
    blocklist.json 里的 id 会被跳过打包，并从 index.json 中剔除；
    同时在 index.json 写一个 blocked 数组，让客户端能区分“被下架”和“查无此模组”。

剪枝：
    索引里某个版本指向的包已经不在 packs/（且不是 Release 资产），就把该版本从索引删掉；
    一个模组的版本全没了，整条记录删掉。否则客户端会拿到 404 死链。

跳过项：
    .uid 后缀与所有以 . 开头的路径；以及 filelist.json ——
    它是本脚本写进包里的产物，如果源码目录里也有一份（比如从旧包解出来忘了删），
    zip 里就会出现两个同名条目，客户端可能读到旧的那个，对 manifest.json 报校验失败。

只用标准库，CI 上直接 `python tools/build_index.py`。
"""

import hashlib
import json
import os
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "mods_src"
PACKS = ROOT / "packs"
DIST = ROOT / "dist"
INDEX = ROOT / "index.json"
BLOCK = ROOT / "blocklist.json"
RELEASE_ASSETS = ROOT / "release_assets.json"
REPO = os.environ.get("GITHUB_REPOSITORY", "2089485250/defilade-mods")
CDN = "https://fastly.jsdelivr.net/gh/" + REPO + "@refs/heads/registry/packs/"
RELEASE_BASE = "https://github.com/" + REPO + "/releases/download/"
DEFAULT_CHANNEL = os.environ.get("MODHUB_CHANNEL", "demo-0.1.212")
FIXED_TIME = (2020, 1, 1, 0, 0, 0)
SKIP_SUFFIX = (".uid",)
SKIP_NAMES = ("filelist.json",)


def env_int(name, default):
    raw = str(os.environ.get(name, "") or "").strip()
    if not raw:
        return default
    try:
        v = int(raw)
    except ValueError:
        log("[warn] %s=%r 不是整数，按默认 %d 算" % (name, raw, default))
        return default
    return v if v > 0 else default


JS_MAX = env_int("MODHUB_JS_MAX", 20 * 1024 * 1024)


def log(msg):
    print(msg, flush=True)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def ver_key(ver):
    nums = [int(x) for x in re.findall(r"\d+", str(ver))]
    return nums or [0]


def load_blocked():
    if not BLOCK.is_file():
        return {}
    try:
        data = json.loads(BLOCK.read_text(encoding="utf-8"))
        out = {}
        for e in data.get("blocked", []):
            if isinstance(e, dict) and e.get("id"):
                out[str(e["id"])] = str(e.get("reason", ""))
        return out
    except Exception as exc:
        log("[warn] blocklist.json 读不了：%s" % exc)
        return {}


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
        if f.name in SKIP_NAMES:
            log("[skip] %s/%s 是打包产物，不当作源码" % (mod_dir.name, f.name))
            continue
        rel = f.relative_to(mod_dir).as_posix()
        if any(part.startswith(".") for part in rel.split("/")):
            continue
        out.append((rel, f))
    return out


def clean_packs_version(mod_id, version, keep=""):
    """清掉同一个版本下的旧包文件（无指纹名、.b64、旧指纹）。"""
    if not PACKS.is_dir():
        return
    plain = "%s-%s." % (mod_id, version)
    fp = "%s-%s-" % (mod_id, version)
    for f in sorted(PACKS.iterdir()):
        if not f.is_file() or f.name == keep:
            continue
        if f.name.startswith(plain) or f.name.startswith(fp):
            f.unlink()
            log("[clean] 移除同版本的旧包 %s" % f.name)


def build_pack(mod_id, version, files):
    """返回 (路径, 文件数, 是否大包, sha256)。大包落在 dist/，小包搬回 packs/。"""
    # 双保险：目录里混进来的 filelist.json 不该进包，否则 zip 里会有两个同名条目。
    files = [(rel, path) for rel, path in files
             if rel not in SKIP_NAMES and path.name not in SKIP_NAMES]
    DIST.mkdir(parents=True, exist_ok=True)
    name = "%s-%s.zip" % (mod_id, version)
    out = DIST / name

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

    digest = sha256_bytes(out.read_bytes())
    size = out.stat().st_size
    if size <= JS_MAX:
        PACKS.mkdir(parents=True, exist_ok=True)
        # 文件名带内容指纹，内容变了路径就变，jsDelivr 不会给旧包
        final = PACKS / ("%s-%s-%s.zip" % (mod_id, version, digest[:8]))
        out.replace(final)
        clean_packs_version(mod_id, version, keep=final.name)
        return final, len(files) + 1, False, digest
    clean_packs_version(mod_id, version)
    return out, len(files) + 1, True, digest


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


def pack_exists(url):
    """索引里的 url 到底还指得到文件吗（按 url 里的文件名查，兼容历史命名）。"""
    if not url:
        return False
    if "releases/download/" in url:
        return True  # Release 资产不在仓库里，不当死链看
    name = url.split("?")[0].rsplit("/", 1)[-1]
    if not name:
        return False
    return (PACKS / name).is_file()


def prune_dead(index):
    """删掉指向不存在的包的版本，返回 (是否有改动, 被整条删掉的模组数)。"""
    touched = False
    dropped_mods = 0
    kept = []
    for m in index["mods"]:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id", ""))
        versions = [v for v in (m.get("versions") or []) if isinstance(v, dict)]
        if not versions:
            kept.append(m)
            continue
        alive = []
        for v in versions:
            if pack_exists(str(v.get("url", ""))):
                alive.append(v)
            else:
                log("[prune] %s %s 的包已不在 packs/，从索引删除该版本" % (mid, str(v.get("v", ""))))
                touched = True
        if not alive:
            log("[prune] %s 已无可用版本，整条从索引移除" % mid)
            dropped_mods += 1
            touched = True
            continue
        m["versions"] = alive
        m["latest"] = str(alive[-1].get("v"))
        kept.append(m)
    index["mods"] = kept
    return touched, dropped_mods


def main():
    blocked = load_blocked()
    index = load_index()
    by_id = {str(m.get("id", "")): m for m in index["mods"] if isinstance(m, dict)}
    changed = False
    assets = []

    if SRC.is_dir():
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
            if mod_id in blocked:
                log("[skip] %s 在 blocklist 里（%s），不打包" % (mod_id, blocked[mod_id] or "无理由"))
                continue

            files = source_files(mod_dir)
            if not files:
                log("[warn] %s 没有可打包的文件，跳过" % mod_dir)
                continue

            zip_path, n, big, digest = build_pack(mod_id, ver, files)
            size = zip_path.stat().st_size
            tag = "mod-%s-%s" % (mod_id, ver)

            if big:
                url = RELEASE_BASE + tag + "/" + zip_path.name
                assets.append({"id": mod_id, "v": ver, "tag": tag, "name": zip_path.name, "path": "dist/" + zip_path.name})
                log("[big] %s %s -> %s，走 Release（%.1f MB）" % (mod_id, ver, tag, size / 1048576.0))
            else:
                url = CDN + zip_path.name
                stale = DIST / zip_path.name
                if stale.is_file():
                    stale.unlink()
                    log("[clean] 移除 dist 里的同名旧包 %s" % stale.name)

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
                "url": url,
                "size": size,
                "sha256": digest,
            })
            versions.sort(key=lambda v: ver_key(v.get("v", "0")))
            entry["versions"] = versions
            entry["latest"] = str(versions[-1]["v"])

            log("[pack] %s %s -> %s (%d files, %d B, %s)" % (mod_id, ver, zip_path.name, n, size, digest[:12]))
            changed = True

    before = len(index["mods"])
    index["mods"] = [m for m in index["mods"] if str(m.get("id", "")) not in blocked]
    removed = before - len(index["mods"])
    if removed:
        log("[block] 从索引里剔除 %d 个被下架的模组" % removed)
        changed = True

    pruned, _dropped = prune_dead(index)
    if pruned:
        changed = True

    # 黑名单本身变了也要重写（哪怕那个 id 早就不在索引里）
    old_blocked = sorted(str(x) for x in index.get("blocked", []) if isinstance(x, str))
    if old_blocked != sorted(blocked.keys()):
        changed = True

    # 大包清单总是重写：上次跑出来的不能残留到这次
    RELEASE_ASSETS.write_text(json.dumps(assets, ensure_ascii=False, indent="\t") + "\n", encoding="utf-8")
    if assets:
        log("[release] %d 个大包待上传：%s" % (len(assets), ", ".join(a["tag"] for a in assets)))

    if not changed:
        log("没有新版本，index.json 保持原样")
        return 0

    index["schema"] = 1
    if DEFAULT_CHANNEL:
        index["game_channel"] = DEFAULT_CHANNEL
    # 告诉客户端哪些是被下架的，而不是“查无此模组”
    if blocked:
        index["blocked"] = sorted(blocked.keys())
    else:
        index.pop("blocked", None)
    index["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    index["mods"].sort(key=lambda m: str(m.get("id", "")))

    INDEX.write_text(json.dumps(index, ensure_ascii=False, indent="\t") + "\n", encoding="utf-8")
    log("[index] %d mods -> %s" % (len(index["mods"]), INDEX))
    return 0


if __name__ == "__main__":
    sys.exit(main())
