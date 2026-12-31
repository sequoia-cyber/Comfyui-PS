# -*- coding: utf-8 -*-
"""
WorkBuddy Bridge — PS JSX 与本地 ComfyUI 之间的文件热通道

大图策略（针对 6000x4000 单反照片）：
  1. 只裁选区周围 patch（默认 1024x1024），保留原始像素密度
  2. SDXL 处理 patch
  3. 用羽化蒙版把结果贴回原图 —— 选区外 24MP 像素完全不动
  4. 返回与原图同尺寸的 PNG
"""
import json, os, shutil, time, urllib.request

BRIDGE = os.path.dirname(os.path.abspath(__file__))
INBOX  = os.path.join(BRIDGE, "inbox")
OUTBOX = os.path.join(BRIDGE, "outbox")
COMFY  = r"F:\PS2026 and ComfyUI\ComfyUI-PS\ComfyUI-aki-v1.5"
COMFY_INPUT = os.path.join(COMFY, "input")
BASE = "http://127.0.0.1:8188"
CKPT = "sd_xl_base_1.0.safetensors"
SEEN = set()

def log(m): print(f"[bridge {time.strftime('%H:%M:%S')}] {m}", flush=True)

def http_json(path, payload=None, timeout=30):
    data = None; headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8"); headers["Content-Type"]="application/json"
    req = urllib.request.Request(BASE+path, data=data, headers=headers,
                                 method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        b = r.read().decode("utf-8")
    return json.loads(b) if b else {}

def http_bytes(path, timeout=120):
    with urllib.request.urlopen(BASE+path, timeout=timeout) as r: return r.read()

def build_wf_flux(canvas, mask, prompt, neg, steps, denoise, cfg, seed, grow,
                  sampler="euler", scheduler="simple"):
    """FLUX.1 Fill dev (GGUF Q4) —— 对标 PS 生成式填充"""
    wf = {
      "1": {"class_type":"LoadImage","inputs":{"image":canvas}},
      "3": {"class_type":"UnetLoaderGGUF","inputs":{"unet_name":"flux1-fill-dev-Q4_0.gguf"}},
      "5": {"class_type":"DualCLIPLoaderGGUF","inputs":{
              "clip_name1":"t5xxl_fp8_e4m3fn.safetensors",
              "clip_name2":"clip_l.safetensors","type":"flux"}},
      "6": {"class_type":"VAELoader","inputs":{"vae_name":"ae.safetensors"}},
      "7": {"class_type":"CLIPTextEncode","inputs":{"text":prompt,"clip":["5",0]}},
      "8": {"class_type":"CLIPTextEncode","inputs":{"text":neg or "","clip":["5",0]}},
      "9": {"class_type":"InpaintModelConditioning","inputs":{
              "positive":["7",0],"negative":["8",0],"vae":["6",0],
              "pixels":["1",0],"mask":["2b",0],"noise_mask":True}},
      "10":{"class_type":"FluxGuidance","inputs":{"conditioning":["9",0],"guidance":cfg}},
      "11":{"class_type":"KSampler","inputs":{"model":["3",0],"positive":["10",0],
              "negative":["9",1],"latent_image":["9",2],"seed":seed,"steps":steps,
              "cfg":1.0,"sampler_name":sampler,"scheduler":scheduler,"denoise":denoise}},
      "12":{"class_type":"VAEDecode","inputs":{"samples":["11",0],"vae":["6",0]}},
      "13":{"class_type":"SaveImage","inputs":{"filename_prefix":"WorkBuddyPS/flux","images":["12",0]}},
    }
    if mask:
        wf["2"] = {"class_type":"LoadImage","inputs":{"image":mask}}
        wf["2b"] = {"class_type":"ImageToMask","inputs":{"image":["2",0],"channel":"red"}}
    else:
        # 无 mask：整图重绘 -> 用全白 mask
        wf["2b"] = {"class_type":"SolidMask","inputs":{"value":1.0,"width":1024,"height":1024}}
    return wf


def build_wf(canvas, mask, prompt, neg, steps, denoise, cfg, seed, grow,
             sampler="dpmpp_2m", scheduler="karras"):
    """SDXL inpaint UNet + 9 通道 InpaintModelConditioning（8GB 实测效果好、25秒/张）"""
    wf = {
      "1": {"class_type":"LoadImage","inputs":{"image":canvas}},
      "4": {"class_type":"UNETLoader","inputs":{"unet_name":"sdxl_inpaint_unet_fp16.safetensors",
              "weight_dtype":"default"}},
      "5": {"class_type":"CheckpointLoaderSimple","inputs":{"ckpt_name":"sd_xl_base_1.0.safetensors"}},
      "6": {"class_type":"CLIPTextEncode","inputs":{"text":prompt,"clip":["5",1]}},
      "7": {"class_type":"CLIPTextEncode","inputs":{"text":neg or "","clip":["5",1]}},
      "9": {"class_type":"KSampler","inputs":{"model":["4",0],"positive":["8",0],"negative":["8",1],
              "latent_image":["8",2],"seed":seed,"steps":steps,"cfg":cfg,
              "sampler_name":sampler,"scheduler":scheduler,"denoise":denoise}},
      "10":{"class_type":"VAEDecode","inputs":{"samples":["9",0],"vae":["5",2]}},
      "11":{"class_type":"SaveImage","inputs":{"filename_prefix":"WorkBuddyPS/sdxlinp","images":["10",0]}},
    }
    if mask:
        wf["2"] = {"class_type":"LoadImage","inputs":{"image":mask}}
        wf["3"] = {"class_type":"ImageToMask","inputs":{"image":["2",0],"channel":"red"}}
        wf["8"] = {"class_type":"InpaintModelConditioning","inputs":{
            "positive":["6",0],"negative":["7",0],"vae":["5",2],
            "pixels":["1",0],"mask":["3",0],"noise_mask":True}}
    else:
        wf["8b"] = {"class_type":"SolidMask","inputs":{"value":1.0,"width":1024,"height":1024}}
        wf["8"] = {"class_type":"InpaintModelConditioning","inputs":{
            "positive":["6",0],"negative":["7",0],"vae":["5",2],
            "pixels":["1",0],"mask":["8b",0],"noise_mask":True}}
    return wf


def prepare_patch(orig_path, mask_path, tok, patch_size=1024):
    """
    从大图裁出选区周围 patch。
    返回: (patch_path, patch_mask_path, (left, top, orig_w, orig_h), bbox)
    """
    from PIL import Image
    import numpy as np

    orig = Image.open(orig_path).convert("RGB")
    ow, oh = orig.size
    mk = Image.open(mask_path).convert("L")
    a = np.asarray(mk)
    ys, xs = np.where(a > 10)
    if len(xs) == 0:
        # 无有效蒙版 -> 全图处理（缩到 patch_size）
        patch = orig.resize((patch_size, int(oh*patch_size/ow)), Image.LANCZOS)
        pp = os.path.join(BRIDGE, f"_patch_{tok}.png")
        patch.save(pp)
        mp = os.path.join(BRIDGE, f"_patchmask_{tok}.png")
        Image.new("L", patch.size, 255).save(mp)
        return pp, mp, (0, 0, ow, oh), (0, 0, ow, oh)

    # 选区 bbox
    x0, x1 = int(xs.min()), int(xs.max())+1
    y0, y1 = int(ys.min()), int(ys.max())+1
    sel_w, sel_h = x1-x0, y1-y0

    # patch 尺寸上限 1536（SDXL 在 8GB 显存的安全上限）
    # 选区比 patch 大时：用 non-square patch，长边贴着选区，短边给上下文
    MAX_SIDE = 1536
    cx, cy = (x0+x1)//2, (y0+y1)//2

    # patch 尽量大（1536），让选区占比 <30%，SDXL 才有足够上下文
        # patch 必须明显大于选区（1.8x），否则没有上下文可融合
    need_w = max(patch_size, int(sel_w*1.8), sel_w + 256)
    need_h = max(patch_size, int(sel_h*1.8), sel_h + 256)
    pw = min(MAX_SIDE, need_w)
    ph = min(MAX_SIDE, need_h)
    # 保持 64 的倍数（SDXL latent 对齐）
    pw = max(512, (pw//64)*64)
    ph = max(512, (ph//64)*64)
    pw = min(pw, ow); ph = min(ph, oh)

    l = max(0, min(cx - pw//2, ow - pw))
    t = max(0, min(cy - ph//2, oh - ph))

    patch = orig.crop((l, t, l+pw, t+ph))
    pmask = mk.crop((l, t, l+pw, t+ph))

    pp = os.path.join(BRIDGE, f"_patch_{tok}.png")
    mp = os.path.join(BRIDGE, f"_patchmask_{tok}.png")
    patch.save(pp)
    pmask.save(mp)
    log(f"patch: 原图 {ow}x{oh} -> 裁 ({l},{t}) {pw}x{ph}, 选区 {sel_w}x{sel_h}")
    return pp, mp, (l, t, pw, ph), (x0, y0, x1, y1)


def composite_patch(orig_path, patch_result, patch_mask, tok, bbox, patch_box, feather=12):
    """把 patch 结果贴回原图，用羽化蒙版避免接缝"""
    from PIL import Image, ImageFilter
    import numpy as np

    orig = Image.open(orig_path).convert("RGB")
    ow, oh = orig.size
    res = Image.open(patch_result).convert("RGB")

    l, t, pw, ph = patch_box
    x0, y0, x1, y1 = bbox

    # patch 结果尺寸可能与裁切尺寸不同，对齐
    if res.size != (pw, ph):
        res = res.resize((pw, ph), Image.LANCZOS)

    # ---- 亮度匹配：把生成区域的均值对齐到选区边缘的原图亮度 ----
    try:
        pm0 = np.asarray(Image.open(patch_mask).convert("L"))
        from scipy.ndimage import binary_dilation
        core = pm0 > 200
        # 外扩 60px 的环带 = 选区周围原图环境（亮度参考）
        ring = binary_dilation(core, iterations=60) & ~binary_dilation(core, iterations=12)
        edge = ring
        if core.sum() > 100 and edge.sum() > 100:
            arr_r = np.asarray(res).astype(np.float32)
            arr_p = np.asarray(orig.crop((l, t, l+pw, t+ph))).astype(np.float32)
            # 用 LAB 更简单：这里用 RGB 逐通道均值对齐
            src_mean = arr_r[core].mean(0)
            tgt_mean = arr_p[edge].mean(0)
            scale = tgt_mean / np.maximum(src_mean, 1)
            # 限制到 0.5~1.5，避免过度校正
            scale = np.clip(scale, 0.6, 1.3)
            arr_r = arr_r * scale[None, None, :]
            res = Image.fromarray(arr_r.clip(0,255).astype("uint8"))
            log(f"亮度匹配: scale={scale.round(2)}")
    except Exception as e:
        log(f"亮度匹配跳过: {e}")

    # 构造羽化蒙版：选区内全白，边缘外扩 feather 后渐隐
    pm = Image.open(patch_mask).convert("L")
    m = np.asarray(pm).astype(np.float32)
    # 扩张：把选区外扩 feather 像素
    from scipy.ndimage import maximum_filter
    try:
        dil = maximum_filter(m > 8, size=feather*2+1).astype(np.float32)*255
    except ImportError:
        dil = m
    # 羽化
    dil_img = Image.fromarray(dil.astype("uint8")).filter(ImageFilter.GaussianBlur(feather))
    dil = np.asarray(dil_img).astype(np.float32)/255.0
    dil = np.clip(dil, 0, 1)[:, :, None]

    # 贴回（限制在 patch 范围内）
    arr_o = np.asarray(orig).astype(np.float32)
    arr_r = np.asarray(res).astype(np.float32)
    patch_area = arr_o[t:t+ph, l:l+pw]
    merged = patch_area*(1-dil) + arr_r*dil
    arr_o[t:t+ph, l:l+pw] = merged

    out = Image.fromarray(arr_o.clip(0,255).astype("uint8"))
    op = os.path.join(OUTBOX, f"result_{tok}.png")
    out.save(op)
    # 同时给 PS 看的效果预览（patch 局部放大）
    prev = os.path.join(OUTBOX, f"preview_{tok}.png")
    Image.fromarray(merged.clip(0,255).astype("uint8")).save(prev)
    log(f"贴回完成: {ow}x{oh}, 变更限制在 ({l},{t}) {pw}x{ph}")
    return op




# ================= 云端引擎：ModelScope Qwen-Image-Edit =================
MS_TOKEN_FILE = r"F://PS2026 and ComfyUI//modelscope_token.txt"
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


def cloud_edit(patch_png, prompt, tok, timeout=300):
    """用 Qwen-Image-Edit 做指令式编辑，返回结果图路径"""
    import base64, urllib.request, urllib.error
    t = ms_token()
    if not t:
        raise RuntimeError("未配置 ModelScope token")

    from PIL import Image as _IL
    src = _IL.open(patch_png)
    w, h = src.size
    # 云端按 8 的倍数对齐
    w8 = max(256, (w // 8) * 8)
    h8 = max(256, (h // 8) * 8)
    b64 = base64.b64encode(open(patch_png, "rb").read()).decode()
    body = json.dumps({
        "model": "Qwen/Qwen-Image-Edit-2509",
        "prompt": prompt,
        "image_url": "data:image/png;base64," + b64,
        "size": f"{w8}x{h8}",   # 关键：显式指定输出尺寸，否则云端会改比例
    }).encode()
    req = urllib.request.Request(MS_API, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + t,
        "X-ModelScope-Async-Mode": "true",
    })
    with urllib.request.urlopen(req, timeout=120) as r:
        d = json.loads(r.read().decode())
    task = d.get("task_id")
    if not task:
        raise RuntimeError("云端提交失败: " + json.dumps(d, ensure_ascii=False)[:300])
    log("云端任务: " + task)

    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(4)
        rq = urllib.request.Request(MS_TASK + task, headers={
            "Authorization": "Bearer " + t,
            "X-ModelScope-Task-Type": "image_generation",
        })
        try:
            with urllib.request.urlopen(rq, timeout=30) as r:
                d = json.loads(r.read().decode())
        except Exception:
            continue
        st = d.get("task_status")
        if st == "SUCCEED":
            urls = d.get("output_images") or []
            if not urls:
                raise RuntimeError("云端无输出")
            with urllib.request.urlopen(urls[0], timeout=120) as r:
                img = r.read()
            out = os.path.join(BRIDGE, f"_cloud_{tok}.png")
            open(out, "wb").write(img)
            log(f"云端完成 {time.time()-t0:.0f}s")
            return out
        if st in ("FAILED", "FAILURE"):
            raise RuntimeError("云端失败: " + json.dumps(d, ensure_ascii=False)[:300])
    raise RuntimeError("云端超时")


def process(req_path):
    tok = os.path.splitext(os.path.basename(req_path))[0].replace("request_","")
    raw = open(req_path, "r", encoding="utf-8-sig").read()
    log("REQ " + tok + " :: " + repr(raw[:160]))
    s = raw.strip()
    if s.startswith("{"):
        req = json.loads(s)
    else:
        req = {}
        for line in s.splitlines():
            if "=" in line:
                k,v = line.split("=",1); req[k.strip()] = v.strip()

    orig = req.get("orig") or os.path.join(INBOX, tok+"_orig.png")
    mask = req.get("mask") or os.path.join(INBOX, tok+"_mask.png")
    if not os.path.exists(orig):
        orig = os.path.join(INBOX, tok+"_canvas.png")
    if not os.path.exists(orig):
        raise RuntimeError("找不到原图")
    has_mask = os.path.exists(mask)

    prompt = req.get("prompt") or "clean background, high quality, detailed"
    neg = req.get("negative") or "low quality, blurry, watermark, text"
    steps = int(req.get("steps",28)); denoise=float(req.get("denoise",0.85))
    cfg = float(req.get("cfg",7.0)); grow=int(req.get("grow",32))
    seed = int(req.get("seed",0)) or int(time.time()%2000000000)
    sampler = req.get("sampler") or "euler"
    scheduler = req.get("scheduler") or "normal"
    patch_size = int(req.get("patch",1024))

    if has_mask:
        patch_path, pmask_path, patch_box, bbox = prepare_patch(orig, mask, tok, patch_size)
    else:
        from PIL import Image
        im = Image.open(orig).convert("RGB")
        ow,oh = im.size
        sc = patch_size/max(ow,oh)
        patch_path = os.path.join(BRIDGE, f"_patch_{tok}.png")
        im.resize((int(ow*sc), int(oh*sc)), Image.LANCZOS).save(patch_path)
        pmask_path = os.path.join(BRIDGE, f"_patchmask_{tok}.png")
        Image.new("L", (int(ow*sc), int(oh*sc)), 255).save(pmask_path)
        patch_box = (0,0,ow,oh); bbox = (0,0,ow,oh)

    # --- 云端引擎：整块 patch 直接交给 Qwen-Image-Edit ---
    engine_req = (req.get("engine") or "").lower()
    if engine_req == "cloud" or (engine_req == "auto" and ms_token()):
        try:
            t_c = time.time()
            res_path = cloud_edit(patch_path, prompt, tok)
            from PIL import Image as _IL
            r = _IL.open(res_path).convert("RGB")
            pp = _IL.open(patch_path).convert("RGB")
            if r.size != pp.size:
                r = r.resize(pp.size, _IL.LANCZOS)
            r.save(patch_path)
            # 云端已给最终结果 -> 直接合成贴回，不再跑本地推理
            final = composite_patch(orig, patch_path, pmask_path, tok, bbox, patch_box)
            json.dump({"token":tok,"result":final,"engine":"cloud",
                       "seconds":round(time.time()-t_c,1),
                       "prompt":prompt,"orig_size":[__import__("PIL.Image",fromlist=["Image"]).open(orig).size[0],
                                                    __import__("PIL.Image",fromlist=["Image"]).open(orig).size[1]]},
                      open(os.path.join(OUTBOX,f"result_{tok}.json"),"w",encoding="utf-8"),
                      ensure_ascii=False, indent=2)
            log(f"云端完成并贴回 {time.time()-t_c:.1f}s -> {final}")
            return
        except Exception as e:
            log(f"云端失败，回退本地: {e}")
            engine_req = "brushnet"

    cn = f"wb_{tok}.png"; mn = f"wbm_{tok}.png"
    shutil.copyfile(patch_path, os.path.join(COMFY_INPUT, cn))
    shutil.copyfile(pmask_path, os.path.join(COMFY_INPUT, mn))
    wf = build_wf(cn, mn if has_mask else None, prompt, neg, steps, denoise,
                  cfg, seed, grow, sampler, scheduler)
    log(f"提交 {tok}: {steps}步 denoise={denoise} patch={patch_size} prompt='{prompt[:36]}'")
    resp = http_json("/prompt", {"prompt":wf})
    pid = resp.get("prompt_id")
    if not pid: raise RuntimeError("ComfyUI 拒绝: "+json.dumps(resp,ensure_ascii=False)[:300])

    t0=time.time(); out=None
    while time.time()-t0 < 900:
        time.sleep(3)
        try: h = http_json(f"/history/{pid}")
        except Exception: continue
        if pid in h:
            st = h[pid].get("status",{})
            if st.get("completed"):
                o = h[pid].get("outputs",{})
                for nid in ("11","10","13"):
                    if nid in o and o[nid].get("images"):
                        out = o[nid]["images"][0]; break
                break
            if st.get("status_str")=="error":
                raise RuntimeError("渲染失败: "+json.dumps(st.get("messages",[]),ensure_ascii=False)[:300])
    if out is None: raise RuntimeError("渲染超时")

    rawimg = http_bytes(f"/view?filename={out['filename']}&subfolder={out.get('subfolder','')}&type={out.get('type','output')}")
    tmp = os.path.join(BRIDGE, f"_res_{tok}.png")
    open(tmp,"wb").write(rawimg)

    final = composite_patch(orig, tmp, pmask_path, tok, bbox, patch_box)
    log(f"完成 {tok} 用时 {time.time()-t0:.1f}s -> {final}")
    json.dump({"token":tok,"result":final,"seconds":round(time.time()-t0,1),
               "seed":seed,"prompt":prompt,"orig_size":list(__import__("PIL.Image",fromlist=["Image"]).open(orig).size)},
              open(os.path.join(OUTBOX,f"result_{tok}.json"),"w",encoding="utf-8"),
              ensure_ascii=False, indent=2)


def comfy_alive():
    try:
        with urllib.request.urlopen(BASE+"/system_stats", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def main():
    os.makedirs(INBOX, exist_ok=True); os.makedirs(OUTBOX, exist_ok=True); os.makedirs(COMFY_INPUT, exist_ok=True)
    log(f"桥接启动 {INBOX}"); log(f"ComfyUI {BASE}")
    grace_until = time.time()+300; down_since=None
    while True:
        if not comfy_alive():
            if down_since is None: down_since=time.time()
            elif time.time()-down_since>90 and time.time()>grace_until:
                log("ComfyUI 持续不可用, 桥接退出"); return
        else: down_since=None
        try:
            files = sorted(f for f in os.listdir(INBOX) if f.startswith("request_") and (f.endswith(".json") or f.endswith(".kv")))
        except Exception: files=[]
        for fn in files:
            if fn in SEEN: continue
            tok = os.path.splitext(fn)[0].replace("request_","")
            if os.path.exists(os.path.join(OUTBOX,f"result_{tok}.json")):
                SEEN.add(fn); continue
            SEEN.add(fn)
            try: process(os.path.join(INBOX,fn))
            except Exception as e:
                msg=str(e)
                if any(x in msg for x in ("拒绝","Cannot connect","timed out","urlopen")):
                    log(f"ComfyUI 未就绪, 重试 {fn}: {msg[:80]}"); SEEN.discard(fn); time.sleep(5); continue
                log(f"失败 {fn}: {msg}")
                try: json.dump({"token":tok,"error":msg}, open(os.path.join(OUTBOX,f"result_{tok}.json"),"w",encoding="utf-8"), ensure_ascii=False)
                except Exception: pass
        time.sleep(0.5)

if __name__ == "__main__":
    main()
