# -*- coding: utf-8 -*-
"""
ComfyUI 独立入口 —— 文生图 + 文改图

用法:
    python server.py
    浏览器打开 http://127.0.0.1:8199

依赖:
    ComfyUI 跑在 http://127.0.0.1:8188
"""
import asyncio
import base64
import io
import json
import os
import random
import re
import uuid
from pathlib import Path
from urllib.parse import urlencode

from aiohttp import web, ClientSession

STUDIO = Path(__file__).resolve().parent
COMFY_ROOT = Path(r"F:\PS2026 and ComfyUI\ComfyUI-PS\ComfyUI-aki-v1.5")
COMFY_INPUT = COMFY_ROOT / "input"
BASE = "http://127.0.0.1:8188"
PORT = 8199

# ---- 云端（ModelScope 推理 API）----
MS_TOKEN_FILE = Path(r"F:\PS2026 and ComfyUI\modelscope_token.txt")
MS_API = "https://api-inference.modelscope.cn/v1/images/generations"
MS_TASK = "https://api-inference.modelscope.cn/v1/tasks/"


def ms_token():
    """读 ModelScope token：跳过注释行和空行"""
    try:
        for line in open(MS_TOKEN_FILE, "r", encoding="utf-8"):
            t = line.strip()
            if not t or t.startswith("#"):
                continue
            return t
    except Exception:
        pass
    return None


CLOUD_MODELS = [
    {"id": "Tongyi-MAI/Z-Image-Turbo", "label": "云端 · Z-Image Turbo（快）",
     "family": "sdxl", "mode": "t2i", "max": 1536},
    {"id": "Qwen/Qwen-Image", "label": "云端 · Qwen-Image（质量高 · 稍慢）",
     "family": "sdxl", "mode": "t2i", "max": 1536},
    {"id": "Qwen/Qwen-Image-Edit-2509", "label": "云端 · Qwen-Image-Edit（指令改图）",
     "family": "sdxl", "mode": "i2i", "max": 1536},
]
CLOUD_BY_ID = {m["id"]: m for m in CLOUD_MODELS}

MODELS = [
    {"id": "sd_xl_base_1.0.safetensors",
     "label": "SDXL 1.0（通用 · 1024）",
     "family": "sdxl", "max": 1024, "steps": 28, "cfg": 6.0},
    {"id": "majicMIX realistic 麦橘写实_v7.safetensors",
     "label": "麦橘写实 v7（SD1.5 · 快）",
     "family": "sd15", "max": 768, "steps": 25, "cfg": 7.0},
    {"id": "动漫SD_v1.5.safetensors",
     "label": "动漫 SD1.5",
     "family": "sd15", "max": 768, "steps": 25, "cfg": 7.0},
]
MODEL_BY_ID = {m["id"]: m for m in MODELS}

SIZES = {
    "sdxl": [[1024, 1024], [1152, 896], [896, 1152], [1344, 768], [768, 1344]],
    "sd15": [[512, 512], [768, 512], [512, 768]],
}
SAMPLERS = ["dpmpp_2m", "euler", "euler_ancestral", "dpmpp_sde"]
SCHEDULERS = ["karras", "normal", "exponential", "sgm_uniform"]

routes = web.RouteTableDef()

# ---------------------------------------------------------------- 翻译（中文 -> 英文提示词）
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
MM_URL = "https://api.mymemory.translated.net/get"
MM_LIMIT = 400  # 单次请求字符上限

