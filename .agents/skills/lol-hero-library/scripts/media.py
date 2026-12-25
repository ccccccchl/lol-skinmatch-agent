"""核验网站下载的 GLB、1080p 视频及有来源记录的裁剪片段。"""
import hashlib
import json
import struct
import subprocess
from pathlib import Path
from contextlib import closing
from PIL import Image, ImageStat
import imageio_ffmpeg as ff


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def require(test, message):
    if not test:
        raise ValueError(message)


CUT_SOURCE = "卡达原生导出 MP4，按模型动作时长截取"


def verified_cut(c):
    cut = c.get("modelCut") or {}
    raw = c.get("raw") or {}
    return bool(c.get("source") == CUT_SOURCE and c.get("sha256")
                and cut.get("videoSHA256") == c["sha256"] and cut.get("start") == 0
                and raw.get("sha256") and cut.get("rawSHA256") == raw["sha256"]
                and str(cut.get("name","")).casefold() == c.get("name","").casefold().replace(" ","_")
                and raw.get("entry") == c.get("name") and raw.get("selected")
                and raw["selected"] == c.get("selected")
                and (raw["selected"] == c.get("selectedEnd") == raw.get("selectedEnd")
                     or ("selectedEnd" not in c and "selectedEnd" not in raw
                         and cut.get("matchingFrames") == cut.get("frames")))
                and c.get("fps") == raw.get("fps") == 60 and cut.get("frames",0) > 0
                and c.get("seconds") == cut["frames"]/60 and raw.get("duration",0) > c["seconds"]
                and abs(c.get("duration",0)-c["seconds"]) <= .006 and c.get("edgeFrames") == 0)


def check_cut(folder, path, c, deep):
    require(verified_cut(c), "成片与模型动作截取记录不匹配")
    cut = c["modelCut"]
    model = folder / "完整模型.glb"
    require(sha(model) == cut["modelSHA256"], "截取依据的模型已变化")
    with model.open("rb") as f:
        length = struct.unpack("<4s4I", f.read(20))[3]
        g = json.loads(f.read(length))
    matches = [a for a in g["animations"] if a["name"] == cut["name"]]
    require(len(matches) == 1, "模型动作不存在或不唯一")
    seconds = max(g["accessors"][s["input"]]["max"][0] for s in matches[0]["samplers"])
    require(abs(seconds-c["seconds"]) < 1e-5, "截取时长与模型不符")
    if deep:
        frames = run("-i",path,"-vf","scale=1:1","-fps_mode","passthrough",
                     "-pix_fmt","gray","-f","rawvideo","-")
        require(len(frames) == cut["frames"], "截取帧数不符")


def inspect_glb(path):
    size = path.stat().st_size
    with path.open("rb") as f:
        magic, version, total, length, tag = struct.unpack("<4s4I", f.read(20))
        require((magic, version, total, tag) == (b"glTF", 2, size, 0x4E4F534A)
                and 0 < length < size - 28, "GLB 头或文件长度异常")
        g = json.loads(f.read(length))
        n, tag = struct.unpack("<I4s", f.read(8))
        require(tag == b"BIN\0" and n + length + 28 == size, "内嵌二进制不完整")
    require(len(g["buffers"]) == 1 and "uri" not in g["buffers"][0]
            and 0 <= n - g["buffers"][0]["byteLength"] <= 3, "模型存在外部依赖或缺少数据")
    views = g["bufferViews"]
    for v in views:
        require(v["buffer"] == 0 and 0 <= v.get("byteOffset",0)
                and v.get("byteOffset",0)+v["byteLength"] <= n, "数据区越界")
    counts = {k:len(g.get(k,[])) for k in
              ("meshes","materials","images","textures","skins","animations")}
    require(all(counts.values()) and counts["animations"] > 1, "缺少模型、贴图、骨骼或多动作")
    for im in g["images"]:
        require("uri" not in im and views[im["bufferView"]]["byteLength"] > 0, "贴图未内嵌")
    used_materials=set()
    for mesh in g["meshes"]:
        require(mesh["primitives"], "空网格")
        for prim in mesh["primitives"]:
            require(g["accessors"][prim["attributes"]["POSITION"]]["count"] > 0, "空顶点")
            if "material" in prim: used_materials.add(prim["material"])
    for skin in g["skins"]:
        require(skin["joints"] and all(0 <= i < len(g["nodes"]) for i in skin["joints"]), "无效关节")
    for a in g["animations"]:
        require(a["channels"] and a["samplers"], "空动画")
        for s in a["samplers"]:
            require(all(g["accessors"][s[k]]["count"] for k in ["input","output"]), "无关键帧")
    return dict(**counts, animationNames=[a.get("name","") for a in g["animations"]],
                materialNames=[g["materials"][i].get("name","") for i in sorted(used_materials)])


