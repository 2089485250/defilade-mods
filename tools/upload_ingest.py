#!/usr/bin/env python3
"""把 upload/ 里的 zip 解成 mods_src/<id>/，然后删掉那个 zip。

用它的目的：让“上传一个模组”变成网页上一次拖拽 ——
把 zip 拖进仓库的 upload/ 目录，CI 自动解包、打包、更新索引，不用懂目录结构。

zip 的要求很宽松：
    - 里面有没有 manifest.json 都行；有就用它的 id/version/name/summary/tags
    - 没有就按文件名 `<id>-<版本>.zip` 推断，并补一份最小 manifest
    - zip 外面多套了一层同名文件夹会自动剥掉
    - 同一个 id 再上传视为整包替换（旧文件会被清掉，避免上一版残留）
    - zip 里如果带着旧包解出来的 filelist.json，会被丢掉（那是打包产物，不是源码）

只管解包，打包与索引仍由 tools/build_index.py 负责。
"""

import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "mods_src"
UPLOAD = ROOT / "upload"
BLOCK = ROOT / "blocklist.json"

ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
# 打包时自动生成的文件。源码目录里出现它，会让包里出现两个同名条目，
# 客户端读到旧的那个会对 manifest.json 报校验不过。
SKIP_NAMES = {"filelist.json"}


def log(msg):
    print(msg, flush=True)


def load_blocked():
    if not BLOCK.is_file():
        return set()
    try:
        data = json.loads(BLOCK.read_text(encoding="utf-8"))
    except Exception as exc:
        log("[warn] blocklist.json 读不了：%s" % exc)
        return set()
    out = set()
    for e in data.get("blocked", []):
        if isinstance(e, dict) and e.get("id"):
            out.add(str(e["id"]))
    return out


def parse_zip_name(zpath):
    """hello_mod-1.2.0.zip -> ("hello_mod", "1.2.0")；没有版本尾巴就只给 id。"""
    stem = zpath.stem
    m = re.match(r"^(.+?)-(\d[0-9A-Za-z._\-]*)$", stem)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return stem.strip(), ""


def safe_member(name):
    """挡掉绝对路径和向上跳的条目。"""
    if name.startswith("/") or name.startswith("\\"):
        return False
    parts = name.replace("\\", "/").split("/")
    return not any(p == ".." for p in parts)


def clear_dir(path):
    if not path.is_dir():
        return
    for old in sorted(path.rglob("*"), reverse=True):
        if old.is_file():
            old.unlink()
        elif old.is_dir():
            old.rmdir()


def ingest_one(zpath, blocked):
    if zpath.stat().st_size == 0:
        log("[warn] %s 是空文件，跳过" % zpath.name)
        return False
    try:
        zf = zipfile.ZipFile(zpath)
    except Exception as exc:
        log("[warn] %s 打不开（%s），跳过" % (zpath.name, exc))
        return False

    names = [n for n in zf.namelist() if not n.endswith("/") and not n.startswith("__MACOSX/")]
    if not names:
        log("[warn] %s 里没有文件，跳过" % zpath.name)
        zf.close()
        return False

    # zip 外套了一层目录的话自动剥掉
    prefix = ""
    tops = {n.split("/")[0] for n in names if "/" in n}
    if len(tops) == 1:
        only = list(tops)[0]
        if all(n.startswith(only + "/") for n in names):
            prefix = only + "/"

    man = None
    if (prefix + "manifest.json") in names:
        try:
            man = json.loads(zf.read(prefix + "manifest.json").decode("utf-8"))
        except Exception as exc:
            log("[warn] %s 里的 manifest.json 解析失败（%s），改用文件名推断" % (zpath.name, exc))
            man = None

    guess_id, guess_ver = parse_zip_name(zpath)
    mod_id = str((man or {}).get("id") or guess_id).strip()
    ver = str((man or {}).get("version") or guess_ver).strip()

    if not ID_RE.match(mod_id):
        log("[warn] %s 推断出的 id=%r 不合法（要小写字母开头、只含小写字母数字下划线），跳过" % (zpath.name, mod_id))
        zf.close()
        return False
    if not ver:
        log("[warn] %s 没有版本号：zip 里没 manifest.json，文件名也不像 id-版本.zip，跳过" % zpath.name)
        zf.close()
        return False
    if man is not None and guess_ver and guess_ver != ver:
        log("[warn] %s：文件名叫 %s，但 manifest.version 是 %s，以 manifest 为准"
            % (zpath.name, guess_ver, ver))
    if mod_id in blocked:
        log("[skip] %s 在黑名单里，不接收，删除该 zip" % mod_id)
        zf.close()
        zpath.unlink()
        return True

    dest = SRC / mod_id
    clear_dir(dest)
    dest.mkdir(parents=True, exist_ok=True)

    wrote = 0
    gd_files = []
    dropped = 0
    for name in names:
        if not name.startswith(prefix):
            continue
        rel = name[len(prefix):]
        if not rel or not safe_member(rel):
            log("[warn] %s 跳过可疑条目 %r" % (zpath.name, name))
            continue
        if Path(rel).name in SKIP_NAMES:
            log("[note] %s 丢掉产物文件 %s（打包时会重新生成）" % (zpath.name, rel))
            dropped += 1
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(zf.read(name))
        wrote += 1
        if rel.endswith(".gd"):
            gd_files.append(rel)
    zf.close()

    # 没 manifest 就照文件名补一份，保证 mods_src 里的结构和手工放的一致。
    # entry 取 main.gd，没有就取第一个脚本；api_level 按当前支持的 1 写。
    if man is None:
        entry = ""
        if "main.gd" in gd_files:
            entry = "main.gd"
        elif gd_files:
            entry = sorted(gd_files)[0]
        data = {
            "id": mod_id,
            "name": mod_id,
            "version": ver,
            "author": "",
            "summary": "",
            "api_level": 1,
            "tags": [],
        }
        if entry:
            data["entry"] = entry
        (dest / "manifest.json").write_text(
            json.dumps(data, ensure_ascii=False, indent="\t") + "\n", encoding="utf-8")
        wrote += 1
        log("[note] %s 没带 manifest.json，已按文件名补一份（author/summary 为空，之后可编辑）" % mod_id)

    zpath.unlink()
    log("[upload] %s -> mods_src/%s（%d 个文件，丢弃产物 %d 个，版本 %s）"
        % (zpath.name, mod_id, wrote, dropped, ver))
    return True


def main():
    if not UPLOAD.is_dir():
        log("[skip] 没有 upload/ 目录")
        return 0
    zips = sorted(UPLOAD.glob("*.zip"))
    if not zips:
        log("[skip] upload/ 里没有 zip")
        return 0
    blocked = load_blocked()
    done = 0
    for zpath in zips:
        if ingest_one(zpath, blocked):
            done += 1
    log("[upload] 处理了 %d 个 zip" % done)
    return 0


if __name__ == "__main__":
    sys.exit(main())