# 离线兜底词典：常见提示词中文 -> 英文（在线翻译不可用时使用）
PROMPT_DICT = {
    "超写实": "hyperrealistic", " photorealism": "", "摄影级": "photographic",
    "写实": "photorealistic", "真实感": "realistic", "电影感": "cinematic",
    "电影质感": "cinematic film still", "胶片感": "film grain", "胶片": "film",
    "油画": "oil painting", "水彩画": "watercolor painting", "水彩": "watercolor",
    "插画": "illustration", "二次元": "anime style", "动漫": "anime",
    "日系": "japanese style", "国风": "chinese style", "水墨画": "ink wash painting",
    "水墨": "ink painting", "素描": "sketch", "铅笔素描": "pencil sketch",
    "像素画": "pixel art", "3D渲染": "3d render", "赛博朋克": "cyberpunk",
    "蒸汽朋克": "steampunk", "极简主义": "minimalist", "极简": "minimalism",
    "复古": "retro", "古典": "classical", "奇幻": "fantasy", "科幻": "sci-fi",
    "唯美": "aesthetic", "梦幻": "dreamy", "高清": "high resolution",
    "超清": "ultra detailed", "细节丰富": "highly detailed", "精致": "exquisite",
    "杰作": "masterpiece", "最佳质量": "best quality", "高质量": "high quality",
    "景深": "depth of field", "浅景深": "shallow depth of field",
    "背景虚化": "bokeh", "广角": "wide angle", "特写": "close-up",
    "俯视": "top-down view", "鸟瞰": "bird's eye view", "仰视": "low angle",
    "动态": "dynamic", "运动模糊": "motion blur", "长曝光": "long exposure",
    "倒影": "reflection", "光影": "light and shadow", "温暖": "warm",
    "冷色调": "cool tones", "暖色调": "warm tones", "高对比度": "high contrast",
    "低饱和": "low saturation", "柔焦": "soft focus", "光晕": "lens flare",
    "丁达尔效应": "god rays", "体积光": "volumetric light", "柔和光线": "soft light",
    "柔和": "soft", "自然光": "natural light", "逆光": "backlight", "侧光": "side light",
    "清晨": "early morning", "早晨": "morning", "黎明": "dawn", "日落": "sunset",
    "日出": "sunrise", "黄昏": "dusk", "正午": "noon", "白天": "daytime",
    "夜晚": "night", "夜景": "night scene", "霓虹": "neon", "星光": "starlight",
    "星空": "starry sky", "银河": "milky way", "月亮": "moon", "太阳": "sun",
    "阳光": "sunlight", "烛光": "candlelight", "灯光": "lamplight",
    "女孩": "girl", "少女": "young girl", "女人": "woman", "女子": "woman",
    "男孩": "boy", "男人": "man", "老人": "old man", "人像": "portrait",
    "半身像": "half-body portrait", "肖像": "portrait", "侧脸": "side profile",
    "长发": "long hair", "短发": "short hair", "黑色长发": "long black hair",
    "微笑": "smiling", "笑容": "smile", "眼睛": "eyes", "手": "hands",
    "站姿": "standing", "坐姿": "sitting", "奔跑": "running", "行走": "walking",
    "回眸": "looking back", "看着镜头": "looking at viewer", "背对镜头": "back to camera",
    "汉服": "hanfu", "婚纱": "wedding dress", "西装": "suit", "连衣裙": "dress",
    "夹克": "jacket", "围巾": "scarf", "帽子": "hat", "眼镜": "glasses",
    "盔甲": "armor", "骑士": "knight", "武士": "samurai", "忍者": "ninja",
    "精灵": "elf", "天使": "angel", "恶魔": "demon", "女巫": "witch",
    "森林": "forest", "森林里": "in a forest", "海边": "seaside", "海滩": "beach",
    "沙滩": "beach", "山脉": "mountains", "雪山": "snow-capped mountains",
    "山": "mountain", "城市": "city", "街道": "street", "小镇": "small town",
    "古镇": "ancient town", "村庄": "village", "咖啡馆": "cafe", "咖啡": "coffee",
    "卧室": "bedroom", "客厅": "living room", "厨房": "kitchen", "图书馆": "library",
    "教室": "classroom", "花园": "garden", "城堡": "castle", "废墟": "ruins",
    "太空": "space", "宇宙": "cosmos", "星球": "planet", "樱花": "cherry blossoms",
    "枫叶": "maple leaves", "秋天": "autumn", "冬天": "winter", "春天": "spring",
    "夏天": "summer", "雪": "snow", "雨": "rain", "雾": "fog", "云": "clouds",
    "天空": "sky", "湖": "lake", "湖泊": "lake", "河流": "river", "瀑布": "waterfall",
    "草原": "grassland", "沙漠": "desert", "岛屿": "island", "寺庙": "temple",
    "桥": "bridge", "小屋": "cabin", "木屋": "wooden cabin", "窗户": "window",
    "窗台": "windowsill", "窗台上": "on the windowsill", "房间": "room",
    "街上": "on the street", "桌上": "on the table", "桌子": "table",
    "椅子": "chair", "书": "book", "书桌": "desk", "灯": "lamp", "灯笼": "lanterns",
    "猫": "cat", "小猫": "kitten", "橘猫": "orange cat", "狗": "dog", "小狗": "puppy",
    "狐狸": "fox", "兔子": "rabbit", "鸟": "bird", "蝴蝶": "butterfly", "鱼": "fish",
    "龙": "dragon", "马": "horse", "老虎": "tiger", "狮子": "lion",
    "机器人": "robot", "机甲": "mecha", "汽车": "car", "摩托车": "motorcycle",
    "火车": "train", "飞船": "spaceship", "飞机": "airplane", "自行车": "bicycle",
    "花": "flowers", "鲜花": "fresh flowers", "玫瑰": "roses", "向日葵": "sunflowers",
    "树": "trees", "大树": "big tree", "树叶": "leaves", "草地": "grass",
    "拿着": "holding", "抱着": "holding", "戴着": "wearing", "穿着": "wearing",
    "坐在": "sitting on", "躺在": "lying on", "站在": "standing on",
    "看书": "reading a book", "弹吉他": "playing guitar", "喝咖啡": "drinking coffee",
    "跳舞": "dancing", "游泳": "swimming", "钓鱼": "fishing", "画画": "painting",
    "一只": "a", "一个": "a", "一群": "a group of", "两个": "two",
    "很多": "many", "巨大": "huge", "大": "big", "小": "small", "迷你": "mini",
    "古老": "ancient", "现代": "modern", "破旧": "old and worn", "华丽": "gorgeous",
    "金色": "golden", "银色": "silver", "白色": "white", "黑色": "black",
    "红色": "red", "蓝色": "blue", "绿色": "green", "紫色": "purple",
    "粉色": "pink", "黄色": "yellow", "橙色": "orange", "棕色": "brown",
    "透明": "transparent", "发光": "glowing", "漂浮": "floating", "燃烧": "burning",
    "模糊": "blurry", "低质量": "low quality", "水印": "watermark", "文字": "text",
    "变形": "deformed", "丑陋": "ugly", "多余的手指": "extra fingers",
    "低分辨率": "low resolution", "噪点": "noise", "过曝": "overexposed",
    "宁静": "serene", "神秘": "mysterious", "浪漫": "romantic", "温馨": "cozy",
    "壮丽": "majestic", "可爱": "cute", "帅气": "handsome", "美丽": "beautiful",
    "优雅": "elegant", "明亮": "bright", "昏暗": "dim", "空旷": "empty",
}
PROMPT_DICT.pop(" photorealism", None)
DICT_KEYS = sorted(PROMPT_DICT, key=len, reverse=True)


