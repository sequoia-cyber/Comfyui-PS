/*
WorkBuddy ComfyUI 局部重绘 — Photoshop 脚本
平替 PS 生成式填充 / 生成式扩展（支持 6000x4000 单反大图）

用法：
  1. 打开你的图片
  2. 用选区工具框住要去掉/重绘的区域（羽化 3~8 像素）
  3. 文件 > 脚本 > WorkBuddy
  4. 结果自动作为新图层加入（原图尺寸，选区外像素不变）

提示词：编辑 F:\PS2026 and ComfyUI\prompt.txt 后保存
前置条件：桌面「Start ComfyUI.bat」已运行
*/
#target photoshop

(function () {
    var BRIDGE = "F:/PS2026 and ComfyUI/bridge";
    var INBOX  = BRIDGE + "/inbox";
    var OUTBOX = BRIDGE + "/outbox";
    var PROMPT_FILE = "F:/PS2026 and ComfyUI/prompt.txt";
    var DEFAULT_PROMPT = "clean background, remove object, high quality";

    function log(m) { try { $.writeln(m); } catch (e) {}
        try { var lf=new File("F:/PS2026 and ComfyUI/WorkBuddy_Test/script_trace.log");
              lf.encoding="UTF-8"; lf.open("a"); lf.write(new Date()+" "+m+"\n"); lf.close(); } catch(e9){} }
    function token() { return (new Date()).getTime().toString(36) + Math.floor(Math.random()*100000).toString(36); }
    function ensureDir(p) { var d=new Folder(p); if(!d.exists) d.create(); return d; }
    function px(v) { return Math.round(v.as('px')); }
    function white() { var c=new SolidColor(); c.rgb.red=255;c.rgb.green=255;c.rgb.blue=255; return c; }
    function black() { var c=new SolidColor(); c.rgb.red=0;c.rgb.green=0;c.rgb.blue=0; return c; }
    function pngSave(doc,path) { var o=new PNGSaveOptions(); o.compression=4; o.interlaced=false;
        doc.saveAs(new File(path),o,true,Extension.LOWERCASE); }
    function readText(path) { var f=new File(path); if(!f.exists) return "";
        f.encoding="UTF-8"; f.open("r"); var t=f.read(); f.close();
        return t.replace(/^\s+/,"").replace(/\s+$/,""); }

    try {
        if (app.documents.length===0) { alert("Please open an image first."); return; }
        var doc = app.activeDocument;
        var W = px(doc.width), H = px(doc.height);
        log("doc size " + W + "x" + H);

        // --- 1. 选区 ---
        var hasSel=false, SB=null;
        try {
            var b=doc.selection.bounds;
            SB=[px(b[0]),px(b[1]),px(b[2]),px(b[3])];
            hasSel = (SB[0]!==SB[2] || SB[1]!==SB[3]);
        } catch(e) { hasSel=false; }
        log("selection " + (hasSel ? SB.join(",") : "none"));

        // --- 2. 提示词 ---
        var prompt = readText(PROMPT_FILE);
        if (!prompt) prompt = DEFAULT_PROMPT;
        log("prompt: " + prompt);

        var tk = token();
        ensureDir(INBOX); ensureDir(OUTBOX);

        // --- 3. 导出原图（不缩放！大图保持原始像素）---
        var origPath = INBOX + "/" + tk + "_orig.png";
        var tmp = doc.duplicate();
        tmp.flatten();
        pngSave(tmp, origPath);
        tmp.close(SaveOptions.DONOTSAVECHANGES);
        log("orig exported");

        // --- 4. 导出选区蒙版（与原图同尺寸）---
        var maskPath = null;
        if (hasSel) {
            var mf = INBOX + "/" + tk + "_mask.png";
            var md = app.documents.add(W,H,doc.resolution,"wbmask",
                                       NewDocumentMode.RGB,DocumentFill.WHITE);
            app.activeDocument = md;
            md.selection.selectAll();
            md.selection.fill(black());
            md.selection.deselect();
            md.selection.select([
                [SB[0],SB[1]], [SB[2],SB[1]], [SB[2],SB[3]], [SB[0],SB[3]]
            ]);
            md.selection.fill(white());
            md.selection.deselect();
            md.flatten();
            pngSave(md, mf);
            md.close(SaveOptions.DONOTSAVECHANGES);
            maskPath = mf;
            log("mask exported");
        }

        // --- 5. 提交请求（bridge 会裁 patch）---
        var lines = [
            "token=" + tk,
            "orig=" + origPath,
            "mask=" + (maskPath || ""),
            "prompt=" + prompt.replace(/\r?\n/g," "),
            "negative=blurry, low quality, watermark, text, jpeg artifacts, deformed, ugly, disfigured",
            "engine=sdxl",
            "sampler=dpmpp_2m",
            "scheduler=karras",
            "steps=28",
            "denoise=0.9",
            "cfg=7",
            "grow=32",
            "patch=1024"
        ].join("\n");
        var rf=new File(INBOX+"/request_"+tk+".kv");
        rf.encoding="UTF-8"; rf.open("w"); rf.write(lines); rf.close();
        log("submitted " + tk);

        // --- 6. 等待结果 ---
        var outJson=OUTBOX+"/result_"+tk+".json";
        var deadline=(new Date()).getTime()+900000;
        var res=null;
        while ((new Date()).getTime()<deadline) {
            $.sleep(1500);
            try{app.refresh();}catch(e){}
            if (File(outJson).exists) {
                try { var jf=new File(outJson); jf.encoding="UTF-8"; jf.open("r");
                      var tx=jf.read(); jf.close(); res=eval("("+tx+")"); break; } catch(e2){}
            }
        }
        if (!res) { alert("Timeout. ComfyUI did not respond in 15 minutes.\nStart ComfyUI.bat first."); return; }
        if (res.error) { alert("Failed:\n"+res.error); return; }

        // --- 7. 结果作为新图层（与原图同尺寸，直接粘贴对齐）---
        var resultPng = OUTBOX+"/result_"+tk+".png";
        var op = app.open(new File(resultPng));
        op.selection.selectAll();
        op.selection.copy();
        op.close(SaveOptions.DONOTSAVECHANGES);

        app.activeDocument = doc;
        var nl = doc.paste();
        nl.name = "ComfyUI Result " + tk;
        nl.kind = LayerKind.NORMAL;
        try { nl.position = [0,0]; } catch(e3){}
        log("pasted, layers=" + doc.layers.length);

        // --- 8. 清理 ---
        try{(new File(origPath)).remove();}catch(e){}
        if(maskPath){try{(new File(maskPath)).remove();}catch(e){}}
        try{(new File(outJson)).remove();}catch(e){}
        try{(new File(resultPng)).remove();}catch(e){}

        alert("Done! Result added as a new layer (" + Math.round(res.seconds) + " s).\nCtrl+Z to undo.");
    } catch(e) {
        log("FATAL " + e);
        alert("Script error:\n" + e);
    }
})();
