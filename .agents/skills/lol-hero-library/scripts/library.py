# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["playwright==1.58.0","imageio-ffmpeg==0.8.2","pillow==13.0.0","moderngl==5.13.0","numpy==2.5.5"]
# ///
"""项目级入口。verify / resolve 不访问站点，也不改写采集中的档案。"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from project_paths import ROOT, SCRIPTS
import collect as library
from khada import playback_name, idle_fallback
import six_views
from media import CUT_SOURCE, check_cut, check_model, checked_path, require, video


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def resolve(roster, terms):
    names = {}
    for sid, h in roster.items():
        require(sid.isdecimal() and sid.endswith("000") and h["skinId"] == sid
                and h["url"] == f"https://3d.buguoguo.cn/model-viewer?id={sid}", "原皮目录异常")
        keys = [sid, h["title"], h["slug"]]
        archive = library.directory(h) / "档案.json"
        if archive.is_file():
            try:
                d = library.load(archive)
                if d.get("skinId") == sid and d.get("name"):
                    keys.append(d["name"])
            except (ValueError, OSError, AttributeError):
                pass  # 损坏的档案仍可通过目录定位并报告。
        for key in keys:
            names.setdefault(key.strip().casefold(), set()).add(sid)
    result = {}
    for term in terms:
        ids = names.get(term.strip().casefold(), set())
        require(len(ids) == 1, f"未唯一匹配 {term}，请核对称号、英文代号或原皮 ID")
        sid = next(iter(ids))
        result[sid] = roster[sid]
    return result


def check_clip(folder, i, c, deep):
    p = checked_path(folder, c, f"动作/{i:03}_{library.clean(c['name'])}.mp4")
    seconds = c["seconds"]
    require(seconds >= 0 and c["size"] == [1920, 1080] and c["fps"] > 0 and c["duration"] > 0,
            "分辨率、时长或帧率异常")
    if c["source"] == CUT_SOURCE or "modelCut" in c:
        check_cut(folder, p, c, deep)
    elif seconds == 0:
        require(c["source"] == "卡达录制 MP4，截取一秒" and c["duration"] == 1
                and c["fps"] == 60 and c["raw"]["duration"] >= 1
                and all(a >= b for a, b in zip(c["raw"]["size"], [1920, 1080], strict=True)),
                "零秒动作的录制来源或一秒成片不合格")
    else:
        require(c["source"] == "卡达原生导出 MP4"
                and c["duration"] >= seconds - max(0.08, seconds * .03), "非原生导出或疑似截断")
    shown = playback_name(c["selected"])
    require(shown == c.get("redirect", c["name"]), "播放动作与登记名称不符")
    if "selectedEnd" in c:
        require(playback_name(c["selectedEnd"]) == shown, "导出结束时入口变化")
    require(0 <= c["edgeFrames"] <= c["checkedFrames"], "触边抽样记录异常")
    visibility = {"visibleFrames","firstVisibleSample"}
    legacy = visibility.isdisjoint(c)
    if not legacy:
        require(visibility.issubset(c) and c["checkedFrames"]>0 and
                min(2,c["checkedFrames"]) <= c["visibleFrames"] <= c["checkedFrames"] and
                0 <= c["firstVisibleSample"] <= c["checkedFrames"]-c["visibleFrames"],
                "可见画面抽样记录异常")
    if deep:
        measured = video(p, seconds)
        if legacy:
            for key in visibility: measured.pop(key)
        require(all(c.get(k) == v for k, v in measured.items()), "解码结果与档案不符")
    return c["edgeFrames"]


def read_archive(h, folder):
    d = library.load(folder / "档案.json")
    require(library.same_asset(d,h), "档案身份不符")
    return d


def views(h):
    folder = library.directory(h)
    d = read_archive(h, folder)
    status = six_views.ensure(folder, d)
    return dict(skinId=h["skinId"], title=h["title"], ok=True, viewsOK=True,
                status=status, overview=str(folder / "六视图" / six_views.OVERVIEW))


def verify(h, deep, views_only=False):
    folder = library.directory(h)
    archive = folder / "档案.json"
    errors, missing, review, redirects = [], [], [], {}
    result = dict(skinId=h["skinId"], title=h["title"], folder=str(folder),
                  modelOK=False, viewsOK=False, entries=None, passed=0, oneSecond=0, deep=deep,
                  errors=errors, missing=missing, review=review, redirects=redirects, noAnimation={})
    if not archive.is_file():
        missing.append("档案未建立，模型与动作清单待采")
        return result
    d = read_archive(h, folder)
    if d.get("error") and not views_only:
        errors.append(d["error"])
    model = d.get("model", {})
    clips = d.get("clips", [])
    if model.get("error"):
        errors.append("模型 " + model["error"])
    if not model.get("file"):
        missing.append("完整 GLB")
    else:
        try:
            actual = check_model(folder, model)
            result.update(modelOK=True, animations=actual["animations"], parts=len(model["siteParts"]))
            if clips and not views_only:
                labels = {library.key(c["name"]) for c in clips}
                unmatched = [n for n in actual["animationNames"] if library.key(n) not in labels]
                if unmatched:
                    review.append({"模型动作待比对": unmatched})
        except Exception as exc:
            errors.append(f"模型 {exc}")
    if result["modelOK"]:
        try:
            six_views.verify(folder, d)
            result.update(viewsOK=True, overview=str(folder / "六视图" / six_views.OVERVIEW))
        except FileNotFoundError as exc:
            missing.append(f"六视图 {Path(exc.filename).name}")
        except Exception as exc:
            errors.append(f"六视图 {exc}")
    if views_only:
        return result
    if not clips:
        missing.append("网页动作清单")
        return result
    result["entries"] = len(clips)
    hashes = {}
    for i, c in enumerate(clips, 1):
        label = f"{i:03} {c['name']}"
        reason = library.no_animation(d,c)
        if reason:
            category = {"辅助骨骼动画":"auxiliaryAnimation","仅保留模型动作":"modelOnly"}.get(
                library.exclusion_category(d,c),"noAnimation")
            result.setdefault(category,{})[label] = reason
            continue
        if c.get("error"):
            errors.append(f"{label} {c['error']}")
        if not c.get("file"):
            missing.append(label)
            continue
        try:
            if check_clip(folder, i, c, deep) and not library.accepted(c):
                review.append(label + " 画面触边")
            if idle_fallback(c,c["selected"]):
                review.append(label + " 子动作显示待机，需核对动作内容")
            if c.get("redirect"):
                redirects[label] = c["redirect"]
            if c["sha256"] in hashes:
                review.append(f"{label} 与 {hashes[c['sha256']]} 文件相同")
            hashes[c["sha256"]] = label
            if not c.get("error"):
                result["passed"] += 1
                result["oneSecond"] += int(c["seconds"] == 0)
        except Exception as exc:
            errors.append(f"{label} {exc}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("resolve", "verify", "collect", "views"))
    parser.add_argument("heroes", nargs="*")
    parser.add_argument("--all", action="store_true", help="全库核验或从已有模型生成六视图")
    parser.add_argument("--views-only", action="store_true", help="只核验原模型和六视图")
    parser.add_argument("--deep", action="store_true", help="重新完整解码每个已登记视频")
    args = parser.parse_intermixed_args()
    if args.all and args.mode not in ("views", "verify"):
        parser.error("--all 仅用于 views 或 verify")
    if (args.views_only or args.deep) and args.mode != "verify" or (args.views_only and args.deep):
        parser.error("--views-only 与 --deep 仅用于 verify，二者互斥")
    if bool(args.heroes) == args.all:
        parser.error("指定英雄，或使用 verify --all / views --all")
    roster = library.load(library.INDEX)
    require(roster, "站点目录为空")
    selected = roster if args.all else resolve(roster, args.heroes)
    if args.mode == "resolve":
        emit(list(selected.values()))
        return 0
    if args.mode == "collect":
        require(not library.STOP.exists(), "已暂停，未改变暂停状态")
        call = [sys.executable, "-B", str(SCRIPTS / "collect.py"), "--sid", *selected]
        rc = subprocess.run(call, cwd=ROOT).returncode
        if rc:
            return rc
    incomplete = 0
    for h in selected.values():
        try:
            if args.mode == "views":
                row = views(h)
            else:
                row = verify(h, args.deep, args.views_only)
                row["ok"] = not (row["errors"] or row["missing"] or row["review"])
        except Exception as exc:
            row = dict(skinId=h["skinId"], title=h["title"], ok=False, errors=[str(exc)])
        incomplete += int(not row["ok"])
        emit(row)
    emit(dict(checked=len(selected), incomplete=incomplete))
    return int(bool(incomplete))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, TypeError, OSError, ValueError) as exc:
        sys.exit(str(exc))
