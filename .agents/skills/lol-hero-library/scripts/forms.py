# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["playwright==1.58.0","imageio-ffmpeg==0.8.2","pillow==13.0.0","moderngl==5.13.0","numpy==2.5.5"]
# ///
"""按已核对的原皮形态入口补采。与基准采集共用锁、暂停标志和验收逻辑。"""
import argparse
import msvcrt
import sys
import subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright

sys.dont_write_bytecode=True
import collect as c
from library import verify, emit, resolve
from project_paths import FORM_DESIGN, RUNTIME, ROOT
from media import require

# 只收录现行主体。末列为空表示在原皮页切换形态，图标文件名不是 alias。
OPTIONS = [
    ("nidalee","cougar","Cougar","nidaleecougar"),
    ("elise","spider","Spider","elisespider"),
    ("gnar","mega","Mega","gnarbig"),
    ("shyvana","dragon","Dragon","shyvanadragon"),
    ("kled","foot","Dismounted Kled","kledrider"),
    ("swain","demon","Demon","swaindemonform"),
    ("anivia","egg","Eggnivia","aniviaegg"),
    ("kogmaw","detonate","Death","kogmawdead"),
    ("zac","split","Bloblet","zacrebirthbloblet"),
    ("kayn","assassin","Shadow Assassin",""),
    ("kayn","slayer","Rhaast",""),
    ("kayle","stage1","Lvl. 6",""),
    ("kayle","stage2","Lvl. 11",""),
    ("kayle","stage3","Lvl. 16",""),
    ("rell","armor","Dismounted",""),
    ("udyr","q","Q",""),("udyr","w","W",""),("udyr","e","E",""),("udyr","r","R",""),
    ("ksante","allout","Ult",""),
    ("briar","frenzy","Frenzy",""),
    ("belveth","true","Ult",""),
    ("aatrox","worldender","ult",""),
    ("drmundo","overdose","Ult",""),
    ("evelynn","shade","Shadow",""),
]
WORK=RUNTIME/"形态补采"

def targets(roster):
    rules=[line.split("|",9) for line in (FORM_DESIGN/"形态规则.psv").read_text("utf8").splitlines()[1:] if line]
    names={(r[0].lower(),r[2]):r[3] for r in rules if r[4]!="动态"}
    by_slug={h["slug"]:h for h in roster.values()}
    result={}
    for slug,key,label,alias in OPTIONS:
        h=by_slug[slug].copy()
        require(h["url"]=="https://3d.buguoguo.cn/model-viewer?id="+h["skinId"],"原皮地址不符")
        h.update(formKey=key,formName=names[slug,key],siteLabel=label)
        if alias:
            h.update(alias=alias,url=h["url"]+"&alias="+alias)
        result[c.asset_key(h)]=h
    require(len(result)==len(OPTIONS),"形态 ID 重复")
    return result

def refresh():
    script=FORM_DESIGN/"生成清单.py"
    if script.exists():
        run=subprocess.run([sys.executable,"-B",str(script)],cwd=ROOT,capture_output=True,text=True)
        if run.returncode: c.log("形态索引刷新失败",run.stderr[-300:])

def sample_actions(h,archive):
    names={"初始姿势","Attack1","Spell1","Dance",*archive["initial"]}
    return {(c.asset_key(h),i) for i,clip in enumerate(archive["clips"]) if clip["name"] not in names}

