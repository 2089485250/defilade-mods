# 投稿指南

不用实名，GitHub 账号就是身份。

## 懒人通道：把 zip 拖进去就行

不想碰目录结构、不想手写 manifest 的走这条。**不用写 `manifest.json`**：没有就按文件名 `<id>-<版本>.zip` 推断（例如 `hello_mod-1.2.0.zip`）。详细规则见 [`upload/README.md`](upload/README.md)。

按你的身份选一种：

**A. 你有仓库写权限（维护者本人）**

1. 打开 <https://github.com/2089485250/defilade-mods/upload/registry/upload>
2. 把模组 zip 拖进去，点 Commit
3. 等一分钟。CI 会自己解包到 `mods_src/<id>/`、打包、更新索引，然后把你传的 zip 删掉

**B. 你是普通玩家（没有写权限）**

1. 点仓库右上角 **Fork**，fork 到自己账号下
2. 在你 fork 的 `upload/` 目录里拖 zip（`…/<你的用户名>/defilade-mods/upload/registry/upload`）
3. 提交时**勾选 “Create a new branch for this commit and start a pull request”**，然后点 Propose changes
4. 打开 Pull request，等 `pr-check` 变绿（约几秒），由维护者合并

两者差别：A 提交即进库、立刻触发打包；B 只做校验（PR 阶段 `author`/`summary` 可以留空，只会记 warning），**合并之后**才真正打包进索引。

安全规则两边一样：id 命名、版本号、`entry` 存在、文件数、高危 API 全是硬拦，放宽的只有“自我介绍”这类字段。

想要完整的审核和留档（推荐公开模组走这条），继续往下看。

## 正式流程：开 Issue 登记 → 提 PR 放源码

CI 会替你算出包和哈希，合并之后玩家就能在游戏里看到。

### 1. 开 Issue 登记

用仓库的「投稿一个模组」表单（Issues → New issue）。填 id、名称、版本、一句话说明、标签。这一步只是登记和留档，真正的内容在 PR 里。

### 2. 提 PR

```text
mods_src/
└── my_mod/
    ├── manifest.json     # 必填
    ├── main.gd           # 入口，manifest.entry 指向它
    └── ...               # 其它脚本、贴图、音频
```

PR 目标分支是 `registry`。目录名必须等于 `manifest.json` 里的 `id`。

`manifest.json` 最小样子：

```json
{
	"id": "my_mod",
	"name": "我的第一个模组",
	"version": "1.0.0",
	"author": "你的名字",
	"summary": "一句话说明，会显示在发现页。",
	"api_level": 1,
	"entry": "main.gd",
	"tags": ["界面"]
}
```

可选字段：`depends: ["other_mod"]`、`conflicts: [...]`、`game_version: ">=0.1.212"`。

**包内不要套一层 `<id>/` 目录**，`mods_src/my_mod/` 下的东西直接就是 zip 根目录。`.uid` 之类的编辑器副产物不用提交，CI 会跳过。

### 多文件模组

模组脚本是运行时从文本编译的，不在 `res://` 里，所以 **`preload("util.gd")` 一定失败**。用注入的 `api` 拿兄弟文件：

```gdscript
extends Node

var api = null          # 必须声明这个属性，loader 才会注入

func _ready() -> void:
	var util = api.instance("util.gd")          # 编译 + new，同一文件只编一次
	var text: String = api.read_text("data/names.txt")
	var raw: PackedByteArray = api.read_bytes("data/blob.bin")
	var tex: ImageTexture = api.texture("icon.png")
	var p: String = api.path("data")            # 模组目录下的真实路径
	api.note("loaded")
```

| 方法 | 作用 |
| --- | --- |
| `api.instance(rel)` | 编译兄弟脚本并 `new()`，返回实例（失败返回 `null`） |
| `api.script(rel)` | 只要 `GDScript`，自己 `new()`；同一路径带缓存 |
| `api.read_text(rel)` | 读文本，读不到返回空串 |
| `api.read_bytes(rel)` | 读二进制 |
| `api.image(rel)` / `api.texture(rel)` | 读贴图（`Image` / `ImageTexture`） |
| `api.path(rel)` | 模组目录下的路径，给需要真路径的 API 用 |
| `api.exists(rel)` | 文件在不在 |
| `api.note(msg)` | 写进 `user://modhub/logs/modhub.log`，带模组 id 前缀 |

