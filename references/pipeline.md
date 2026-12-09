# 生产管线：三种输入 → 成品 → 上架 → 交付

本文件给出完整执行路径。根据手上素材选分支，不要凭空假设；缺关键输入时先向用户要。

## 输入三分支

- **模式 A · 有角色立绘/参考图**（推荐起点）
  路径：立绘 → 底图 → 视频 → 裁 GIF → 上架图 → 文案
  随手照片/非标准图先用图生图做成标准白底立绘再继续。
- **模式 B · 已有静态表情图**
  路径：预白边 → 视频 → 裁条 GIF → 上架图 → 文案
- **模式 C · 已有整段视频（含多个表情）**
  路径：帧差分拆多 GIF + 关键帧置首 → 上架图 → 文案
- **模式 D · 已有现成 GIF/PNG 或宫格拼图**（不做 AI 创作，只打包投稿）
  路径：切图/透明转换 → 生成 5 类素材 → 文案 → check_pack 校验 → 交付

## 静态路线：抠透明底 + 规格化

适合扁平矢量 Q 版（纯色背景 + 完整深色描边）。

```bash
# 1. 定基准（整套只做一次）：体型比例、瞳色配方 RGB、描边粗细写进文档
# 2. 出图：每条改动只改一处，其余"必须完全保持不变"逐个列出
#    换姿态用低参考强度，局部改动用中强度；高强度会留淡鬼影
#    底图必须从"目标姿态/表情/瞳色已正确"的成图里挑
# 3. 本地抠图（零成本、可复现）
python scripts/matting_local.py 输入.png 输出透明.png
# 4. 后处理：质检→填洞→全尺寸透明底→contain 到 216→居中贴 240 画布
python scripts/finalize.py 输出透明.png "角色_无语" --final-dir ./终稿
# 5. 提审自检：规格/一致性/重复检测
python scripts/validate_assets.py --root ./上架素材 --final-dir ./终稿
```

填洞分两类：眼白/高光要填回；被两条描边夹住的"背景凹角"是背景，必须还原透明。
视觉复核必须在**深色底上放大**做，白底看不出半透明缝和色差。
改任何一张终稿都要走固定替换链条，不能只改终稿不改过程稿。

**假透明棋盘格**：生图工具传 `background=transparent` 常返回 RGB 无 alpha，甚至把棋盘格画进像素。对策：

```bash
python scripts/local_key.py --in s.png --out s_key.png --patch-watermark --square-pad 1.05
# 图标：抠透明 + 只保留主体上部 60%
python scripts/local_key.py --in ref.png --out icon.png --patch-watermark --head-crop 0.6 --square-pad 1.02
```

抠完检查 `getchannel("A").getextrema()[0] == 0` 确认真透明。白底线条角色用 floodfill 从四边 16 点填充；若肢体围成封闭区，须在该区中心补种子。

## 动态路线：视频 → GIF

```bash
# 视频生成提示词必须含：角色居中+四周留边+右下角15%留空+仅微动
# 裁条法去水印（底部整条裁掉，人物完整，禁止居中裁切切头顶）
python scripts/build_crop.py                 # 增量
python scripts/build_crop.py --force         # 全部重做
python scripts/build_crop.py --target 100    # 主动压到 100KB（非平台要求，官方上限 500KB）

# 已有整段视频 → 拆多表情
python scripts/split_gif.py                  # 帧差分找切换点，每段拆 2
python scripts/split_gif.py --cut 2.2,3.5    # 手动指定切换点
python scripts/split_gif.py --only 022,024   # 只重做指定视频

# 客观核验
python scripts/verify_all.py
```

**三条关键判据**：
1. 切换点不在 2.5s 中点，实测落在 2.0~2.9s。逐帧差分找最大突变峰定位，刀口必须 0.1s 精度（0.4s 网格会串味）。宁早勿晚。
2. 首帧必须是关键定格帧。从片段头直接压会让首帧是入场帧，缩略图不合格。
3. 体积自适应：3 秒优先，从高画质档位往下探能在预算内装下的最高画质。PIL 直存 GIF 会爆体积（不做帧间差分），必须走 ffmpeg palettegen/paletteuse。

**两条铁律**：串行不并行（并行撞名会静默丢图）；不要用 os.remove 成品（触发删除钩子中断脚本），一律 ffmpeg -y 覆盖或 os.replace。

## 上架素材

优先用生成图（以标准立绘为 `image1` 参考，`input_fidelity=high` 锁造型），5 类图共用同一风格锚，姿态可各不同但造型锁死。规格见 spec.md。

- 横幅 750×400：生 1024×546 → 缩；**绝对无文字**；生 1536×1024 再裁更安全
- 封面 240×240：真透明 PNG；生 1024×1024 → 缩；禁只用头部
- 图标 50×50：真透明 PNG；头部正面特写；可直接用无遮挡表情帧裁头部
- 赞赏引导 750×560 / 致谢 750×750：风格与表情一致，不出现无关内容
- 生图右下角角标用去水印脚本抹掉

本地拼版兜底：

```bash
python scripts/build_pack_assets.py <frames_dir> <out_dir> "专辑名"
python scripts/build_reward_assets.py <frames_dir> <out_dir> "专辑名"
# 动作帧是假透明棋盘格时先去底
python scripts/process_frame.py raw.png out_t.png
```

## 整理与投稿包

```bash
# 按 manifest 归一化为中文文件名标准目录
python scripts/build_album.py --raw-dir ./_raw --out-dir ./专辑 --manifest manifest.json --count 12 --patch-watermark

# 现成素材 → 完整投稿包（submit/ 中文命名 + 上架文案 + 深色预览页 + 交付 zip）
python scripts/make_stickers.py --frames ./gifs --pack pack.json --output ./pack
python scripts/check_pack.py ./pack
```

`check_pack` 的 FAIL 必须清零：数量、尺寸、体积、GIF 帧数/循环、透明底、横幅不透明无字、字数标点、违禁词、含义词重复/超 4 字。WARN 需人工判断：帧差过小、首尾跳帧、感知哈希过近、横幅近白、封面中心残留色底。

## 约定目录

```
项目/
├── 01_立绘/      标准立绘（也是上架图主参考）
├── 02_底图/      N 张表情底图
├── 03_视频/      视频段
├── 06_成品/      N 张 GIF
├── 07_上架图/    横幅/封面/图标/赞赏两图
├── _raw/         生成原图（不进交付）
└── submit/       按微信字段中文命名，上传直接用这层
```

## 交付

1. `submit/` 目录逐项上传；文案照 `上架文案.md` 填
2. 预览页切深色背景查白边、逐张看错别字/变形/跳帧
3. 定制单发 `交付给客户.zip`
4. 提醒用户提交前在平台后台核对当前规格