def split_chunks(text, limit=MM_LIMIT):
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return [text]
    parts = re.split(r"(?<=[。！？；\n])", text)
    chunks, cur = [], ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if len(cur) + len(p) <= limit:
            cur += p
        else:
            if cur:
                chunks.append(cur)
            while len(p) > limit:
                chunks.append(p[:limit])
                p = p[limit:]
            cur = p
    if cur:
        chunks.append(cur)
    return chunks or [text]


def dict_translate(text):
    out = text
    for k in DICT_KEYS:
        if k in out:
            out = out.replace(k, " %s " % PROMPT_DICT[k])
    out = re.sub(r"[，、；。,;]", ",", out).replace("。", ".")
    out = re.sub(r"[\u4e00-\u9fff的了地得着]+", " ", out)
    out = re.sub(r"\s+", " ", out).strip(" ,")
    out = re.sub(r",\s*,+", ",", out)
    return out or text


async def mm_one(session, q):
    params = {"q": q, "langpair": "zh-CN|en"}
    async with session.get(MM_URL, params=params, timeout=12) as r:
        if r.status != 200:
            raise RuntimeError("http %d" % r.status)
        d = await r.json(content_type=None)
    if str(d.get("responseStatus")) != "200":
        raise RuntimeError("status %s" % d.get("responseStatus"))
    t = ((d.get("responseData") or {}).get("translatedText") or "").strip()
    if not t or "MYMEMORY WARNING" in t.upper():
        raise RuntimeError("quota")
    return t