三条硬规则：

1. **`api` 必须在脚本里声明**（`var api = null`）。没声明的模组不会报错，但也拿不到 api；实在要用可以 `get_meta("mod_api")`。
2. **路径不能向上跑**。`..`、绝对路径、带盘符的一律返回空串，只能读自己目录里的东西。
3. **返回值是动态类型，用 `:=` 推断会报错**。写 `var text: String = api.read_text(...)`，不要写 `var text := ...`。

脚本值要在 `_ready()` 之后用：loader 在 `new()` 之后、加进场景树之前注入 `api`，所以 `_init()` 里拿不到。

### 3. CI 会检查什么

PR 一开，`.github/workflows/pr-check.yml` 就跑 `tools/check_submission.py`：

| 检查 | 不过会怎样 |
| --- | --- |
| `manifest.json` 合法、必填字段齐全 | 报错，阻拦合并 |
| `id` 与目录名一致、符合命名规则 | 报错 |
| `version` 是 `x.y.z` | 报错 |
| `entry` 指向的文件真的存在 | 报错 |
| 文件数 ≤ 2000，总体积 ≤ 5 MB | 报错（大包要走 Release，见下） |
| 路径里没有 `..`、不是绝对路径 | 报错 |
| 没有高危 API（见下表） | 报错 |
| 联网 / 写文件 / 删文件 | 只提示，人工审 |

**直接拒的高危 API**：`OS.execute`、`OS.create_process`、`OS.shell_open`、`OS.kill`、`JavaScriptBridge`、`ProjectSettings.save_custom`。模组和游戏同权限运行，一个 `OS.execute` 就等于把玩家机器交出去了，没有商量余地。

提交前在本地也能跑同一套检查：

```bash
python tools/check_submission.py mods_src
```

### 4. 合并之后

CI 自动做的事：打包成 `packs/<id>-<version>.zip`（固定时间戳，同一份源码永远同一个哈希）→ 算 sha256 → 追加进 `index.json`（旧版本保留，玩家可回退）→ 提交 → 刷新 jsDelivr 缓存。玩家下次刷新索引就能看到。

### 5. 发新版本

改 `mods_src/<id>/manifest.json` 的 `version`，改代码，再提一个 PR。不要复用旧版本号 —— 同一个版本号重复提交会覆盖旧包，已经装了那个版本的人不会看到更新。

### 6. 大包怎么办

不用你操心：CI 会把超过 `MODHUB_JS_MAX`（默认 20 MB）的包落到 `dist/`，自动建 Release 并上传，索引里的 `url` 直接指 Release asset。

但网页拖拽上传单文件限 25 MB，超过就只能走 PR 放源码（源码本身很小，打包后的包才大）。

### 7. 举报与下架

用「举报模组」表单（Issues → New issue），填模组 id、问题类型、复现步骤。提交后机器人会立刻核对：

| 情况 | 机器人的反应 |
| --- | --- |
| 认不出 id | 回帖要求补 `模组 id`，打 `needs-info` |
| id 不在索引里 | 回帖说明可能已下架或写错，打 `need-context` |
| 找到模组 | 回帖受理详情，打 `triaged`，等人工复核 |

**不会自动下架。** 举报刷多了就下架，这机制就废了。下架是人工确认后跑一次 `takedown` 工作流（Actions → takedown → Run workflow，填 id 和原因），它会：

1. 在 `blocklist.json` 记一条（id / 原因 / 时间）；
2. 把该模组从 `index.json` 里剔除；
3. 提交并刷新 CDN。

下架后新玩家看不到、也装不上；**已经装在机器上的不动**，客户端会显示为已下架，玩家自己卸载。要恢复就再跑一次 takedown 并勾上「解封」。

普通下架（自己不想发了）：把 `mods_src/<id>/` 删掉提交就行，索引会自动剪掉，不用跑工作流。

### 8. 会被下架的情况

- 用了高危 API，或偷偷联网上传玩家数据。
- 打包了别人的作品没说清来源。
- 3 次有效举报，先下架再核对；确认恶意的话账号进灰名单。

举报请开 Issue 并带 `report` 标签，写清模组 id、问题现象、复现步骤。
