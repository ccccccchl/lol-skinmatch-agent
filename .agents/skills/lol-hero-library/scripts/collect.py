# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["playwright==1.58.0","imageio-ffmpeg==0.8.2","pillow==13.0.0","moderngl==5.13.0","numpy==2.5.5"]
# ///
import sys, os, json, time, csv, re, shutil, argparse, msvcrt, tempfile, io
from pathlib import Path
from datetime import datetime
from playwright.sync_api import sync_playwright
from project_paths import ROOT, LIB, RUNTIME, REPORTS
from khada import Viewer, roster, playback_name, idle_fallback, in_transition
from media import BlankVideo, sha, require, one_second, video, inspect_glb, top_edge_hits, vertical_edge_hits
from edge_review import UnresolvedEdge, accepted, inspect_edges
import six_views

INDEX=RUNTIME/"站点目录.json"
STOP=RUNTIME/"暂停采集.txt"
LOG=RUNTIME/"运行日志.txt"
STATE=RUNTIME/"状态.json"
view_errors={}

def now(): return datetime.now().isoformat(timespec="seconds")

def log(*args):
    line=now()+" "+" ".join(map(str,args))
    with LOG.open("a",encoding="utf8") as f: print(line,file=f)
    print(line,flush=True)

def write(p,data):
    tmp=p.with_suffix(p.suffix+".tmp")
    tmp.write_text(data,encoding="utf8")
    for i in range(6):
        try:
            tmp.replace(p)
            return
        except PermissionError:
            if i==5: raise
            time.sleep(.1)

def put(p,d): write(p,json.dumps(d,ensure_ascii=False,indent=2))

def load(p): return json.loads(p.read_text("utf8"))

_confirmed = REPORTS/"无可见动画.json"
_no_animation = {(row["skinId"],row["name"],row["modelSHA256"]):row
                 for row in (load(_confirmed) if _confirmed.is_file() else [])}

def video_exclusion(d,c):
    # 形态的重复动作登记在对应档案中，不与原皮共用豁免。
    if "file" in c: return None
    if "formKey" in d:
        row=c.get("modelOnly")
        model=d.get("model",{})
        names=model.get("animationNames",[])
        if (isinstance(row,dict) and row.get("category")=="仅保留模型动作"
                and row.get("reason") and row.get("modelSHA256")
                and row["modelSHA256"]==model.get("sha256")
                and all(row.get(k)==d[k] for k in ("skinId","formKey"))
                and row.get("name")==c["name"] and row.get("animation") in names
                and row.get("duplicateOf") in names and row["duplicateOf"]!=row["animation"]
                and key(row["animation"])==key(c["name"])):
            return row
        return None
    return _no_animation.get((d.get("skinId"),c["name"],d.get("model",{}).get("sha256")))

def no_animation(d,c):
    row=video_exclusion(d,c)
    return row["reason"] if row else None

def exclusion_category(d,c):
    row=video_exclusion(d,c)
    return row.get("category","无可见动画") if row else None

def clean(text):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",text).strip(". ")[:88] or "clip"

def directory(h):
    base=LIB/(h["skinId"]+"_"+clean(h["title"]))
    if "formKey" not in h: return base
    require(re.fullmatch("[a-z][a-z0-9]*", h["formKey"]), "形态键无效")
    return base/("关联实体" if h.get("assetKind")=="companion" else "形态")/h["formKey"]

def asset_key(h):
    return h["skinId"]+("_"+h["formKey"] if "formKey" in h else "")

def same_asset(d,h):
    return all(d.get(k)==h.get(k) for k in
               ("skinId","url","slug","title","formKey","siteLabel","alias","assetKind"))

