# 把 zip 拖到这个目录就能上架

这个目录是给“不想碰仓库结构”的人准备的。

## 三步

1. 打开 https://github.com/2089485250/defilade-mods/upload/registry/upload
2. 把模组 zip 拖进去，提交
3. 等一分钟。Actions 会自动解包、打包、更新索引，然后把这个 zip 删掉

不用改目录结构，不用写 manifest，不用懂分支。

## zip 里要不要放 manifest.json？

都可以。

| zip 内容 | 怎么识别 |
| --- | --- |
| 有 `manifest.json` | 用它里面的 `id` / `version` / `name` / `author` / `summary` / `tags` |
| 没有 | 按文件名推断，例如 `hello_mod-1.2.0.zip` → id `hello_mod`，版本 `1.2.0`；其余字段留空，之后可以再编辑 `mods_src/<id>/manifest.json` |

zip 外面套一层同名文件夹也没关系，会自动剥掉。

## 几条硬规则

- **id**：小写字母开头，只含小写字母、数字、下划线，2–40 个字符（`^[a-z][a-z0-9_]{1,39}$`）
- **版本**：以 `manifest.version` 为准；没有 manifest 时才看文件名
- 同一个 id 再传一次 = 整包替换，旧文件会被清掉（不会残留上一版的脚本）
- 不许出现 `..` 之类的路径穿越条目
- 一次可以传多个 zip

## 想改名字和简介

上传之后去 `mods_src/<id>/manifest.json` 改，改完提交即可，索引会自动重建。

## 想下架

把 `mods_src/<id>/` 里的文件删掉并提交，下次构建就不会再列它。要阻止它被重新上传，再把它加进根目录的 `blocklist.json`。
