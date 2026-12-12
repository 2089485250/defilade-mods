# 投稿指南

不用实名，GitHub 账号就是身份。投稿分两步：**开 Issue 登记** → **提 PR 放源码**。CI 会替你算出包和哈希，合并之后玩家就能在游戏里看到。

## 1. 开 Issue 登记

用仓库的「投稿一个模组」表单（Issues → New issue）。填 id、名称、版本、一句话说明、标签。这一步只是登记和留档，真正的内容在 PR 里。

## 2. 提 PR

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

## 3. CI 会检查什么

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

## 4. 合并之后

CI 自动做的事：打包成 `packs/<id>-<version>.zip`（固定时间戳，同一份源码永远同一个哈希）→ 算 sha256 → 追加进 `index.json`（旧版本保留，玩家可回退）→ 提交 → 刷新 jsDelivr 缓存。玩家下次刷新索引就能看到。

## 5. 发新版本

改 `mods_src/<id>/manifest.json` 的 `version`，改代码，再提一个 PR。不要复用旧版本号 —— 同一个版本号重复提交会覆盖旧包，已经装了那个版本的人不会看到更新。

## 6. 大包怎么办

单个模组超过 5 MB 就别走这条链路了：开 Issue 说明，走 Release 上传 zip，索引里手动加 `url`。jsDelivr 对超过 20 MB 的文件也会拒绝。

## 7. 举报与下架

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

下架后新玩家看不到、也装不上；**已经装在机器上的不动**，客户端会显示为本地模组，玩家自己卸载。要恢复就再跑一次 takedown 并勾上「解封」。

## 8. 会被下架的情况

- 用了高危 API，或偷偷联网上传玩家数据。
- 打包了别人的作品没说清来源。
- 3 次有效举报，先下架再核对；确认恶意的话账号进灰名单。

举报请开 Issue 并带 `report` 标签，写清模组 id、问题现象、复现步骤。
