# defilade-mods

Defilade 的模组订阅索引。客户端（游戏内 Mod Hub）从这里拉 `index.json`，下载、校验、安装全在游戏里完成。

## 分支结构

| 路径 | 作用 |
| --- | --- |
| `index.json` | 索引本体，客户端依次试 `fastly.jsdelivr.net` → `gcore.jsdelivr.net` → `cdn.jsdelivr.net` → `raw.githubusercontent.com` |
| `packs/*.zip` | 模组包（CI 打包，二进制直出，支持普通下载与 Range 续传） |
| `packs/*.zip.b64` | 早期内联小包，索引条目带 `"encoding": "base64"`，客户端解两层再验哈希 |
| `mods_src/<id>/` | 模组源码，改这里触发 CI 打包 |
| `blocklist.json` | 被下架的模组（id / 原因 / 时间），构建时自动从索引剔除 |
| `tools/build_index.py` | 打包与索引生成（确定性打包，同源码永远同哈希） |
| `tools/check_submission.py` | 投稿校验（PR 阶段跑） |
| `tools/takedown.py` | 下架 / 解封 |
| `tools/handle_report.py` | 解析举报 Issue |
| `.github/workflows/mods.yml` | 打包发布：`mods_src/**` 有改动 → 打包 → 重写索引 → 提交 → 刷缓存 |
| `.github/workflows/pr-check.yml` | 投稿校验（PR） |
| `.github/workflows/report-check.yml` | 举报自动核对与回复 |
| `.github/workflows/takedown.yml` | 手动一键下架 / 解封 |

## 发一个新版本

1. 改 `mods_src/<id>/manifest.json` 的 `version`，改代码。
2. 提交到 `registry` 分支，剩下的交给 CI。
3. CI 产出 `packs/<id>-<version>.zip`，算 sha256 写进 `index.json`，并提交回来。
4. 客户端下次刷新索引就能看到更新。

打包是确定性的：固定时间戳、固定顺序、`.uid` 之类编辑器副产物不入包，同一份源码重复打包哈希不变。

## 包内结构

zip 根目录直接放 `manifest.json`、`main.gd` 等，不要套一层 `<id>/`。CI 会自动追加一份 `filelist.json`（`{相对路径: sha256}`），客户端解压后逐文件核对。

## 客户端校验

| 层 | 字段 | 缺了会怎样 |
| --- | --- | --- |
| 索引 | `registry.txt` 里可选的 sha256 锁定 | 不匹配则换下一个源 |
| 包 | `versions[].sha256`（必填） | 空即 `E_HASH_MISSING` 拒装 |
| 文件 | 包内 `filelist.json` | 不一致即 `E_HASH:文件名` 拒装 |

不做签名：Godot 4.7 的 `CryptoKey` 只吃私钥 PEM，公钥验签走不通，完整性靠 sha256 三层。

## 投稿与举报

- 投稿：Issue「投稿一个模组」登记 + PR 放 `mods_src/<id>/`，细节见 `CONTRIBUTING.md`。
- 举报：Issue「举报模组」，机器人自动核对并回复；确认违规后由 `takedown` 工作流下架。

## 换个源

游戏内「模组 → 设置 → 镜像源」填一行地址即可，比如 `https://fastly.jsdelivr.net/gh/2089485250/defilade-mods@registry`，保存后立即刷新；也可以在地址后跟一个 64 位 sha256 锁定索引内容。

## 已知限制

- 正式大包（> 20 MB）不要走 jsDelivr，需要 Release asset；当前二进制提交只适合小包。
- 索引改版后 jsDelivr 最长 12 小时可能给旧内容，CI 里已自动调 `purge.jsdelivr.net` 刷新。
