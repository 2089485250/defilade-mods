#!/usr/bin/env python3
"""投稿校验：扫描 mods_src/ 下每个模组目录，检查能不能上架。

用法：
    python tools/check_submission.py [mods_src 目录] [--lenient-meta]

CI 里由 .github/workflows/pr-check.yml 调用，校验失败直接挡掉 PR。
只读文件，不改任何东西。

--lenient-meta：宽松模式。PR 是通过 upload/*.zip 拖上来的（元数据靠文件名推断）时，
                 author / summary 缺失只提示不报错，其余检查一样严。

体积规则：
    > 5 MB 不再报错，改为提示“这个包会自动走 Release 分发”；
    > 2 GB（GitHub Release 单文件上限）才报错，需要手工分卷。
"""

import json
import re
import sys
from pathlib import Path

SEMVER = re.compile(r"^\d+\.\d+\.\d+([.-][0-9A-Za-z.-]+)?$")
ID_OK = re.compile(r"^[a-z][a-z0-9_]{1,39}$")

ALLOWED_SUFFIX = {
    ".gd", ".json", ".cfg", ".txt", ".md", ".csv", ".tscn", ".tres", ".res",
    ".png", ".jpg", ".jpeg", ".webp", ".svg", ".ogg", ".wav", ".mp3", ".ttf", ".otf",
    ".glb", ".gltf", ".bin",
}

BLOCK = [
    ("OS.execute", "起 shell 进程"),
    ("OS.create_process", "拉起外部进程"),
    ("OS.shell_open", "调用系统打开器"),
    ("OS.kill", "杀进程"),
    ("JavaScriptBridge", "注入网页脚本"),
    ("ProjectSettings.save_custom", "改工程设置"),
]

WARN = [
    ("HTTPRequest", "联网"),
    ("HTTPClient", "联网"),
    ("FileAccess.open", "读写文件"),
    ("DirAccess.remove", "删文件"),
    ("ResourceSaver.save", "写资源"),
    ("user://", "写用户目录"),
]

SOFT_BYTES = 5 * 1024 * 1024
HARD_BYTES = 2 * 1024 * 1024 * 1024
MAX_FILES = 2000
REQUIRED = ["id", "name", "version", "author", "summary"]
LENIENT_KEYS = ("author", "summary")

LENIENT_META = False


class Report:
    def __init__(self):
        self.errors = 0
        self.warns = 0

    def error(self, where, msg):
        self.errors += 1
        print("::error file=%s::%s" % (where, msg))
        print("[ERROR] %s: %s" % (where, msg))

    def warn(self, where, msg):
        self.warns += 1
        print("::warning file=%s::%s" % (where, msg))
        print("[warn] %s: %s" % (where, msg))

    def ok(self, msg):
        print("[ OK ] " + msg)


def check_manifest(mod_dir, rep):
    man_path = mod_dir / "manifest.json"
    if not man_path.is_file():
        rep.error(man_path.as_posix(), "缺 manifest.json")
        return None
    try:
        man = json.loads(man_path.read_text(encoding="utf-8"))
    except Exception as exc:
        rep.error(man_path.as_posix(), "manifest.json 不是合法 JSON：%s" % exc)
        return None
    if not isinstance(man, dict):
        rep.error(man_path.as_posix(), "manifest.json 顶层必须是对象")
        return None

    for key in REQUIRED:
        if str(man.get(key, "")).strip():
            continue
        if LENIENT_META and key in LENIENT_KEYS:
            rep.warn(man_path.as_posix(),
                     "缺 %s（拖拽上传允许先空着，合并后请补上）" % key)
            continue
        rep.error(man_path.as_posix(), "缺必填字段 %s" % key)

    mod_id = str(man.get("id", "")).strip()
    if mod_id and not ID_OK.match(mod_id):
        rep.error(man_path.as_posix(), "id 只能小写字母开头、含小写字母/数字/下划线，2~40 位：%s" % mod_id)
    if mod_id and mod_id != mod_dir.name:
        rep.error(man_path.as_posix(), "id=%s 与目录名 %s 不一致" % (mod_id, mod_dir.name))

    ver = str(man.get("version", "")).strip()
    if ver and not SEMVER.match(ver):
        rep.error(man_path.as_posix(), "version 要写成 x.y.z：%s" % ver)

    api = man.get("api_level")
    if api is None:
        rep.error(man_path.as_posix(), "缺 api_level（当前按 1 写）")
    elif str(api) != "1":
        rep.warn(man_path.as_posix(), "api_level=%s 不是当前支持的 1" % api)

    entry = str(man.get("entry", "")).strip()
    if entry and not (mod_dir / entry).is_file():
        rep.error(man_path.as_posix(), "entry 指向的文件不存在：%s" % entry)

    tags = man.get("tags")
    if tags is not None and not isinstance(tags, list):
        rep.error(man_path.as_posix(), "tags 要写成数组")

    return man