async def translate_cn(text):
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text or not CJK_RE.search(text):
        return {"text": text, "source": "none"}
    chunks = split_chunks(text)
    out, ok = [], 0
    async with ClientSession() as s:
        for c in chunks:
            t = None
            for _ in range(2):  # 失败重试一次
                try:
                    t = await mm_one(s, c)
                    break
                except Exception:
                    await asyncio.sleep(0.6)
            if t:
                out.append(t)
                ok += 1
            else:
                out.append(dict_translate(c))
    res = " ".join(out)
    res = re.sub(r"\s+", " ", res)
    res = re.sub(r"\s+([,.!?;:])", r"\1", res).strip()
    if ok == len(chunks):
        source = "online"
    elif ok == 0:
        source = "dict"
    else:
        source = "mixed"
    return {"text": res, "source": source}


# ---------------------------------------------------------------- ComfyUI
async def comfy_alive():
    try:
        async with ClientSession() as s:
            async with s.get(BASE + "/system_stats", timeout=4) as r:
                return r.status == 200
    except Exception:
        return False


def build_t2i(ckpt, prompt, neg, w, h, steps, cfg, seed, sampler, scheduler):
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage",
              "inputs": {"width": w, "height": h, "batch_size": 1}},
        "5": {"class_type": "KSampler",
              "inputs": {"model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0],
                         "latent_image": ["4", 0], "seed": seed, "steps": steps,
                         "cfg": cfg, "sampler_name": sampler, "scheduler": scheduler,
                         "denoise": 1.0}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage",
              "inputs": {"filename_prefix": "studio", "images": ["6", 0]}},
    }


def build_i2i(ckpt, image, prompt, neg, w, h, steps, cfg, seed, denoise,
              sampler, scheduler):
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["1", 1]}},
        "4": {"class_type": "LoadImage", "inputs": {"image": image}},
        "5": {"class_type": "ImageScale",
              "inputs": {"image": ["4", 0], "upscale_method": "lanczos",
                         "width": w, "height": h, "crop": "disabled"}},
        "6": {"class_type": "VAEEncode", "inputs": {"pixels": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "KSampler",
              "inputs": {"model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0],
                         "latent_image": ["6", 0], "seed": seed, "steps": steps,
                         "cfg": cfg, "sampler_name": sampler, "scheduler": scheduler,
                         "denoise": denoise}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["1", 2]}},
        "9": {"class_type": "SaveImage",
              "inputs": {"filename_prefix": "studio", "images": ["8", 0]}},
    }


async def submit_wf(wf):
    async with ClientSession() as s:
        async with s.post(BASE + "/prompt", json={"prompt": wf}) as r:
            txt = await r.text()
    try:
        d = json.loads(txt)
    except Exception:
        raise web.HTTPBadRequest(text="ComfyUI 返回异常: " + txt[:300])
    if "prompt_id" not in d:
        raise web.HTTPBadRequest(text=json.dumps(d, ensure_ascii=False)[:600])
    return d["prompt_id"]


