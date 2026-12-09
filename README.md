# WeStickerKit · 微信表情包套件

> 从一句话、一张照片或一个原创角色，到可以直接上传微信表情开放平台的完整投稿包。

![示例成品](docs/preview.png)

*示例成品：AI 生成的原创角色，由本套件脚本完成尺寸统一、配字和拼图（8 张，240×240，白底）。单张图见 [`docs/sample/`](docs/sample)。*

WeStickerKit 是一个把微信表情包全流程收进一个工具的技能包：需求梳理 → 角色锚定 → 表情主图（静态 / 动态 GIF）→ 上架五类素材与全套文案 → 规格查重校验 → 投稿包交付。它既能作为 AI Agent 的技能加载使用，也可以单独调用里面的 Python 脚本完成某一步。

## 功能

- **完整创作**：从照片 / 立绘 / 一句描述出发，统一角色与画风，产出 8~24 张风格一致的表情。
- **动态 GIF**：视频裁条去水印、一段视频拆多表情、关键帧置首、调色板压缩与体积自适应。
- **本地抠图**：纯 Pillow / scipy 的透明底处理，不依赖在线服务。
- **上架素材**：横幅、封面、图标、赞赏引导图、赞赏致谢图，以及名称 / 介绍 / 版权 / 含义词全套文案。
- **合规校验**：按微信官方规范核对尺寸、体积、帧数、透明底、字数、违禁词与含义词重复，动态包额外做感知哈希查重。
- **投稿包**：按微信字段中文命名整理 `submit/`，附深色预览页与交付 zip。

## 快速开始

### 作为技能安装

一行安装（Claude Code、Codex、Cursor 等通用）：

```bash
npx skills add HHXIP/westickerkit
```

或者手动安装：把整个 `WeStickerKit` 目录放到你的 Agent 技能目录（例如 `~/.workbuddy/skills/westickerkit/`），Agent 会在你说"做表情包 / 动态表情 / 上架素材 / 检查表情是否合规"时自动加载 `SKILL.md`，按里面的五阶段流程执行。

### 作为脚本库使用

先装依赖：

```bash
pip install pillow numpy scipy opencv-python-headless imageio-ffmpeg
```

常用命令（在项目目录运行）：

```bash
# 归一化 16 张主图到 240×240
python scripts/normalize.py

# 叠加注脚字（字位写在 lines.json）
python scripts/compose_text.py

# 拼预览图，人眼复核
python scripts/contact_sheet.py

# 动态 GIF 拆条 + 关键帧置首
python scripts/split_gif.py --parts=1 --target=500 --only=<视频名>

# 动态包投稿校验，FAIL 数即退出码
python scripts/check_pack.py ./pack

# 静态包校验
python scripts/validate_assets.py --root ./上架素材 --final-dir ./终稿
```

每个脚本的完整参数见 [`references/scripts.md`](references/scripts.md)。

## 目录结构

```
WeStickerKit/
├── SKILL.md                 技能入口：路线选择、五阶段流程、三道闸、铁律
├── references/
│   ├── spec.md              权威规格、审核红线、驳回原因、提交清单
│   ├── creation.md          创作方法论：四问、三闸、词库、风格、构图、字位
│   ├── pipeline.md          输入分支、静态抠图、动态 GIF、上架、投稿、目录约定
│   └── scripts.md           19 个脚本的用途与参数
├── scripts/                 19 个可执行脚本
└── docs/                    示例成品图（技能运行不需要）
```

## 规格口径

网上关于微信表情包规格的说法互相矛盾（主图 100KB 还是 500KB、横幅 80KB 还是 500KB）。本套件统一按微信官方《制作规范》：

| 素材 | 尺寸 | 体积 | 要点 |
|---|---|---|---|
| 表情主图 | 240×240，8~24 张 | ≤500KB | 一套统一动态或静态 |
| 详情页横幅 | 750×400 | ≤500KB | 绝对无字、非白底 |
| 表情封面 | 240×240 PNG | ≤500KB | 真透明 |
| 聊天面板图标 | 50×50 PNG | ≤100KB | 真透明 |
| 赞赏引导图 | 750×560 | ≤500KB | 非白底 |
| 赞赏致谢图 | 750×750 | ≤500KB | 非白底 |

完整口径与审核红线见 [`references/spec.md`](references/spec.md)。提交前请以微信表情开放平台后台当前数值为准。

## 边界

本工具只处理你有权使用的素材：原创角色、自家宠物、本人或已获同意的成年人（须明显卡通化）、客户确认授权的素材。明星、影视动漫游戏角色、网络二创、他人画作、未成年人肖像一律不做。

工具不承诺过审与收入，不代注册、不代登录、不代提交——最终提交由你本人在微信表情开放平台完成。

## 许可

MIT © HHXIP。详见 [LICENSE](LICENSE)。
