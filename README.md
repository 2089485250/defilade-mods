# defilade-mods

Defilade 的模组订阅索引。客户端（游戏内 Mod Hub）从这里拉 `index.json`。

- `index.json`：索引本体，客户端按 `raw.githubusercontent.com` → `cdn.jsdelivr.net` → `main` 分支顺序回退。
- `packs/*.b64`：小包的内联形式（base64）。正式发布建议走 Releases 上传 `.zip`，索引里去掉 `encoding` 字段即可。
- 每个包条目必须带 `sha256`，客户端缺失该字段会直接拒装。

格式见游戏内 Mod Hub 的设计文档。