def report():
    REPORTS.mkdir(exist_ok=True)
    totals=[0,0,0,0,0]
    view_sets=0
    summary,missing=io.StringIO(),io.StringIO()
    aliases=io.StringIO()
    redirects=csv.writer(aliases)
    redirects.writerow(["原皮ID","称号","入口名称","实际播放","文件"])
    a,b=csv.writer(summary),csv.writer(missing)
    forms=any("formKey" in h for h in heroes.values())
    a.writerow(["原皮ID","称号","英雄","完整GLB","GLB动画数","网站动作数","通过视频","一秒录制","失败","进度","原皮页面","六视图","无可见动画","辅助骨骼动画"]+
               (["仅保留模型动作"] if forms else []))
    total_no_animation=total_auxiliary=total_model_only=0
    b.writerow(["原皮ID","称号","项目","状态","原因","原皮页面"])
    for h in heroes.values():
        title=h["title"]+(" · "+h["formName"] if h.get("formKey") else "")
        p=directory(h)/"档案.json"
        d=load(p) if p.exists() else {}
        clips=d.get("clips",[])
        model=d.get("model",{})
        ok=sum("file" in c and "edgeFrames" in c for c in clips)
        rec=sum(c.get("seconds")==0 and "file" in c for c in clips)
        categories=[exclusion_category(d,c) for c in clips]
        excluded=len(clips)-categories.count(None)
        invisible=categories.count("无可见动画")
        auxiliary=categories.count("辅助骨骼动画")
        model_only=categories.count("仅保留模型动作")
        total_model_only+=model_only
        total_auxiliary+=auxiliary
        total_no_animation+=invisible
        bad=sum("error" in c and not category for c,category in zip(clips,categories))
        ready=int("file" in model and model.get("partsVerified",False))
        for i,n in enumerate([ready,len(clips),ok,rec,int(bool(clips))]): totals[i]+=n
        def note(label,status,error=""):
            b.writerow([h["skinId"],title,label,status,error,h["url"]])
        if not ready: note("完整 GLB","失败" if model.get("error") else "待采或待复核",model.get("error",""))
        views="待模型"
        if ready:
            try:
                six_views.verify(p.parent,d,full=False)
                views="已生成"
                view_sets+=1
            except Exception as exc:
                reason=view_errors.get(asset_key(h))
                views="失败" if reason else ("待生成" if isinstance(exc,FileNotFoundError) else "待复核")
                note("六视图",views,reason or ("" if views=="待生成" else err(exc)))
        if not clips: note("网站动作列表","待核对",d.get("error",""))
        fallback=False
        for c,category in zip(clips,categories):
            if category: continue
            if c.get("redirect"): redirects.writerow([h["skinId"],title,c["name"],c["redirect"],c.get("file","")])
            if "file" not in c or "edgeFrames" not in c: note(c["name"],"失败" if "error" in c else "待采",c.get("error",""))
            elif not accepted(c): note(c["name"],"画面待复核","触边原因未确认，需核对原片")
            if c.get("file") and idle_fallback(c,c.get("selected","")):
                fallback=True
                note(c["name"],"播放待复核","录入时子动作显示待机，请核实是否包含目标动作")
        for label in d.get("unmatched",[]): note(label,"模型动作待比对","站点列表与 GLB 名称不一致")
        status=d.get("error") or ("已采完" if ready and views=="已生成" and clips and ok+excluded==len(clips) and not d.get("unmatched") and all(accepted(c) for c in clips) else "待补或待核对")
        if fallback and status=="已采完": status="待补或待核对"
        a.writerow([h["skinId"],title,d.get("name",""),"已验" if ready else "未通过",
                    model.get("animations",""),len(clips) or "",ok,rec,bad,status,h["url"],views,invisible,auxiliary]+
                   ([model_only] if forms else []))
    for name,stream in [("采集进度",summary),("缺项清单",missing),("动作跳转",aliases)]:
        try: write(REPORTS/(name+".csv"),"\ufeff"+stream.getvalue())
        except PermissionError: log("表格被占用",name)
    return dict(heroes=len(heroes),models=totals[0],listedHeroes=totals[4],listedVideos=totals[1],
                videos=totals[2],oneSecond=totals[3],viewSets=view_sets,
                noAnimation=total_no_animation,auxiliaryAnimation=total_auxiliary,
                **({"modelOnly":total_model_only} if forms else {}))

class Halt(Exception): pass

def checkpoint(current):
    if STOP.exists(): raise Halt("已按暂停文件停止")
    if shutil.disk_usage(ROOT).free < 12*1024**3: raise Halt("剩余空间不足 12 GiB")
    totals=report()
    put(STATE,dict(time=now(),pid=os.getpid(),current=current,**totals))

def err(e): return str(e).split("Call log:")[0].strip()[:360]

def key(s): return re.sub(r"[\s_.-]","",s.casefold().removesuffix(".anm"))

def priority(c,initial):
    s=c['name'].lower()
    if s=="初始姿势":return 0
    if s in [i.lower() for i in initial]:return 1
    if re.fullmatch(r"(attack ?\d+|crit|spell ?[1-4]|dance|passive)",s):return 2
    if re.search("dance|attack|spell|passive|idle|crit",s):return 3
    return 4