def checked_path(folder, item, expected):
    require(item.get("file") == expected, f"路径与登记槽位不符，预期 {expected}")
    p = (folder / expected).resolve()
    require(p.is_relative_to(folder.resolve()) and p.is_file(), f"文件缺失或越界 {expected}")
    require(p.stat().st_size == item["bytes"] and sha(p) == item["sha256"], "大小或 SHA-256 不匹配")
    return p


def check_model(folder, model):
    p = checked_path(folder, model, "完整模型.glb")
    require(model.get("source") == "卡达完整文件 全部动画"
            and model.get("removeHiddenMeshes") is False, "完整导出设置缺失")
    actual = inspect_glb(p)
    require(all(model.get(k) == v for k, v in actual.items()), "GLB 结构或动作清单与档案不符")
    parts = model.get("siteParts", [])
    require(model.get("partsVerified") is True and parts and
            all(part["name"] in actual["materialNames"] for part in parts), "网页部件未全部对应")
    return actual


def run(*args):
    proc = subprocess.run([ff.get_ffmpeg_exe(), "-nostdin", "-loglevel","error","-xerror",
                           "-threads","3",*map(str,args)], capture_output=True, timeout=300)
    require(proc.returncode == 0, "视频解码或裁剪失败 " + proc.stderr.decode("utf8","replace")[:200])
    return proc.stdout


class BlankVideo(ValueError):
    """影片解码成功，但没有足够的可见画面。"""


def metadata(path):
    with closing(ff.read_frames(str(path))) as reader:
        m=next(reader)
        # 回城收尾、复活等动作允许从画外入场。可见性在成片上检查。
        require(next(reader, None) is not None, "视频无可解码帧")
    return dict(size=list(m["source_size"]),fps=m["fps"],duration=m["duration"],codec=m["codec"])


def vertical_edge_hits(path, *, bottom=False):
    """逐帧查 1080p 上缘或下缘，补足 15 fps 抽样间隔。"""
    edge="ih-8" if bottom else "0"
    raw=run("-i",path,"-map","0:v:0","-vf",f"crop=1920:8:0:{edge}","-fps_mode","passthrough",
            "-threads","1","-pix_fmt","rgb24","-f","rawvideo","-")
    stride=1920*8*3
    require(raw and len(raw)%stride==0,"边缘解码不完整")
    hits=[]
    for offset in range(0,len(raw),stride):
        im=Image.frombytes("RGB",(1920,8),raw[offset:offset+stride])
        if any(hi-lo>40 for lo,hi in im.getextrema()):
            hits.append(offset//stride)
    return hits


def top_edge_hits(path):
    return vertical_edge_hits(path)


def video(path, seconds, *, samples=None):
    m=metadata(path)
    require(m["size"] == [1920,1080] and m["fps"] > 0 and m["duration"] > 0, f"非有效 1080p {m}")
    if seconds==0:
        require(m["duration"] == 1.0 and m["fps"] == 60, "录制成片应为一秒 60 帧")
    else:
        require(m["duration"] >= seconds - max(0.08,seconds*.03), f"疑似导出中断 {seconds} -> {m['duration']}")
    # 全片解码，抽样检查背景和边缘。网页特效也可能触边，保留记录。
    frames=run("-i",path,"-map","0:v:0","-vf","fps=15,scale=160:90",
               "-threads","1","-pix_fmt","rgb24","-f","rawvideo","-")
    size=160*90*3
    require(frames and len(frames)%size == 0, "视频抽样解码不完整")
    hits=visible=0
    first=None
    for offset in range(0,len(frames),size):
        im=Image.frombytes("RGB",(160,90),frames[offset:offset+size])
        if max(ImageStat.Stat(im).stddev)>2:
            if first is None: first=offset//size
            visible+=1
        edges=[im.crop(b) for b in [(0,0,160,2),(0,88,160,90),(0,0,2,90),(158,0,160,90)]]
        sides="".join(side for side,edge in zip("上下左右",edges)
                      if any(hi-lo>65 for lo,hi in edge.getextrema()))
        if samples is not None:
            samples.append((sides,im))
        if sides:
            hits+=1
    count=len(frames)//size
    if visible < min(2,count):
        raise BlankVideo(f"可见画面不足（{visible}/{count} 个抽样帧），需核对镜头、部件与动作状态")
    m.update(edgeFrames=hits,checkedFrames=count,visibleFrames=visible,firstVisibleSample=first)
    return m


def one_second(raw, output):
    m=metadata(raw)
    w,h=m["size"]
    require(1920 <= w <= 1928 and 1080 <= h <= 1088 and m["duration"] >= 1, f"录制规格异常 {m}")
    run("-y","-i",raw,"-an","-vf","crop=1920:1080,fps=60","-frames:v","60",
        "-c:v","libx264","-threads","4","-crf","15","-preset","fast","-pix_fmt","yuv420p",
        "-movflags","+faststart",output)
    return m
