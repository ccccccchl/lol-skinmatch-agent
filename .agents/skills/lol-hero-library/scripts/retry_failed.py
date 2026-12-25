# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["playwright==1.58.0","imageio-ffmpeg==0.8.2","pillow==13.0.0","moderngl==5.13.0","numpy==2.5.5"]
# ///
"""只补主任务已经走过的失败视频。主进程继续独占全库报表和状态。"""
import argparse
import json
import msvcrt
import os
import shutil
import tempfile
from pathlib import Path

import collect as co
from library import read_archive, check_clip
from media import require, sha

work = co.RUNTIME / "失败重采"


def log(*parts):
    with (work / "日志.txt").open("a", encoding="utf8") as f:
        print(co.now(), *parts, file=f)


def form_label(h):
    return h["title"]+" · "+h["formName"]


def primary_alive(pid):
    # Windows 上 os.kill(pid, 0) 不能用于探活。只获取等待权限，不发送信号。
    import _winapi
    handle = _winapi.OpenProcess(0x00100000, False, pid)
    try:
        return _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT
    finally:
        _winapi.CloseHandle(handle)


def run(sid_filter=None,form=None,clip_name=None):
    roster = co.load(co.INDEX)
    order = sorted(roster, key=lambda sid: sid != "103000")
    state_path = co.STATE
    if form:
        import forms
        state_path = co.RUNTIME / "形态补采" / "状态.json"
        queued = co.load(state_path.with_name("队列.json"))
        roster = forms.targets(roster)
        order = [co.asset_key(h) for h in queued]
        require(len(set(order))==len(order) and all(roster.get(co.asset_key(h))==h for h in queued),
                "形态队列与登记入口不一致")
        sid_filter = f"{sid_filter}_{form}"
        require(sid_filter in order and clip_name,"请指定队列中的一个形态和一个动作")
    primary = co.load(state_path)["pid"]
    batch = work / co.now().replace(":", "-")
    batch.mkdir()

    def guard(sid=None):
        if co.STOP.exists() or (work / "暂停.txt").exists():
            raise co.Halt("已请求暂停")
        if shutil.disk_usage(work).free < 12 * 1024**3:
            raise co.Halt("剩余空间不足 12 GiB")
        state = co.load(state_path)
        current = state["current"].split(" / ")[0].removesuffix(" 打开原皮页")
        if form and (not primary_alive(primary) or " / " not in state["current"]
                     or co.load(state_path.with_name("队列.json")) != queued):
            raise co.Halt("形态任务已变化或不在视频阶段")
        pos = next((i for i,k in enumerate(order)
                    if (form_label(roster[k]) if form else roster[k]["title"]) == current), -1)
        if state.get("pid") != primary or pos < 0 or (sid and pos <= order.index(sid)):
            raise co.Halt("主进程或处理范围已变化，停止以免重复写入")
        return pos

    queue = {}
    eligible = order[:guard()]
    if sid_filter is not None:
        require(sid_filter in eligible,"目标不在主任务已走过的范围内")
        eligible = [sid_filter]
    for sid in eligible:
        h = roster[sid]
        d = read_archive(h, co.directory(h))
        if d.get("error") or not all(c.get("file") or c.get("error") or co.video_exclusion(d,c) for c in d["clips"]):
            continue
        items = [(i,c) for i,c in enumerate(d["clips"])
                 if c.get("error") and "file" not in c and not co.no_animation(d,c)]
        if form:
            items = [(i,c) for i,c in items if c["name"] == clip_name]
            require(len(items)==1,"指定动作不是唯一的无文件失败项")
        if items:
            queue[sid] = items
    require(not form or len(queue)==1,"目标形态尚未采完或存在整页异常")
    co.put(batch / "队列.json", queue)
    status = dict(pid=os.getpid(), primary=primary, batch=batch.name, heroes=len(queue),
                  total=sum(map(len,queue.values())), passed=0, failed=0, review=0)

    def update(current):
        co.put(work / "状态.json", dict(status, current=current, time=co.now()))

    def commit(h, i, original, src, rel, meta):
        folder = co.directory(h)
        path = folder / "档案.json"
        dest = folder / rel
        require(dest.resolve().is_relative_to(folder.resolve()), "目标越界")
        raw = path.read_bytes()
        d = json.loads(raw)
        require(co.same_asset(d,h) and d["clips"][i] == original, "条目已变化")
        c = d["clips"][i]
        for field in ("redirect","selectedEnd","raw","edgeReview"):
            c.pop(field,None)
        c.update(meta, file=rel, bytes=src.stat().st_size, sha256=sha(src), time=co.now())
        require(co.accepted(c),"候选视频与触边判定不匹配")
        del c["error"]
        tmp = batch / (h["skinId"] + ".json")
        co.put(tmp,d)
        guard(co.asset_key(h))
        src.rename(dest)  # Windows 下目标已存在时拒绝覆盖
        try:
            check_clip(folder, i+1, c, bool(form))
            require(path.read_bytes() == raw, "档案已被其他进程更新")
            tmp.replace(path)
        except Exception:
            dest.rename(src)
            raise

    log("开始",status)
    update("启动")
    page_errors = 0
    try:
        with co.sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome",headless=True,args=[
                "--disable-background-timer-throttling","--disable-renderer-backgrounding",
                "--disable-backgrounding-occluded-windows"])
            for sid, items in sorted(queue.items(), key=lambda pair: (
                    "选择未生效" not in pair[1][0][1]["error"], "空白" in pair[1][0][1]["error"])):
                guard(sid)
                h = roster[sid].copy()
                update(h["title"]+" 打开原皮页")
                page = browser.new_page(locale="zh-CN",viewport={"width":1401,"height":900},accept_downloads=True)
                page.set_default_timeout(12000)
                try:
                    d = read_archive(h, co.directory(h))
                    viewer = co.Viewer(page,h)
                    require(h["name"] == d["name"] and [x["name"] for x in viewer.clips] ==
                            [x["name"] for x in d["clips"]], "英雄或动作列表变化")
                    if form:
                        require(viewer.parts()==d["model"]["siteParts"],"形态部件或显隐变化")
                    page_errors = 0
                except Exception as exc:
                    page.close()
                    log(h["title"],"页面失败",co.err(exc))
                    status["failed"] += len(items)
                    page_errors += 1
                    if page_errors >= 5:
                        raise co.Halt("连续五个页面异常")
                    continue
                for i,c in items:
                    guard(sid)
                    label = h["title"]+" / "+c["name"]
                    update(label)
                    with tempfile.TemporaryDirectory(dir=batch) as td:
                        tmp = Path(td)
                        try:
                            src,rel,meta = co.export_clip(viewer,i,c,tmp,label,log,sid)
                            commit(h,i,c,src,rel,meta)
                        except co.Halt:
                            raise
                        except Exception as exc:
                            status["failed"] += 1
                            status["review"] += int(isinstance(exc,co.UnresolvedEdge))
                            log(label,"仍失败",co.err(exc))
                            if (tmp/"export.mp4").is_file():
                                (tmp/"export.mp4").rename(batch / f"{sid}_{i+1:03}.mp4")
                        else:
                            status["passed"] += 1
                            log(label,"通过",rel,meta["duration"],"触边",meta["edgeFrames"])
                page.close()
            browser.close()
        update("本轮结束")
        log("本轮结束",status)
    except Exception as exc:
        update("停止 "+co.err(exc))
        log("停止",co.err(exc))
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sid",help="仅重采指定原皮 ID 的失败视频")
    parser.add_argument("--form",help="正在执行的形态队列中的形态键")
    parser.add_argument("--clip",help="仅重采这个形态的指定失败动作")
    args = parser.parse_args()
    if (args.form is not None or args.clip is not None) and not (args.sid and args.form and args.clip):
        parser.error("形态重采需同时指定 --sid、--form 和 --clip")
    work.mkdir(exist_ok=True)
    with (work / ".lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        run(args.sid,args.form,args.clip)