def run(items,models,valor=False):
    global WORK
    if valor: WORK=RUNTIME/"华洛补采"
    WORK.mkdir(exist_ok=True)
    c.REPORTS=c.REPORTS/WORK.name
    c.LOG=WORK/"运行日志.txt"
    c.STATE=WORK/"状态.json"
    c.put(WORK/"队列.json",items)
    blocked=set()
    try:
        c.checkpoint("准备形态补采")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel="chrome",headless=True,args=[
                "--disable-background-timer-throttling","--disable-renderer-backgrounding",
                "--disable-backgrounding-occluded-windows"])
            try:
                failures=0
                for phase in (["models"] if models else ["models","samples","videos","retry"]):
                    only=phase=="models"
                    for h in items:
                        sample=phase=="samples"
                        if sample and h.get("alias") not in ("nidaleecougar","elisespider"): continue
                        try:
                            skipped=set()
                            if not only:
                                archive=c.directory(h)/"档案.json"
                                previous=c.load(archive) if archive.exists() else {}
                                if previous.get("clips") and all("file" in clip or c.video_exclusion(previous,clip)
                                                                 for clip in previous["clips"]):
                                    continue
                                if sample:
                                    if not previous.get("clips"): continue
                                    skipped=sample_actions(h,previous)
                            work=blocked | skipped
                            try:
                                c.collect(browser,h,only,work)
                            finally:
                                blocked.update(work-skipped)
                            failures=0
                        except c.Halt: raise
                        except Exception as exc:
                            c.log(h["slug"],h["formKey"],"页面异常",c.err(exc))
                            failures+=1
                            if failures>=5: raise c.Halt("连续五个页面异常")
                        if not valor and phase in ("videos","retry"): refresh()
                    if not valor and phase in ("models","samples"): refresh()
            finally:
                browser.close()
        c.checkpoint("形态补采结束，请核对缺项清单")
        c.log("本轮结束",c.report())
    except c.Halt as exc:
        c.put(c.STATE,dict(time=c.now(),current="已停止 "+c.err(exc),**c.report()))
        c.log("停止",c.err(exc))
        sys.exit(1)
    except Exception as exc:
        c.put(c.STATE,dict(time=c.now(),current="已停止 "+c.err(exc),**c.report()))
        c.log("停止",c.err(exc))
        raise

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["verify","collect","models","resolve"])
    parser.add_argument("heroes",nargs="*")
    parser.add_argument("--all-forms",action="store_true")
    parser.add_argument("--valor",action="store_true",help="单独处理奎因的伙伴华洛")
    parser.add_argument("--deep",action="store_true")
    args=parser.parse_intermixed_args()
    if sum([bool(args.heroes),args.all_forms,args.valor])!=1: parser.error("指定英雄、--all-forms 或 --valor")
    roster=c.load(c.INDEX)
    c.heroes=targets(roster)
    ids=roster if args.all_forms else resolve(roster,["quinn"] if args.valor else args.heroes)
    if args.valor:
        h=ids["133000"].copy()
        h.update(formKey="valor",formName="华洛",siteLabel="Valor",alias="quinnvalor",
                 assetKind="companion",url=h["url"]+"&alias=quinnvalor")
        c.heroes={c.asset_key(h):h}
    items=[h for h in c.heroes.values() if h["skinId"] in ids]
    require(args.all_forms or set(ids)=={h["skinId"] for h in items},"有英雄未登记形态入口")
    if args.mode=="resolve": emit(items); return 0
    if args.mode in ("collect","models"):
        require(not c.STOP.exists(),"已暂停，未改变暂停状态")
        with (RUNTIME/".lock").open("a+b") as lock:
            lock.seek(0)
            try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError: sys.exit("已有采集进程正在运行")
            run(items,args.mode=="models",args.valor)
    incomplete=0
    for h in items:
        try:
            row=verify(h,args.deep,args.mode=="models")
            if row["entries"]:
                clips=c.load(c.directory(h)/"档案.json")["clips"]
                row["distinct"]=len({v.get("redirect",v["name"]) for v in clips if v.get("file")})
            row["ok"]=not (row["missing"] or row["errors"] or row["review"])
        except Exception as exc:
            row=dict(ok=False,errors=[str(exc)])
        row.update(formKey=h["formKey"],siteLabel=h["siteLabel"],slug=h["slug"])
        incomplete+=int(not row["ok"])
        emit(row)
    emit(dict(checked=len(items),incomplete=incomplete))
    return int(bool(incomplete))

if __name__=="__main__": sys.exit(main())