def check_files(mod_dir, rep):
    total = 0
    count = 0
    for f in sorted(mod_dir.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(mod_dir).as_posix()
        if any(part.startswith(".") for part in rel.split("/")):
            rep.warn(rel, "隐藏文件/目录会被丢弃，不参与打包")
            continue
        count += 1
        total += f.stat().st_size
        if f.suffix.lower() not in ALLOWED_SUFFIX:
            rep.warn(rel, "后缀 %s 不在白名单，可能被拒" % f.suffix)
        if f.suffix == ".uid":
            rep.warn(rel, "Godot 的 .uid 文件不用提交，CI 会跳过")
        if rel.startswith("/") or ".." in rel.split("/"):
            rep.error(rel, "路径不能是绝对路径或包含 ..")

    if count > MAX_FILES:
        rep.error(mod_dir.as_posix(), "文件数 %d 超过上限 %d" % (count, MAX_FILES))
    if total > HARD_BYTES:
        rep.error(mod_dir.as_posix(), "体积 %.2f GB 超过 Release 单文件 2 GB 上限，需要手工分卷" % (total / 1073741824.0))
    elif total > SOFT_BYTES:
        rep.warn(mod_dir.as_posix(), "体积 %.1f MB 超过 5 MB，打包后会自动改走 GitHub Release 分发（不影响合并）" % (total / 1048576.0))
    rep.ok("%s 共 %d 个文件，%.1f KB" % (mod_dir.name, count, total / 1024.0))


def scan_code(mod_dir, rep):
    hits = 0
    for f in sorted(mod_dir.rglob("*.gd")):
        rel = f.relative_to(mod_dir).as_posix()
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            continue
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            for token, why in BLOCK:
                if token in stripped:
                    rep.error("%s:%d" % (rel, i), "用了 %s（%s），不允许上架" % (token, why))
                    hits += 1
            for token, why in WARN:
                if token in stripped:
                    rep.warn("%s:%d" % (rel, i), "用到 %s（%s），审核会重点看" % (token, why))
                    hits += 1
    if hits == 0:
        rep.ok("%s 代码扫描无命中" % mod_dir.name)


def main(argv):
    global LENIENT_META
    LENIENT_META = "--lenient-meta" in argv
    plain = [a for a in argv[1:] if not a.startswith("--")]
    root = Path(plain[0]) if plain else Path("mods_src")
    if LENIENT_META:
        print("[info] 宽松模式：author / summary 可为空")
    if not root.is_dir():
        print("没有 %s 目录，跳过" % root)
        return 0

    rep = Report()
    dirs = [p for p in sorted(root.iterdir()) if p.is_dir()]
    if not dirs:
        print("mods_src 下没有模组目录")
        return 0

    for mod_dir in dirs:
        print("--- %s ---" % mod_dir.name)
        man = check_manifest(mod_dir, rep)
        if man is not None:
            check_files(mod_dir, rep)
            scan_code(mod_dir, rep)

    print("\n合计：%d 个错误，%d 个提示" % (rep.errors, rep.warns))
    if rep.errors:
        print("SUBMISSION_OK=0")
        return 1
    print("SUBMISSION_OK=1")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
