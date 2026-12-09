---
name: westickerkit
version: 1.0.0
description: 微信表情包任务的默认唯一入口。当用户说做表情包、给猫狗/照片/角色做表情、把现成图上传表情开放平台、给角色配几句聊天用的话、做会动的聊天表情、补齐上架素材、检查表情是否合规、生成投稿包或上架文案、问表情规格（体积/透明底/含义词）时使用。一站式覆盖：照片/立绘/描述/现成表情图 → 风格统一表情主图（静态或动态 GIF）→ 横幅/封面/图标/赞赏图与全套文案 → 规格查重校验 → 可直接上传投稿包。
---

# WeStickerKit · 微信表情包套件

从创意到上架的一条完整流水线。本技能是**唯一入口**——从需求到投稿包全程在这里完成，一个工具走到底。

## 先选路线（不要跳）

根据用户手上素材与目的，选一条分支：

| 情况 | 路线 | 详细流程 |
|---|---|---|
| 一张照片/描述，要做出一整套 | **完整创作** | 走下方五阶段 + 三道闸 |
| 已有立绘，要批量动态 GIF | 从模式 A 起步 | `references/pipeline.md` |
| 已有静态表情图/整段视频 | 模式 B / C | `references/pipeline.md` |
| 已有现成 GIF/PNG/宫格图，只要投稿包 | **模式 D**（跳过创作） | `references/pipeline.md` |
| 只问规格/含义词/能不能过审 | 直接查 `references/spec.md` | — |

**权利闸门先于一切**：只处理原创角色 / 自家宠物 / 本人或已获同意的成年人（须明显卡通化）/ 客户确认有权使用的素材。明星、影视动漫游戏角色、网络二创、他人画作、未成年人肖像一律不做。详见 `references/spec.md` 第 4 节。

## 依赖自检（开工第一步）

脚本需要 Pillow，部分需要 numpy/scipy，动态版需要 ffmpeg，去水印需 cv2。先探一次：

```bash
python -c "import PIL; print('Pillow', PIL.__version__)"
python -c "import numpy, scipy; print('numpy/scipy OK')"
python -c "import cv2; print('cv2 OK')"
```

缺依赖时建受管 venv 再装：

```bash
python -m pip install pillow numpy scipy opencv-python-headless imageio-ffmpeg
```

默认 pip 源拉不到包时，加 `--index-url https://pypi.org/simple` 改用官方源；本机开了代理再加 `--proxy <代理地址>`。（`imageio-ffmpeg` 会自带 ffmpeg 二进制，省去单独安装。）

依赖对应范围：静态版只需 Pillow；抠图/规格化/校验需 numpy+scipy；cv2 只给 `remove_watermark_yuanbao.py` 用（缺了就用纯 PIL 的 `remove_watermark_patch.py` 兜底）；动态版必须有 ffmpeg。

脚本逐项参数见 `references/scripts.md`（19 个，按流水线排序）。

## 完整创作五阶段

### 阶段 1 · 定需求（闸一：清单）

四问一次问完：用途 / 角色是谁 / 什么味儿 / 发给谁。用途决定词库与措辞分级，必须最先定。
闸一的回答里要有一句权利确认：点明素材属于哪一类（原创 / 自家宠物 / 本人或已获同意的成年人 / 客户已授权），并请用户确认有权使用。
然后按 16 功能槽产出措辞，逐条念给用户挑错（允许换 3 张）。词由系统联网检索真词+自己创作，不问用户要。
同时定 16 张字位（错落、同位置≤3 张、≥4 张竖排）。

→ 打开 `references/creation.md` 第一、二节

### 阶段 2 · 定形象（闸二：锚点）

按用途挑 4~6 个候选风格，同一角色只换风格段出小样，拼图让用户看图选。
选中的那张同时定角色长相与画法；把锚定段逐字抄下来，后面全程复用，一个字不改。

→ `references/creation.md` 第三节

### 阶段 3 · 出主图（闸三：样片）