def overhead_clip(sid,c):
    # 蜘蛛的升空、悬停、落地跨越 12 个模型单位，常规角度会在两次抽样间飞出画面。
    return sid=="60000_spider" and c["name"] in {"Ult C","Ult D","Ult E"}

def vertical_camera(sid,name):
    # 俯角拖动量、画面下移量、缩放候选。只匹配升空、落地和抛武器的入口。
    if sid in {"77000_q","77000_w","77000_e","77000_r"}:
        if name=="Recall": return 109,83,[1200,1240,1280]
        if name=="Recall Winddown": return 83,85,[1170,1210,1250]
    if sid=="897000_allout":
        # Dance 完整入口的最后一帧武器重新出现，比单独的起手需要更多上方留白。
        if name=="Dance": return -102,140,[1440,1520,1600]
        if name=="Dance In": return 0,92,[1100,1160,1220]
    if (sid=="200000_true" and name in {"Recall","Recall02"}) or (
            sid=="266000_worldender" and name in {"Recall","Recall Default"}):
        # 升空末段在常规俯角下仍会出画，沿用原皮的回城视角。
        return 83,85,[1170,1220,1280]
    return None

def export_clip(v,i,c,tmp,label,logger,sid,*,after_zoom=None):
    camera=vertical_camera(sid,c["name"])
    if camera: v.tilt(camera[0])
    try:
        return _export_clip(v,i,c,tmp,label,logger,sid,after_zoom,camera)
    finally:
        if camera: v.tilt(0)

def _export_clip(v,i,c,tmp,label,logger,sid,after_zoom,camera):
    overhead=overhead_clip(sid,c)
    if overhead: v.overhead()
    # 凯隐的旋涡沿地面向外展开。沿用原皮平视角度，避免在常规俯角下超出上下边缘。
    kayn=sid in {"141000","141000_assassin","141000_slayer"}
    vortex=kayn and c["name"]=="Transform Assassin"
    if kayn: v.tilt(-60 if vortex else 0)
    seconds,active=v.select(i)
    shown=playback_name(active)
    recording=seconds==0
    zooms=([145,320] if recording else [270]) + [450,620,810,1000,1200]
    if overhead: zooms=[885,925,975,1025]
    if vortex: zooms=[1320,1400,1480]
    belveth=sid=="200000_true" and c["name"] in {"Death","Recall","Recall02"}
    if belveth and c["name"]=="Death": zooms=[1410,1530,1640]
    if camera: zooms=camera[2]
    if after_zoom is not None:
        zooms=[z for z in zooms if z > after_zoom]
        if not zooms:
            raise UnresolvedEdge("已尝试全部镜头，需调整构图")
    evidence=None
    for zoom in zooms:
        v.frame(zoom)
        if camera: v.shift_y(camera[1])
        try:
            seconds,active=v.ready(i,shown)
            require((seconds==0)==recording, "镜头调整后动作的录制模式发生变化")
            src=tmp/"export.mp4"
            original=v.download(seconds,src)
            end_seconds,end_active=v.snapshot(i,shown)
        finally:
            # 反向平移须在下一次缩放之前进行，避免偏移累加。
            if camera: v.shift_y(-camera[1])
        require(end_seconds==seconds, f"导出期间时间轴变化 {seconds} → {end_seconds}，待复核")
        require(not in_transition(c,end_active),"导出结束时仍在播放起势，待复核")
        meta=dict(original=original,seconds=seconds,selected=active,source="卡达原生导出 MP4",cameraWheel=zoom)
        if overhead: meta["cameraAngle"]="俯视"
        if vortex: meta["cameraTiltDrag"]=-60
        if camera: meta.update(cameraTiltDrag=camera[0],cameraPanY=camera[1])
        if end_active!=active: meta["selectedEnd"]=end_active
        if seconds==0:
            cut=tmp/"one.mp4"
            meta.update(raw=one_second(src,cut),source="卡达录制 MP4，截取一秒")
            src=cut
        samples=[]
        try:
            meta.update(video(src,seconds,samples=samples))
        except BlankVideo as exc:
            logger(label,"镜头",zoom,err(exc))
            if zoom==zooms[-1] and not evidence: raise
            continue
        if meta["edgeFrames"]:
            record=inspect_edges(src,meta,samples,c["name"],RUNTIME/"触边复核"/sid/f"{i+1:03}")
            evidence=record["evidence"]
            meta["edgeReview"]=record
            passed=accepted(dict(meta,sha256=sha(src)))
            logger(label,"镜头",zoom,"触边",meta["edgeFrames"],"、".join(record["reasons"]),
                   "可保留" if passed else "不通过",evidence)
            if not passed: continue
        if camera and sid=="897000_allout":
            hits=top_edge_hits(src)
            if hits:
                logger(label,"镜头",zoom,"抛武器上缘需复核，帧号",hits)
                continue
        if belveth or (sid=="266000_worldender" and camera):
            hits=vertical_edge_hits(src,bottom=c["name"]=="Death")
            if hits:
                logger(label,"镜头",zoom,"升降动作触边，帧号",hits)
                continue
        meta["lastCameraWheel"]=zoom
        rel=f"动作/{i+1:03}_{clean(c['name'])}.mp4"
        if c["name"]!=shown: meta["redirect"]=shown
        return src,rel,meta
    raise UnresolvedEdge(f"触边重采未达标，未入库，需调整构图。证据 {evidence}")

