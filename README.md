# ComfyUI × Photoshop 局部重绘

用本地 ComfyUI 给 Photoshop 加「生成式填充」能力。框选区域 → 运行脚本 → 结果自动成为新图层。

针对 **8GB 显存** 优化，可处理 6000×4000 单反照片。

## 效果

| 场景 | 结果 |
|---|---|
| 去除电线杆 / 木架 / 杂物 | 选区内重绘为自然内容 |
| 生成式扩展 | 扩大画布后填充新区域 |
| 选区外 | **像素级不变** |

实测（6000×4000 森林照片去木架）：28 步 / 约 25 秒，输出原尺寸，变更仅 0.65% 像素。

## 技术方案

**SDXL Inpaint（9 通道）** — 这是关键。

```
UNETLoader(SDXL inpaint UNet)
  + CheckpointLoaderSimple(SDXL base → CLIP + VAE)
  + InpaintModelConditioning(9 通道)   ← 不能用 VAEEncodeForInpaint
  + KSampler(dpmpp_2m / karras, cfg 7, denoise 0.9, 28 步)
```

**踩过的坑**（这些都在 8GB 卡上实测过）：

| 方案 | 结果 |
|---|---|
| SD1.5 + majicMIX | 效果差，达不到可用水平 |
| SDXL base + `VAEEncodeForInpaint`（4 通道） | **生成纯色块** |
| SDXL inpaint + `VAEEncodeForInpaint` | 仍是纯色块 |
| **SDXL inpaint + `InpaintModelConditioning`（9 通道）** | ✅ 正常 |
| BrushNet (SD1.5) | 能出内容，但大选区不自然 |
| FLUX.1 Fill Q4 (6.5GB) | 8GB 显存跑不动（采样卡死 0/20） |

**patch 尺寸铁律**：patch 必须 ≥ 选区 1.8 倍。patch 比选区小会截断 → 硬边方块。

## 目录

```
bridge/bridge.py            # 文件桥接 + 裁剪 patch + 贴回合成
photoshop/WorkBuddy.psx.jsx # PS ExtendScript 入口
scripts/start_comfyui.bat   # 启动器（含 bridge 延迟启动）
scripts/start_bridge_delayed.bat
docs/ComfyUI 使用说明.txt
prompt.txt                  # 提示词（脚本读取）
```

## 架构

```
Photoshop (JSX)
    │  导出原图 + 选区蒙版 → inbox/
    ▼
bridge.py  ← 文件轮询
    │  裁剪选区周围 patch（≥选区 1.8×）
    ▼
ComfyUI (8188)  SDXL Inpaint 9 通道
    │
    ▼
bridge.py
    │  羽化蒙版贴回原尺寸 + 亮度匹配 → outbox/
    ▼
Photoshop 粘贴为新图层
```

选址外像素完全不动，因为没有缩放整图。

## 部署

### 1. 依赖

- ComfyUI（含 `comfyui-inpaint-nodes`）
- 模型放 `models/`：
  - `diffusion_models/sdxl_inpaint_unet_fp16.safetensors` (4.9GB)
  - `checkpoints/sd_xl_base_1.0.safetensors` (6.6GB)

下载源：ModelScope `AI-ModelScope/stable-diffusion-xl-1.0-inpainting-0.1`
和 `AI-ModelScope/stable-diffusion-xl-base-1.0`。

### 2. 装 PS 脚本

**PS 2026 不扫描用户 Scripts 目录**，必须放全局：

```
C:\Program Files\Adobe\Adobe Photoshop 2026\Presets\Scripts\
```

需管理员权限（`scripts/【重要】更新PS脚本.bat` 会自动提权）。放好后**完全重启 PS**。

> JSX 里**不能有** `# -*- coding: utf-8 -*-`。PS ExtendScript 只认 `#target`，
> 写了这行会报「语法错误 行1」。

### 3. 改路径

`bridge.py` 顶部、JSX 里的 `BRIDGE` / `PROMPT_FILE` 改成你的实际路径。

### 4. 启动

双击 `scripts/start_comfyui.bat`，等出现：

```
To see the GUI go to: http://127.0.0.1:8188
```

首次约 2 分钟（加载 11GB 模型），之后约 20 秒。

## 用法

1. PS 打开图片
2. 矩形选框框住要处理的区域，羽化 3~8
3. `文件 > 脚本 > WorkBuddy`
4. 等待 → 结果成为新图层

**提示词写「这里应该是什么」，不是「去掉什么」**：

```
✗ remove pole                    → 模型自由发挥，生成怪东西
✓ clear blue sky, soft clouds    → 正确
```

按背景选模板：

| 背景 | 提示词 |
|---|---|
| 天空 | `clear blue sky, soft clouds, natural sunlight, photorealistic` |
| 森林 | `dark forest undergrowth, green ferns and tree trunks` |
| 街道 | `empty street, clean pavement, natural daylight` |
| 墙面 | `clean white wall, natural plaster texture` |

## 已知限制

- 一次处理一个区域，多个物体分开做
- 选区尽量接近方形，细长条效果差
- 选区 > 原图 30% 时 patch 触顶 1536，上下文不足，建议分区域
- 首次启动慢（加载模型），之后快

## 悬崖记录：云端方案未打通

试过 ModelScope Qwen-Image-Edit（效果确实达到 PS 水平）：

| 上传方式 | 结果 |
|---|---|
| `data:image/png;base64` | 被忽略，走文生图，生成无关图片 |
| 0x0.st / catbox / tmpfiles | 图床全部不可用 |
| ModelScope `/api/v1/files/upload` | `upload_file_failed`，需 OSS 凭证 |

API 只接受**服务端可访问的图片 URL**。有公网图床/服务器就能用，代码在
`bridge.py` 的 `cloud_edit()` 里。

另有两点：
- `size` 参数必须显式传（`"1024x1024"`），否则输出比例错误
- 模型需先绑定阿里云账号才能调 API

## License

自用工具，随手开源。
