# ComfyUI 图片工坊 · 暗房 DARKROOM

一套给本地 ComfyUI 配的「图像工坊」：独立 Web/桌面应用（文生图 / 文改图，本地 + 云端双引擎）+ Photoshop 局部重绘插件。
针对 **8GB 显存（RTX 4060 Ti）** 调优，不依赖云端也能跑真实照片级出图。

## 两个入口

| 入口 | 说明 |
|---|---|
| **图片工坊（Studio）** | 暗房主题界面，文生图 / 文改图，本地 SDXL / SD1.5 与云端 Qwen · Z-Image 可选，中文提示词自动译英文 |
| **PS 插件（WorkBuddy.jsx）** | Photoshop 框选 → 脚本 → 结果自动成为新图层；选区外像素级不变 |

## 目录

```
studio/
  server.py            # aiohttp 服务（8199）：生成 / 结果 / 翻译 / 上传 / 云端代理
  index.html           # 暗房 DARKROOM 界面（单文件，无外部依赖）
  app_launcher.pyw     # 桌面客户端：无边框原生窗口 + 自定义标题栏三键 + 托盘 + 单实例，隐藏拉起服务
  make_shortcut.py     # 生成桌面快捷方式（pythonw + 图标）
  app.ico              # 应用图标
  使用说明.txt          # 用户说明
bridge/bridge.py       # PS 文件桥接 + 选区 patch 裁剪 + 贴回合成
photoshop/WorkBuddy.psx.jsx  # PS ExtendScript 入口
scripts/               # ComfyUI 启动脚本（含 bridge 延迟启动）
docs/ComfyUI 使用说明.txt
prompt.txt             # PS 插件提示词（脚本读取）
```

## 图片工坊 · 功能

- **文生图**：本地 CheckpointLoader → KSampler，或云端 `Tongyi-MAI/Z-Image-Turbo`（约 10 秒）/ `Qwen/Qwen-Image`
- **文改图**：本地上传 → img2img（重绘强度默认 0.35，>0.5 会重画五官并提示）；云端 `Qwen/Qwen-Image-Edit-2509` 指令式改图（保留主体、只改指定内容）
- **中 → 英提示词翻译**：`POST /api/translate`，MyMemory 免费接口为主，失败降级内置词典（180+ 词条）；本地引擎生成时自动翻译并回填
- **云端引擎**：ModelScope 推理 API，token 读 `F:/PS2026 and ComfyUI/modelscope_token.txt`（每行一个，`#` 开头为注释）
- **大图兼容**：云端提交前自动压成 ≤4.3MB JPEG（长边 1536），本地照片按最长边 1024/768 推理
- **界面**：暗房主题（近黑 `#0A0A0B` + 保险灯橙红 `#FF4A1F` + 暖纸白 `#F2EEE6`），颗粒、自绘光标、显影动画、底片条历史、滚动字幕；对比度全项 ≥ 4.5:1（最低 5.04:1）

### 启动

1. 跑一次 `studio/make_shortcut.py` 创建桌面「图片工坊」快捷方式（或直接双击 `studio/app_launcher.pyw` 的快捷方式）
2. 双击桌面「图片工坊」：后台静默启动 Studio(8199) 与 ComfyUI(8188)，Edge 应用模式弹出一个独立窗口（无标签页 / 地址栏）
3. ComfyUI 首次加载 1~2 分钟，页面状态 5 秒轮询自动变为「运行中」

也可手动：`python studio/server.py` → 浏览器打开 `http://127.0.0.1:8199`

## PS 插件 · 技术方案

**SDXL Inpaint（9 通道）** — 这是关键：

```
UNETLoader(SDXL inpaint UNet)
  + CheckpointLoaderSimple(SDXL base → CLIP + VAE)
  + InpaintModelConditioning(9 通道)   ← 不能用 VAEEncodeForInpaint
  + KSampler(dpmpp_2m / karras, cfg 7, denoise 0.9, 28 步)
```

踩坑记录（均在 8GB 卡实测）：

| 方案 | 结果 |
|---|---|
| SD1.5 + majicMIX | 效果差，达不到可用水平 |
| SDXL base + `VAEEncodeForInpaint`（4 通道） | 生成纯色块 |
| SDXL inpaint + `VAEEncodeForInpaint` | 仍是纯色块 |
| **SDXL inpaint + `InpaintModelConditioning`（9 通道）** | ✅ 正常 |
| BrushNet (SD1.5) | 能出内容，但大选区不自然 |
| FLUX.1 Fill Q4 (6.5GB) | 8GB 显存跑不动（采样卡死） |

patch 尺寸铁律：**patch ≥ 选区 1.8 倍**，否则选区被截断出现硬边方块。

```
Photoshop (JSX) ──导出原图+蒙版→ inbox/
        ▼
bridge.py 裁剪选区周围 patch（≥1.8×）→ ComfyUI (8188) SDXL Inpaint 9 通道
        ▼
bridge.py 羽化蒙版贴回原尺寸 + 亮度匹配 → outbox/ → PS 粘贴为新图层
```

提示词写「这里应该是什么」，不是「去掉什么」：

```
✗ remove pole                   → 模型自由发挥
✓ clear blue sky, soft clouds   → 正确
```

## 部署

模型（仓库不含）：

- `models/checkpoints/sd_xl_base_1.0.safetensors` (6.6GB) + 写实/动漫 SD1.5
- `models/diffusion_models/sdxl_inpaint_unet_fp16.safetensors` (4.9GB)
- ModelScope：`AI-ModelScope/stable-diffusion-xl-1.0-inpainting-0.1`、`AI-ModelScope/stable-diffusion-xl-base-1.0`

PS 脚本安装（PS 2026 不扫描用户 Scripts 目录）：

```
C:\Program Files\Adobe\Adobe Photoshop 2026\Presets\Scripts\WorkBuddy.jsx
```

JSX 只能以 `#target photoshop` 开头，**不能写 `# -*- coding -*-`**（ExtendScript 会报语法错误）。
`bridge.py` 顶部与 JSX 里的路径改成你的实际路径。

## 已知限制

- 本地文改图是整图重绘：改背景/换物体请用云端 Qwen-Image-Edit；照片微调用 0.2~0.45（默认 0.35）
- 云端接口单图 ≤ 5MB，已自动压缩；输出长边 1536 左右，要原图尺寸请走本地 PS 插件
- 云端额度有限，批量出图仍建议本地
- PS 插件一次处理一个区域；选区 > 原图 30% 时上下文不足，建议拆分

## 版本

- **v1.2.0** — Liquid Glass 暗夜版：高饱和流动景深壁纸（极光 + 指针环境光）、真半透明暗玻璃（blur 26–30 / saturate 180% / 渐变描边折射 / 镜面高光跟随指针 / 3D 倾斜 / squircle 圆角）、悬浮胶囊顶栏 + 分段滑块 spring 指示器、内凹玻璃上传槽；桌面客户端改无边框窗口 + 自绘标题栏三键（最小化 / 最大化还原 / 关闭到托盘，可拖拽品牌区）
- **v1.1.0** — 暗房 DARKROOM 界面重写；桌面启动器（无黑框 + 独立窗口 + 图标）；云端 ModelScope 引擎（Z-Image-Turbo / Qwen-Image / Qwen-Image-Edit，base64 data URL 实测可用）；中→英提示词翻译（在线 + 离线词典兜底）；修复云端改图 5MB 限制（自动压缩）；本地改图默认强度降至 0.35 并加走形提示
- **v1.0.0** — ComfyUI × Photoshop 局部重绘：SDXL Inpaint 9 通道、选区 patch 裁剪、羽化贴回