def collect(browser,h,models_only,blocked):
    folder=directory(h)
    folder.mkdir(parents=True,exist_ok=True)
    archive=folder/"档案.json"
    d=load(archive) if archive.exists() else dict(h)
    require(same_asset(d,h), "档案身份不符")
    asset=asset_key(h)
    title=h["title"]+(" · "+h["formName"] if h.get("formKey") else "")
    def save(): put(archive,d)
    def generate_views():
        if STOP.exists(): raise Halt("已按暂停文件停止")
        if shutil.disk_usage(ROOT).free < 12*1024**3: raise Halt("剩余空间不足 12 GiB")
        if not (folder/"六视图"/six_views.MANIFEST).exists():
            checkpoint(title+" / 六视图")
        try:
            require(all(d[k]==h[k] for k in ("skinId","url","slug","title")), "档案身份不符")
            outcome=six_views.ensure(folder,d)
            view_errors.pop(asset,None)
            if outcome=="已生成": log(title,"六视图",outcome)
        except Exception as exc:
            view_errors[asset]=err(exc)
            log(title,"六视图失败",err(exc))
    def valid(item):
        if not item.get("file"):return False
        p=folder/item['file']
        if not p.is_file() or p.stat().st_size!=item["bytes"] or sha(p)!=item["sha256"]:
            item.pop('file')
            item["error"]="原文件缺失或校验值不匹配"
            save()
            return False
        if "seconds" not in item: return True
        # 历史触边文件交由复核，不凭计数覆盖原片。
        return "edgeFrames" in item
    def skip(i,c):
        return (asset,i) in blocked or no_animation(d,c) or valid(c)
    model_ok=valid(d.get("model",{})) and d["model"].get("partsVerified",False)
    if model_ok: generate_views()
    if model_ok and d.get("clips") and (models_only or all(skip(i,c) for i,c in enumerate(d["clips"]))): return
    checkpoint(title+" 打开原皮页")
    page=browser.new_page(locale="zh-CN",viewport={"width":1401,"height":900},accept_downloads=True)
    page.set_default_timeout(12000)
    try:
        v=Viewer(page,h)
        if model_ok and h.get("formKey"):
            require(v.parts()==d["model"]["siteParts"],"形态部件或显隐已变化，保留原档案待复核")
        d.update(h)
        d.pop("error",None)
        d["initial"]=v.initial
        old=d.get("clips",[])
        if old:
            require([c["name"] for c in old]==[c["name"] for c in v.clips],"网站动作列表变化，保留原文件待复核")
        else:
            d["clips"]=v.clips
        save()
        log(title,h["name"],len(v.clips),"个网站动作")
        with tempfile.TemporaryDirectory(dir=RUNTIME,prefix=".download-") as temp:
            tmp=Path(temp)
            def commit(src,rel,meta):
                dest=folder/rel
                meta.update(file=rel,sha256=sha(src),bytes=src.stat().st_size,time=now())
                require(accepted(meta),"候选视频与触边判定不匹配")
                dest.parent.mkdir(exist_ok=True)
                if dest.exists() and rel not in [c.get('file') for c in d["clips"]] and rel!=d.get("model",{}).get("file"):
                    bak=dest.with_suffix(dest.suffix+".old-"+str(time.time_ns()))
                    dest.rename(bak)
                src.replace(dest)
                return meta
            if not model_ok:
                try:
                    src=tmp/"full.glb"
                    original=v.model(src)
                    meta=inspect_glb(src)
                    try:
                        parts=v.parts()
                        absent=[part["name"] for part in parts if part["name"] not in meta["materialNames"]]
                        meta.update(siteParts=parts,partsVerified=not absent)
                        if absent: meta.update(error="GLB 未匹配网页部件 "+str(absent))
                    except Exception as e:
                        meta.update(partsVerified=False,error="无法核对部件 "+err(e))
                    meta.update(original=original,source="卡达完整文件 全部动画",removeHiddenMeshes=False,
                                note="GLB 不保证包含网页运行时的粒子特效，需结合视频核对")
                    rel="完整模型.glb" if meta["partsVerified"] else "待核对模型.glb"
                    d["model"]=commit(src,rel,meta)
                    if "error" in meta: log(h["title"],meta["error"])
                    log(h["title"],"GLB",meta["animations"],"段动画",meta["bytes"])
                except Exception as e:
                    d["model"]={"error":err(e)}
                    log(h["title"],"模型失败",err(e))
                save()
                if d["model"].get("partsVerified"): generate_views()
            labels={key(c['name']) for c in d["clips"]}
            d["unmatched"]=[a for a in d['model'].get("animationNames",[]) if key(a) not in labels]
            save()
            if models_only or (h.get("formKey") and not d['model'].get('partsVerified')): return
            failures=0
            def order(i):
                return overhead_clip(asset,v.clips[i]),priority(v.clips[i],v.initial)
            for i in sorted(range(len(v.clips)),key=order):
                c=d["clips"][i]
                if skip(i,c): continue
                label=title+" / "+c['name']
                checkpoint(label)
                try:
                    src,rel,meta=export_clip(v,i,c,tmp,label,log,asset)
                    saved=commit(src,rel,meta)
                    for field in ("redirect","selectedEnd","raw","edgeReview"):
                        c.pop(field,None)
                    c.update(saved)
                    c.pop('error',None)
                    failures=0
                    log(label,"通过",meta["size"],meta["duration"])
                except UnresolvedEdge as exc:
                    blocked.add((asset,i))
                    c["error"]=err(exc)
                    failures=0
                    log(label,"待处理",err(exc))
                except Exception as e:
                    c["error"]=err(e)
                    failures+=1
                    log(label,"失败",err(e))
                save()
                if failures>=3:raise ValueError("连续三个动作失败，稍后重试")
    except Halt:raise
    except Exception as e:
        d["error"]=err(e)
        save()
        raise
    finally:
        page.close()