# ---------------------------------------------------------------- 路由
@routes.get("/")
async def index(request):
    return web.FileResponse(STUDIO / "index.html")


@routes.get("/api/info")
async def api_info(request):
    return web.json_response({
        "models": MODELS,
        "sizes": SIZES,
        "samplers": SAMPLERS,
        "schedulers": SCHEDULERS,
        "online": await comfy_alive(),
        "cloud": {"available": bool(ms_token()), "models": CLOUD_MODELS},
    })


@routes.post("/api/translate")
async def api_translate(request):
    try:
        d = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="请求格式错误")
    text = d.get("text") or ""
    if not isinstance(text, str):
        raise web.HTTPBadRequest(text="text 需为字符串")
    if len(text) > 4000:
        text = text[:4000]
    try:
        return web.json_response(await translate_cn(text))
    except Exception as e:
        return web.json_response({"error": "翻译失败: %s" % e}, status=500)


@routes.post("/api/upload")
async def api_upload(request):
    data = None
    try:
        reader = await request.multipart()
        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == "image":
                data = await part.read(decode=False)
                break
    except Exception:
        raise web.HTTPBadRequest(text="上传失败")
    if not data:
        raise web.HTTPBadRequest(text="没有收到图片")

    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        raise web.HTTPBadRequest(text="图片无法解析")

    name = "studio_%s.png" % uuid.uuid4().hex[:12]
    COMFY_INPUT.mkdir(parents=True, exist_ok=True)
    im.save(COMFY_INPUT / name)
    return web.json_response({"name": name, "width": im.width, "height": im.height})


CLOUD_IMG_LIMIT = 4_300_000  # 云端单图上限 5MB，留余量


def _cloud_jpeg(path, max_side=1536):
    """把任意大图压成 <=~4.3MB 的 JPEG（长边 <=1536），返回 (jpeg_bytes, (w,h))"""
    from PIL import Image, ImageOps
    im = Image.open(path)
    try:
        im = ImageOps.exif_transpose(im)
    except Exception:
        pass
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    ow, oh = im.size
    scale = min(1.0, float(max_side) / max(ow, oh))
    if scale < 1.0:
        im = im.resize((max(1, int(ow * scale)), max(1, int(oh * scale))), Image.LANCZOS)
    data, q = b"", 88
    while q >= 38:
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=True)
        data = buf.getvalue()
        if len(data) <= CLOUD_IMG_LIMIT:
            break
        q -= 10
    return data, im.size


async def cloud_submit(payload):
    t = ms_token()
    if not t:
        return None, "未配置 ModelScope token（F:\\PS2026 and ComfyUI\\modelscope_token.txt）"
    headers = {"Authorization": "Bearer " + t,
               "X-ModelScope-Async-Mode": "true"}
    try:
        async with ClientSession() as s:
            async with s.post(MS_API, json=payload, headers=headers, timeout=60) as r:
                txt = await r.text()
                code = r.status
    except Exception as e:
        return None, "云端连接失败: %s" % e
    try:
        d = json.loads(txt)
    except Exception:
        return None, "云端返回异常(%d): %s" % (code, txt[:200])
    if "task_id" not in d:
        msg = txt[:300]
        try:
            msg = (d.get("errors") or {}).get("message") or msg
        except Exception:
            pass
        return None, "云端提交失败: %s" % msg
    return d["task_id"], None