先出 4 张样片覆盖四种难度（纯情绪/夸张动作/带道具/长注脚）与四种构图，拼图给用户看，合格算进正式套。
剩下 N-4 张沿用同一锚定段，换动作换构图式。至少 4 种构图式、同式≤5 张，留 3~4 张极简。
锁死角色与风格，放开视角与占比。

出图后用 `scripts/normalize.py` → `scripts/compose_text.py` → `scripts/contact_sheet.py` 后期，预览缩到 400px 看。

若贴字自动顺移后同一角落超过 3 张：回到 `lines.json` 把冲突那张指定到留白 ≥25% 的角，重跑 `compose_text.py` 再拼图；不要带着违规字位往下走。

→ `references/creation.md` 第四、五节

### 阶段 4 · 上架素材 + 文案

GIF 成品核验通过后**不要停**，主动补齐上架五类图与全套文案才算可提交。
5 类图统一以标准立绘为参考锁造型；横幅绝对无字、封面与图标真透明。
每个表情配一个 ≤4 字、互不重复、无标点的含义词，先列全套清单再回填。

→ `references/pipeline.md`「上架素材」+ `references/spec.md` 第 1、3 节

### 阶段 5 · 校验 + 交付（先判静态/动态，别走错分支）

- **动态 GIF 包**：`python scripts/check_pack.py ./pack`，FAIL 必须清零（退出码=FAIL 数）。
- **静态 PNG 包**：`check_pack.py` 只查 ≥2 帧 GIF，对静态包会把每张判 FAIL，**不要用它**；改跑 `python scripts/validate_assets.py --root ./上架素材 --final-dir ./终稿`。
- **如果 check_pack 对静态包报大量 FAIL，或你想改写 check_pack / 把 PNG 转成 2 帧 GIF 凑数 → 停，这是走错分支，改跑 validate_assets.py。**
- **validate_assets.py 中途报错退出**（未预期的异常）→ 不改脚本：先把已查出的问题记 FAIL，再针对报错的那批文件单独补查其余项；没查到的项如实写「未查」，不写成通过。

清零后按 `references/spec.md` 第 6 节逐项人眼复核，整理 `submit/` 投稿包 + 上架文案 + 交付 zip。
提醒用户提交前在平台后台核对当前规格。

→ `references/pipeline.md`「整理与投稿」

## 动态版默认进入

静态交付后直接接动态版，主动说"我接着做会动的"，不等用户想起。挑 4~6 张高频槽，不要 N 张全动；先做 1 张试水验完整链路再铺开，报成本再动手。写实/水墨风格先试 1 张决定铺几张。

试水这张必须自检**帧数 ≥2 且体积 ≤500KB**：缩放后若被 240px 钳回导致只剩 1 帧，改位移/帧尺寸参数重做，不要进入批量。

动态技术（裁条去水印、一段视频拆多表情、关键帧置首、体积自适应、21 条踩坑）见 `references/pipeline.md`「动态路线」。

## 五条铁律

1. **一道闸不过不往下走**，用户催也停在当前步。
2. **规格只认 `references/spec.md`**——网上流传的互相矛盾的口径（主图 100KB vs 500KB、横幅 80KB vs 500KB）已在其中按微信官方规范裁决，不要凭旧印象。
3. **生成一律串行不并行**——并行撞名会静默丢图。
4. **AI 不出字**：注脚、拟声词全走后期脚本；字可以压身子不许压脸。
5. **不承诺过审与收入**：过审由微信决定；不代注册、不代提交、不自动导入微信。

## 资源

- `references/spec.md` — 权威规格、审核红线、驳回原因、提交清单（生成与核验必读）
- `references/creation.md` — 创作方法论：四问、三闸、词库、风格、构图八式、字位、视觉能量
- `references/pipeline.md` — 三/四输入分支、静态抠图、动态 GIF、上架、投稿、目录约定
- `references/scripts.md` — 19 个脚本的用途与参数
- `scripts/` — 19 个可执行脚本，命令中的 `SCRIPTS` 指此目录