def run(args):
    global heroes
    LIB.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True,args=[
            "--disable-background-timer-throttling","--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows"])
        try:
            page=browser.new_page(locale="zh-CN")
            heroes=roster(page)
            page.close()
            put(INDEX,heroes)
            log("卡达默认原皮",len(heroes))
            checkpoint("核对已有素材")
            selected=[heroes[s] for s in args.sid] if args.sid else list(heroes.values())
            selected.sort(key=lambda h:h["skinId"]!="103000")
            # 先跑阿狸验证特效，再给所有英雄获取完整模型和动作目录，最后补视频。
            tasks=[(h,False) for h in selected[:1]]+[(h,True) for h in selected[1:]]
            tasks+=[(h,False) for h in selected[1:]]
            errors=0
            blocked=set()
            for h,model_pass in tasks+[(h,False) for h in selected]:
                try:
                    collect(browser,h,model_pass,blocked)
                    errors=0
                except Halt:raise
                except Exception as e:
                    log(h["title"],"页面异常",err(e))
                    errors+=1
                    if errors>=5: raise Halt("连续五个页面异常，暂停")
                    time.sleep(3)
            checkpoint("本轮结束，请核对缺项清单")
            log("本轮结束",report())
        except Exception as e:
            log("停止",err(e))
            if "heroes" in globals():
                put(STATE,dict(time=now(),current="已停止 "+err(e),**report()))
            if not isinstance(e,Halt): raise
        finally:
            browser.close()

if __name__=="__main__":
    cli=argparse.ArgumentParser(description="卡达网站原皮全动作采集")
    cli.add_argument("--sid",nargs="+",help="只采指定原皮 ID")
    args=cli.parse_args()
    RUNTIME.mkdir(exist_ok=True)
    with (RUNTIME/".lock").open("a+b") as lock:
        lock.seek(0)
        try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError: sys.exit("已有采集进程正在运行")
        run(args)

