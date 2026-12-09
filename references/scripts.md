# 脚本索引（19 个，按流水线顺序）

所有脚本在 `scripts/` 下，命令中的 `SCRIPTS` 指本技能 scripts 目录。默认 Python 环境可能缺依赖，先跑依赖自检（见 SKILL.md）。

## 创作后期

| 脚本 | 用途 | 关键参数 |
|---|---|---|
| `normalize.py` | 裁白边、主体等大、统一画布 | `--dir --out --size --bg white/transparent --whiten-bg` |
| `compose_text.py` | 叠注脚字，白边深字，字位错落；透明底原图加字后仍是透明底 | `--dir --lines --out --layout auto/overlay/band --pos --vertical --plate` |
| `compose_gif.py` | 给 GIF 逐帧叠字 / mp4 转 GIF / pingpong 循环 | `--gif/--video --text/--lines --out --fps --pingpong --max-kb` |
| `contact_sheet.py` | 拼预览图 | `--dir --out --cols --cell --label` |

## 抠图与规格化

| 脚本 | 用途 | 关键参数 |
|---|---|---|
| `matting_local.py` | 纯色底+深色描边图抠透明（主体抠空时退出码 2） | `src dst --thr --edge-hi --clean-min`（依赖 numpy/scipy） |
| `finalize.py` | 填洞→透明底→contain 216→贴 240 画布 | `src name --final-dir --target`（依赖 numpy/scipy） |
| `local_key.py` | 假透明棋盘格/白底抠图+修水印+头部裁切 | `--in --out --patch-watermark --wm-box --head-crop --square-pad`（依赖 Pillow） |
| `validate_assets.py` | 规格/一致性/重复检测，出 Markdown 报告 | `--root --final-dir --spec --mapping --report`（依赖 numpy/scipy） |

## 动态 GIF

| 脚本 | 用途 | 关键参数 |
|---|---|---|
| `build_crop.py` | 视频底部裁条去水印+压 GIF（策略 A，主用） | `--force --strip --probe --crop --target`（cwd=项目目录；依赖 ffmpeg） |
| `split_gif.py` | 整段视频拆多表情，帧差分+关键帧置首 | `--parts --cut --only --target`（依赖 ffmpeg） |
| `verify_all.py` | 客观核验一批 GIF（尺寸一致/循环/动效/体积），不达标退出码 1 | `--dir --size --target --colored-bg --text-band`（默认 500KB） |
| `remove_watermark_yuanbao.py` | 生成图水印角标（蓝通道检测+TELEA），可顺带缩放 | `输入.png [输出.png] [宽 高] --roi X Y --thresh`（依赖 cv2/numpy） |
| `remove_watermark_patch.py` | 纹理镜像贴回+羽化去角标（纯 PIL 兜底） | `src dst --wm-w --wm-h --margin-r --margin-b --feather` |

## 上架素材

| 脚本 | 用途 | 关键参数 |
|---|---|---|
| `build_pack_assets.py` | 横幅/封面/图标三图 | `frames_dir out_dir [PACK_NAME]` |
| `build_reward_assets.py` | 赞赏引导图+致谢图 | `frames_dir out_dir [PACK_NAME] [GUIDE] [THANKS]` |
| `process_frame.py` | 假透明动作帧去底 | `raw.png out_t.png` |
| `build_album.py` | manifest 驱动归一化+中文文件名整理 | `--raw-dir --out-dir --manifest --count --patch-watermark` |

## 投稿与校验

| 脚本 | 用途 | 关键参数 |
|---|---|---|
| `make_stickers.py` | 素材→完整投稿包（submit/+文案+预览页+zip） | `--image/--frames --layout --output --pack --transparent --remove-bg --cover-image` |
| `check_pack.py` | 合规校验，FAIL 数作退出码 | `输出目录` |

## 两个去水印脚本怎么选

- `remove_watermark_yuanbao.py`：效果强，但需 cv2。
- `remove_watermark_patch.py`：纯 PIL，缺 cv2 时兜底。

## 去水印的位置都要先看一眼

这几个脚本默认都按「水印在右下角、贴边」处理，默认值来自当初那批生成图。换一个生图工具后水印的位置和大小常会变：位置不对时不会报错，只会去不掉或者把主体抹掉一块。所以第一次用先打开原图看水印在哪，再按需要传参：

| 脚本 | 位置或大小不对时传什么 |
|---|---|
| `local_key.py` | `--wm-box x0,y0,x1,y1`（相对位置，0~1） |
| `remove_watermark_yuanbao.py` | `--roi <左边界比例> <上边界比例>`，如左下角 `--roi 0 0.82` |
| `remove_watermark_patch.py` | `--wm-w --wm-h`（大小）、`--margin-r --margin-b`（离右、下边缘的距离） |
| `build_crop.py` | 先跑 `--probe` 导出带刻度的对照图，量出水印条高度后用 `--strip <高度>` |

处理完在深色底上放大看一眼修复处，再往下走。
