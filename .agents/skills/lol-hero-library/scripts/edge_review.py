"""导出期间的触边取证。只放行有连续画面证据的例外，其余候选继续调整镜头。"""
import json
import re
import tempfile
from pathlib import Path

import numpy as np
from media import require, run, sha
from project_paths import REPORTS

ALLOWED = {"回城光柱", "阴影", "正常画外入场"}
_confirmed = REPORTS / "触边确认.json"
MANUAL = json.loads(_confirmed.read_text("utf8")) if _confirmed.is_file() else {}


class UnresolvedEdge(ValueError):
    """所有镜头均未提供可验收的候选。"""


def accepted(clip):
    if not clip.get("edgeFrames"):
        return True
    review = clip.get("edgeReview") or {}
    if not (clip.get("sha256") and review.get("sha256") == clip["sha256"]
            and review.get("edgeFrames") == clip["edgeFrames"] and review.get("reasons")):
        return False
    # 逐片复核结论只适用于登记的成片，不能用于自动放行重采候选。
    if review.get("manual"):
        return bool(clip.get("name") and clip.get("file") and review.get("note")
                    and review.get("evidence") and review.get("action") == clip["name"]
                    and review.get("file") == clip["file"] and MANUAL.get(clip["sha256"]) == review)
    return set(review["reasons"]) <= ALLOWED


def segments(samples):
    groups = []
    latest = {}
    for i,(sides,_) in enumerate(samples):
        for side in sides:
            if side in latest and latest[side][1] == i-1:
                latest[side][1] = i
            else:
                latest[side] = [i,i,side]
                groups.append(latest[side])
    return groups


def inward(im, side):
    a = np.asarray(im, dtype=np.int16)
    return {"上":a, "下":a[::-1], "左":a.transpose(1,0,2),
            "右":a[:,::-1].transpose(1,0,2)}[side]


def foreground(a):
    # 取两角的背景色，不让正中的光柱或人物影响基线。
    bg = np.median(np.concatenate((a[:3,:8],a[:3,-8:])),axis=(0,1))
    return np.abs(a-bg).max(axis=2) > 40


def beam(a):
    # 回城顶部须为居中的连续亮柱，整条边都不能另有暗色物体。
    mask = foreground(a)[:18]
    y,x = np.where(mask[:2])
    return bool(x.size and abs(x-80).max() <= 20 and np.diff(np.unique(x)).max(initial=0) <= 3
                and a[:2][y,x].max(axis=1).min() >= 190
                and mask[:,60:101].any(axis=1).all()
                and mask[:,60:101].sum(axis=0).max() >= 15)


def shadow(a):
    # 只接受地面上柔和、宽且近中性的暗化。窄、深色或边缘锐利的武器不豁免。
    strip = a[:5]
    mask = foreground(a)[:5]
    pixels = strip[mask]
    return bool(mask[0].sum() >= 10 and pixels.min() >= 128 and pixels.max() <= 198
                and np.ptp(pixels,axis=1).max() <= 12
                and np.abs(np.diff(strip,axis=1)).max() <= 32
                and np.abs(np.diff(strip,axis=0)).max() <= 32)


def entering(samples, start, end, side, first):
    # 首次可见时从一侧进入，随后主体向内移动并稳定留在画内。
    if len(side) != 1 or start > first+1 or end-start > 10 or end+5 >= len(samples):
        return False
    positions = []
    for i in (start, end+2, end+5):
        a = inward(samples[i][1],side)
        y,x = np.where(foreground(a) & (a.max(axis=2) < 185))
        if x.size < 15 or np.ptp(x) > a.shape[1]*.55:
            return False
        positions.append((np.median(y),y.min(),y.max()))
    initial, middle, final = positions
    return bool(initial[1] <= 1 and initial[0] < len(a)*.30
                and initial[2] < len(a)*.58 and middle[1] > 1 and final[1] > 3
                and middle[0] > initial[0] and final[0] >= initial[0]+6
                and not any(s for s,_ in samples[end+1:end+6]))


def classify(name, samples, group, first):
    start,end,sides = group
    frames = samples[start:end+1]
    if sides == "上" and re.search("recall", name, re.I) and all(
            beam(inward(im,"上")) for _,im in frames):
        return "回城光柱"
    if all(shadow(inward(im,sides)) for _,im in frames):
        return "阴影"
    if (first > 0 or re.search(r"respawn|recall|revive|入场|复活",name,re.I)) and entering(
            samples,start,end,sides,first):
        return "正常画外入场"
    return "疑似裁切"


def inspect_edges(src, meta, samples, name, root):
    require(len(samples) == meta["checkedFrames"] and
            sum(bool(s) for s,_ in samples) == meta["edgeFrames"] > 0, "触边样本不完整")
    root.mkdir(parents=True,exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=root,prefix=f'{meta["cameraWheel"]}-'))
    groups = segments(samples)
    # 与检测使用同一 fps 过滤器，按抽样序号取图，避免快速动作按秒跳转时错帧。
    indices = sorted({i for a,b,_ in groups for i in
                      (max(0,a-2),a,(a+b)//2,b,min(len(samples)-1,b+2))})
    select = "+".join(f"eq(n\\,{i})" for i in indices)
    run("-i",src,"-map","0:v:0","-vf",f"fps=15,select={select},scale=960:540",
        "-fps_mode","passthrough","-q:v","2","-threads","1","-start_number","0",folder/"%05d.jpg")
    shots = {}
    for number,i in enumerate(indices):
        path = folder/f"{number:05d}.jpg"
        require(path.is_file() and path.stat().st_size, "触边截图缺失")
        target = folder/f"帧{i:05d}_{i/15:.3f}s.jpg"
        path.rename(target)
        shots[i] = target.name
    events = []
    for group in groups:
        a,b,sides = group
        reason = classify(name,samples,group,meta["firstVisibleSample"])
        events.append(dict(start=round(a/15,3),end=round(b/15,3),sides=sides,
                           shot=shots[(a+b)//2],reason=reason))
    record = dict(sha256=sha(src),edgeFrames=meta["edgeFrames"],
                  reasons=sorted({e["reason"] for e in events}),evidence=str(folder))
    (folder/"判定.json").write_text(json.dumps(dict(record,action=name,events=events,
        cameraWheel=meta["cameraWheel"],shots=shots),ensure_ascii=False,indent=2),encoding="utf8")
    return record