@routes.post("/api/generate")
async def api_generate(request):
    try:
        d = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="请求格式错误")

    mode = d.get("mode", "t2i")
    engine = d.get("engine") or "local"
    prompt = (d.get("prompt") or "").strip()
    if not prompt:
        return web.json_response({"error": "请填写提示词"}, status=400)

    # ---------------- 云端引擎（ModelScope）----------------
    if engine == "cloud":
        if not ms_token():
            return web.json_response({"error": "未配置 ModelScope token"}, status=400)
        model = CLOUD_BY_ID.get(d.get("model"))
        if not model or model["mode"] != mode:
            return web.json_response({"error": "未知云端模型"}, status=400)

        payload = {"model": model["id"], "prompt": prompt}
        neg0 = (d.get("negative") or "").strip()
        if neg0:
            payload["negative_prompt"] = neg0

        if mode == "t2i":
            w = int(d.get("width") or 1024)
            h = int(d.get("height") or w)
            w = max(512, min(w, 1536)) // 32 * 32
            h = max(512, min(h, 1536)) // 32 * 32
            payload["size"] = "%dx%d" % (w, h)
        else:
            image = str(d.get("image") or "")
            path = COMFY_INPUT / image
            if not image.startswith("studio_") or not path.exists():
                return web.json_response({"error": "请先上传一张图片"}, status=400)
            data, (tw, th) = await asyncio.to_thread(_cloud_jpeg, str(path))
            w = max(512, min(1536, tw)) // 32 * 32
            h = max(512, min(1536, th)) // 32 * 32
            payload["image_url"] = "data:image/jpeg;base64," + base64.b64encode(data).decode()
            payload["size"] = "%dx%d" % (w, h)

        tid, err = await cloud_submit(payload)
        if err:
            return web.json_response({"error": err}, status=400)
        return web.json_response({"prompt_id": "ms:" + tid, "seed": 0, "cloud": True})

    # ---------------- 本地引擎（ComfyUI）----------------
    if not await comfy_alive():
        return web.json_response(
            {"error": "ComfyUI 未启动：请先双击桌面的 Start ComfyUI.bat"}, status=503)

    model = MODEL_BY_ID.get(d.get("model"))
    if not model:
        return web.json_response({"error": "未知模型"}, status=400)

    neg = (d.get("negative") or "").strip() or \
        "blurry, low quality, watermark, text, deformed, ugly"

    # 兜底：前端没翻译成功时，服务端再翻一遍（正常英文提示词不触发）
    if CJK_RE.search(prompt):
        try:
            prompt = (await translate_cn(prompt))["text"] or prompt
        except Exception:
            pass
    if CJK_RE.search(neg):
        try:
            neg = (await translate_cn(neg))["text"] or neg
        except Exception:
            pass

    steps = max(1, min(80, int(d.get("steps") or model["steps"])))
    cfg = float(d.get("cfg") or model["cfg"])
    try:
        seed = int(d.get("seed") if d.get("seed") not in (None, "") else -1)
    except Exception:
        seed = -1
    if seed < 0:
        seed = random.randint(1, 2147483647)

    sampler = d.get("sampler") if d.get("sampler") in SAMPLERS else "dpmpp_2m"
    scheduler = d.get("scheduler") if d.get("scheduler") in SCHEDULERS else "karras"

    if mode == "t2i":
        w = int(d.get("width") or (1024 if model["family"] == "sdxl" else 512))
        h = int(d.get("height") or w)
        w = max(256, min(w, 2048)) // 8 * 8
        h = max(256, min(h, 2048)) // 8 * 8
        wf = build_t2i(model["id"], prompt, neg, w, h, steps, cfg, seed,
                       sampler, scheduler)
    else:
        image = str(d.get("image") or "")
        if not image.startswith("studio_") or not (COMFY_INPUT / image).exists():
            return web.json_response({"error": "请先上传一张图片"}, status=400)
        den = float(d.get("denoise") or 0.35)
        den = max(0.05, min(0.98, den))

        from PIL import Image
        ow, oh = Image.open(COMFY_INPUT / image).size
        mx = model["max"]
        scale = min(1.0, mx / float(max(ow, oh)))
        w = max(8, int(ow * scale) // 8 * 8)
        h = max(8, int(oh * scale) // 8 * 8)
        wf = build_i2i(model["id"], image, prompt, neg, w, h, steps, cfg,
                       seed, den, sampler, scheduler)

    pid = await submit_wf(wf)
    return web.json_response({"prompt_id": pid, "seed": seed})


async def cloud_result(tid):
    outdir = STUDIO / "out"
    name = "cloud_%s.png" % re.sub(r"[^a-zA-Z0-9]", "", tid)[:12]
    cached = outdir / name
    if cached.exists():
        return web.json_response({"done": True, "images": [
            {"filename": name, "subfolder": "", "type": "cloud"}]})
    t = ms_token()
    if not t:
        return web.json_response({"done": True, "error": "未配置 ModelScope token"})
    try:
        async with ClientSession() as s:
            hd = {"Authorization": "Bearer " + t,
                  "X-ModelScope-Task-Type": "image_generation"}
            async with s.get(MS_TASK + tid, headers=hd, timeout=30) as r:
                d = await r.json(content_type=None)
    except Exception:
        return web.json_response({"done": False, "progress": "连接云端…"})
    st = d.get("task_status")
    if st in ("FAILED", "FAILURE", "CANCELED", "CANCELLED"):
        msg = json.dumps(d, ensure_ascii=False)[:300]
        return web.json_response({"done": True, "error": "云端生成失败: " + msg})
    if st != "SUCCEED":
        return web.json_response({"done": False, "progress": st or "排队中"})
    urls = d.get("output_images") or []
    if not urls:
        return web.json_response({"done": True, "error": "云端无输出"})
    try:
        async with ClientSession() as s:
            async with s.get(urls[0], timeout=120) as r:
                data = await r.read()
                if r.status != 200:
                    return web.json_response({"done": False, "progress": "下载结果…"})
    except Exception:
        return web.json_response({"done": False, "progress": "下载结果…"})
    outdir.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(data)
    return web.json_response({"done": True, "images": [
        {"filename": name, "subfolder": "", "type": "cloud"}]})


@routes.get("/api/result/{pid}")
async def api_result(request):
    pid = request.match_info["pid"]
    if pid.startswith("ms:"):
        return await cloud_result(pid[3:])
    try:
        async with ClientSession() as s:
            async with s.get(BASE + "/history/" + pid) as r:
                h = await r.json()
    except Exception:
        return web.json_response({"done": False, "error": "ComfyUI 连接失败"})

    if pid in h:
        st = h[pid].get("status", {})
        if st.get("status_str") == "error":
            return web.json_response({"done": True, "error": "生成失败（看 ComfyUI 窗口报错）"})
        if st.get("completed"):
            imgs = []
            for _, out in h[pid].get("outputs", {}).items():
                for im in out.get("images", []):
                    imgs.append(im)
            return web.json_response({"done": True, "images": imgs})
    return web.json_response({"done": False})


@routes.get("/api/view")
async def api_view(request):
    q = request.rel_url.query
    if q.get("type") == "cloud":
        fn = os.path.basename(q.get("filename", ""))
        p = STUDIO / "out" / fn
        if not fn or not p.exists():
            raise web.HTTPNotFound()
        return web.FileResponse(p)
    qs = urlencode({
        "filename": q.get("filename", ""),
        "subfolder": q.get("subfolder", ""),
        "type": q.get("type", "output"),
    })
    async with ClientSession() as s:
        async with s.get(BASE + "/view?" + qs) as r:
            data = await r.read()
            ctype = r.headers.get("Content-Type", "image/png")
    return web.Response(body=data, content_type=ctype)


def main():
    if os.name == "nt":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    app = web.Application(client_max_size=300 * 1024 * 1024)
    app.add_routes(routes)
    print("ComfyUI Studio: http://127.0.0.1:%d" % PORT)
    web.run_app(app, host="127.0.0.1", port=PORT, print=None)


if __name__ == "__main__":
    main()
