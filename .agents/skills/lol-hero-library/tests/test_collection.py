# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["playwright==1.58.0","imageio-ffmpeg==0.8.2","pillow==13.0.0","moderngl==5.13.0","numpy==2.5.5"]
# ///
"""离线回归。只使用内存中的页面状态和系统临时目录。"""
import sys
import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import Mock, patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect
import edge_review
import numpy as np
import khada
import media
import library


class IntroductionTests(unittest.TestCase):
    def test_only_local_introduction_files(self):
        import import_skills as skills
        snapshot = skills.read(skills.SOURCE)
        hero = next(iter(snapshot["data"].values()))
        snapshot["data"] = {hero["id"]: hero}
        sid = hero["key"] + "000"
        record = dict(skinId=sid, name=hero["title"], title=hero["name"], slug=hero["id"])
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            folder = root / "英雄库" / (sid + "_" + record["title"])
            folder.mkdir(parents=True)
            source = root / "snapshot.json"
            source.write_text(json.dumps(snapshot), encoding="utf8")
            (folder / "档案.json").write_text(json.dumps(record), encoding="utf8")
            before = set(root.rglob("*"))
            with patch.multiple(skills, ROOT=root, LIB=folder.parent, SOURCE=source), patch("builtins.print"):
                skills.main()
            data, note = folder / "英雄介绍.json", folder / "英雄介绍.md"
            self.assertEqual(set(root.rglob("*")) - before, {data, note})
            self.assertEqual(tuple(skills.read(data)["技能"]), skills.ORDER)
            self.assertIn("[结构化数据](英雄介绍.json)", note.read_text("utf8"))
            self.assertNotIn("英雄介绍索引", note.read_text("utf8"))


class FormTests(unittest.TestCase):
    def test_duplicate_motion_is_scoped_to_form_and_model(self):
        record=dict(skinId="266000",formKey="worldender",name="Aatrox Death Run",
                    modelSHA256="version",animation="aatrox_death_run",duplicateOf="Death_Idle_EVENTS",
                    category="仅保留模型动作",reason="关键帧相同")
        c=dict(name=record["name"],modelOnly=record)
        h=dict(skinId="266000",formKey="worldender",formName="大灭",title="暗裔剑魔",url="url")
        model=dict(file="完整模型.glb",partsVerified=True,sha256="version",
                   animationNames=[record["animation"],record["duplicateOf"]])
        d=dict(h,model=model,clips=[c])
        self.assertEqual(collect.exclusion_category(d,c),"仅保留模型动作")
        for change in (dict(formKey="other"),dict(skinId="123000"),
                       dict(model=dict(model,sha256="other")),dict(model=dict(model,animationNames=[]))):
            self.assertIsNone(collect.video_exclusion(dict(d,**change),c))
        self.assertIsNone(collect.video_exclusion(dict(d,formKey=None),c))
        self.assertIsNone(collect.video_exclusion(d,dict(c,file="existing.mp4")))
        self.assertIsNone(collect.video_exclusion(d,dict(c,name="Death Run")))
        with tempfile.TemporaryDirectory() as td, patch.object(collect,"LIB",Path(td)), \
             patch.object(collect,"REPORTS",Path(td)), patch.object(collect,"heroes",{"h":h},create=True), \
             patch.object(collect.six_views,"verify"), patch.object(library,"check_model",return_value=dict(
                 animations=2,animationNames=model["animationNames"])):
            collect.directory(h).mkdir(parents=True)
            model["siteParts"]=[{}]
            collect.put(collect.directory(h)/"档案.json",d)
            totals=collect.report()
            self.assertEqual((totals["videos"],totals["modelOnly"],totals["noAnimation"]),(0,1,0))
            self.assertNotIn(c["name"],(Path(td)/"缺项清单.csv").read_text("utf-8-sig"))
            result=library.verify(h,False)
            self.assertEqual(result["modelOnly"],{"001 Aatrox Death Run":"关键帧相同"})
            self.assertFalse(result["errors"] or result["missing"] or result["passed"])

    def test_failed_form_retry_scope(self):
        import retry_failed as retry
        from forms import targets
        roster=targets(collect.load(collect.INDEX))
        first=roster["102000_dragon"]
        later=roster["233000_frenzy"]
        clips=[dict(name="Spell2",error="时间轴变化"),dict(name="Spell2 In",file="other.mp4")]
        d=dict(first,name="希瓦娜",clips=clips,model={"siteParts":[]})
        with tempfile.TemporaryDirectory() as td, patch.object(collect,"RUNTIME",Path(td)), \
             patch.object(collect,"STOP",Path(td)/"暂停.txt"), patch.object(retry,"work",Path(td)), \
             patch.object(retry,"read_archive",return_value=d),patch.object(retry,"primary_alive",return_value=True), \
             patch.object(collect,"sync_playwright") as browser,patch.object(collect,"Viewer") as viewer, \
             patch.object(collect,"export_clip") as export:
            state=Path(td)/"形态补采"/"状态.json"
            state.parent.mkdir()
            collect.put(state.with_name("队列.json"),[first,later])
            def point(h):
                collect.put(state,dict(pid=123,current=retry.form_label(h)+" / Run"))
            point(first)
            with patch.object(collect,"now",return_value="early"),self.assertRaises(ValueError):
                retry.run("102000","dragon","Spell2")
            browser.assert_not_called()
            point(later)
            with patch.object(collect,"now",return_value="existing"),self.assertRaises(ValueError):
                retry.run("102000","dragon","Spell2 In")
            browser.assert_not_called()
            def open_page(p,h):
                h["name"]=d["name"]
                point(first)
                v=Mock(clips=clips)
                v.parts.return_value=[]
                return v
            viewer.side_effect=open_page
            with patch.object(collect,"now",return_value="moved"),self.assertRaises(collect.Halt):
                retry.run("102000","dragon","Spell2")
            self.assertEqual(collect.load(Path(td)/"moved"/"队列.json"),{"102000_dragon":[[0,clips[0]]]})
            export.assert_not_called()

    def test_pose_sampling(self):
        from pose_mesh import sample, matrix
        t=np.array([0.,2.])
        v=np.array([[0.,0.,0.],[2.,4.,6.]])
        np.testing.assert_allclose(sample(t,v,1.,False),[1,2,3])
        np.testing.assert_allclose(sample(t,v,3.,False),v[-1])
        q=np.array([[0.,0.,0.,1.],[0.,0.,1.,0.]])
        m=matrix(dict(rotation=sample(t,q,1.,True),scale=[2,0,1],translation=[1,0,0]))
        np.testing.assert_allclose(m@[1,1,0,1],[1,2,0,1],atol=1e-6)
        np.testing.assert_allclose(sample(t,np.array([q[0],-q[0]]),1.,True),q[0])

    def test_companion_and_pose_directories(self):
        h=dict(skinId="133000",title="德玛西亚之翼",slug="quinn")
        a=dict(h,formKey="flight",assetKind="pose")
        b=dict(h,formKey="valor",assetKind="companion")
        self.assertEqual(collect.directory(b),collect.directory(h)/"关联实体"/"valor")
        self.assertEqual(collect.directory(a),collect.directory(h)/"形态"/"flight")
        self.assertFalse(collect.same_asset(a,b))
        self.assertEqual((collect.directory(a)/"../../完整模型.glb").resolve(),
                         (collect.directory(h)/"完整模型.glb").resolve())

    def test_isolate_same_skin_forms(self):
        h=dict(skinId="141000",title="影流之镰",url="base",slug="kayn")
        a=dict(h,formKey="assassin",siteLabel="Shadow Assassin")
        b=dict(h,formKey="slayer",siteLabel="Rhaast")
        self.assertEqual(collect.directory(a),collect.directory(h)/"形态"/"assassin")
        self.assertEqual(len({collect.asset_key(x) for x in (h,a,b)}),3)
        self.assertFalse(collect.same_asset(a,b))
        self.assertFalse(collect.same_asset(h,a))
        with self.assertRaises(ValueError): collect.directory(dict(a,formKey="../base"))

    def test_form_options(self):
        from forms import targets
        items=targets(collect.load(collect.INDEX))
        self.assertEqual(items["76000_cougar"]["alias"],"nidaleecougar")
        self.assertEqual(items["60000_spider"]["alias"],"elisespider")
        self.assertEqual([x["siteLabel"] for x in items.values() if x["slug"]=="nidalee"],["Cougar"])
        self.assertEqual(len({collect.directory(x) for x in items.values()}),len(items))
        self.assertFalse({"elisespiderling","jade_nidalee","nidaleespear"} &
                         {x.get("alias") for x in items.values()})

class PlaybackTests(unittest.TestCase):
    def test_model_cut_requires_matching_source_and_frames(self):
        active = "Bard Float Left\n·\nIdle1 Base"
        raw = dict(sha256="raw", entry="Bard Float Left", selected=active,
                   selectedEnd=active, fps=60, duration=13.35)
        cut = dict(videoSHA256="cut", rawSHA256="raw", name="bard_float_left",
                   start=0, frames=46, modelSHA256="glb")
        c = dict(source=media.CUT_SOURCE, name=raw["entry"], raw=raw, modelCut=cut,
                 sha256="cut", selected=active, selectedEnd=active, fps=60,
                 duration=.77, seconds=46/60, edgeFrames=0)
        self.assertFalse(khada.idle_fallback(c,active))
        legacy = dict(c,raw=raw.copy(),modelCut=dict(cut,name="Bard_Float_Left"))
        del legacy["selectedEnd"], legacy["raw"]["selectedEnd"]
        self.assertTrue(khada.idle_fallback(legacy,active))
        legacy["modelCut"]["matchingFrames"] = 46
        self.assertFalse(khada.idle_fallback(legacy,active))
        legacy["modelCut"]["matchingFrames"] = 45
        self.assertTrue(khada.idle_fallback(legacy,active))
        for change in [dict(sha256="other"),dict(duration=13.35),dict(edgeFrames=1),
                       dict(modelCut=dict(cut,frames=47)),dict(raw=dict(raw,sha256="other"))]:
            self.assertTrue(khada.idle_fallback(c | change,active))

    def test_transition_sequences(self):
        cases = [
            ("Skipping Rope Idle01", "Skipping Rope Into Idle01", 1.77, "Zoe Skippingrope Idle01", .43),
            ("Run Homeguard Base", "Run Homeguard Start", 1.37, "", 1.0),
            ("Run Fast", "Idle1 To Run Fast", .97, "", .8),
            ("Run Homeguard", "Run Homeguard IN", 1.9, "", 1.33),
            ("Run Move Speed", "Idle To Run Part1", 2.09, "Run Part1", 1.73),
            ("E Run", "E Attack To Run", 1.44, "E Run Base", 1.07),
            ("Spell2", "Spell2 In", 1.8, "", 1.0),
        ]
        for name, intro, duration, child, target in cases:
            with self.subTest(name=name):
                v = object.__new__(khada.Viewer)
                v.clips = [dict(name=name, group=False)]
                v.p = Mock()
                start = (duration, name+"\n·\n"+intro)
                end = (target, name+("\n·\n"+child if child else ""))
                v.snapshot = Mock(side_effect=[start]*5 + [end]*2)
                self.assertEqual(v.ready(0,name), end)

    def test_spell_intro_and_timeline_update_separately(self):
        v = object.__new__(khada.Viewer)
        v.clips = [dict(name="Spell2",group=False)]
        v.p = Mock()
        intro="Spell2\n·\nSpell2 In"
        v.snapshot=Mock(side_effect=[(1.8,intro)]*12+[(1.,intro),(1.,"Spell2"),(1.,"Spell2")])
        self.assertEqual(v.ready(0,"Spell2"),(1.,"Spell2"))
        self.assertEqual(v.snapshot.call_count,15)
        v.snapshot=Mock(return_value=(1.8,intro))
        with self.assertRaisesRegex(ValueError,"未稳定"):
            v.ready(0,"Spell2")
        for clip,shown in [(dict(name="Spell2 In"),"Spell2 In"),(dict(name="Spell2",group=True),intro),
                           (dict(name="Spell2"),"Spell2\n·\nSpell2 Hit"),(dict(name="Spell2"),"Spell2\n·\nSpell3 In")]:
            self.assertFalse(khada.in_transition(clip,shown))

    def test_redirects_and_standalone_entries(self):
        parent = dict(name="Spell1",group=True)
        shown = "Spell1 Hit"
        self.assertTrue(khada.redirect_matches(parent,shown,["Spell1",shown]))
        self.assertTrue(khada.redirect_matches(parent,shown,[shown]))
        for selected in (["Spell1"],["Spell2",shown],[shown,shown],["Spell1",shown,"Spell2"]):
            self.assertFalse(khada.redirect_matches(parent,shown,selected))
        self.assertFalse(khada.redirect_matches(dict(name="Spell1",group=False),shown,["Spell1",shown]))
        self.assertEqual(khada.playback_name("Spell1 · Pull2"),"Spell1 · Pull2")
        self.assertFalse(khada.in_transition({},"Run Homeguard IN\n·\nRun Homeguard IN Base"))
        self.assertFalse(khada.in_transition(parent,"Spell1\n·\nSpell1 Into Idle"))
        self.assertTrue(khada.idle_fallback({},"Spell2b\n·\nIdle1 Base"))
        self.assertFalse(khada.idle_fallback(dict(group=True),"Recall\n·\nIdle3"))

    def test_unstable_or_wrong_target(self):
        v = object.__new__(khada.Viewer)
        v.clips = [dict(name="Run")]
        v.cb = Mock()
        v.p = Mock()
        v.cb.inner_text.return_value = "Death"
        with self.assertRaisesRegex(ValueError,"入口变化"):
            v.snapshot(0,"Run")
        v.snapshot = Mock(return_value=(1.2,"Run\n·\nInto Run"))
        with self.assertRaisesRegex(ValueError,"未稳定"):
            v.ready(0,"Run")

    def test_double_selection_must_repeat(self):
        v = object.__new__(khada.Viewer)
        v.clips = [dict(name="Spell1",group=True)]
        v.cb, v.rows, v.slider, v.p = Mock(), Mock(), Mock(), Mock()
        label = v.rows.nth.return_value.locator.return_value
        label.inner_text.return_value = "Spell1"
        v.cb.inner_text.return_value = "Spell1 Hit"
        v.slider.get_attribute.return_value = "0.87"
        v.rows.evaluate_all.return_value = ["Spell1","Spell1 Hit"]
        self.assertEqual(v.select(0),(.87,"Spell1 Hit"))
        self.assertEqual(label.click.call_count,2)
        v.cb.inner_text.side_effect = ["Spell1 Hit","Spell1 Cast"]
        with self.assertRaisesRegex(ValueError,"选择未生效"):
            v.select(0)


class MediaTests(unittest.TestCase):
    def test_worldender_recalls_check_ascent_and_restore_camera(self):
        sid="266000_worldender"
        self.assertIsNone(collect.vertical_camera(sid,"Recall Winddown"))
        for name in ("Recall","Recall Default"):
            self.assertIsNone(collect.vertical_camera("266000",name))
            v=Mock()
            v.select.return_value=v.ready.return_value=v.snapshot.return_value=(8.67,name)
            with tempfile.TemporaryDirectory() as td, patch.object(collect,"video",return_value=dict(edgeFrames=0)), \
                 patch.object(collect,"vertical_edge_hits",side_effect=[[500],[]]) as edges:
                _,_,m=collect.export_clip(v,66,dict(name=name),Path(td),"Test",Mock(),sid)
                self.assertEqual([call.args[0] for call in v.frame.call_args_list],[1170,1220])
                self.assertFalse(edges.call_args.kwargs["bottom"])
                self.assertEqual((m["cameraTiltDrag"],m["cameraPanY"]),(83,85))
                v.tilt.assert_called_with(0)
                self.assertEqual([call.args[0] for call in v.shift_y.call_args_list],[85,-85,85,-85])

    def test_belveth_vertical_endpoints(self):
        for name in ("Recall","Recall02"):
            self.assertEqual(collect.vertical_camera("200000_true",name),(83,85,[1170,1220,1280]))
            self.assertIsNone(collect.vertical_camera("200000",name))
        self.assertIsNone(collect.vertical_camera("200000_true","Recall Winddown"))
        v=Mock()
        v.select.return_value=v.ready.return_value=v.snapshot.return_value=(3.73,"Death")
        with tempfile.TemporaryDirectory() as td, patch.object(collect,"video",return_value=dict(edgeFrames=0)), \
             patch.object(collect,"vertical_edge_hits",side_effect=[[224],[]]) as edges:
            _,_,m=collect.export_clip(v,56,dict(name="Death"),Path(td),"Test",Mock(),"200000_true")
            self.assertEqual([call.args[0] for call in v.frame.call_args_list],[1410,1530])
            v.tilt.assert_not_called()
            v.shift_y.assert_not_called()
            self.assertTrue(edges.call_args.kwargs["bottom"])
            self.assertEqual(m["cameraWheel"],1530)

    def test_weapon_visible_only_on_last_frame(self):
        frame=bytes([216])*1920*8*3
        with patch.object(media,"run",return_value=frame*4+b"\x20\x20\x20"+frame[3:]):
            self.assertEqual(media.top_edge_hits("test.mp4"),[4])

    def test_vertical_camera_scope_and_restore(self):
        for key in ("77000_q","77000_w","77000_e","77000_r"):
            self.assertEqual(collect.vertical_camera(key,"Recall")[:2],(109,83))
            self.assertEqual(collect.vertical_camera(key,"Recall Winddown")[:2],(83,85))
            self.assertIsNone(collect.vertical_camera(key,"Dance"))
        self.assertIsNone(collect.vertical_camera("897000_allout","Dance Loop"))
        self.assertIsNone(collect.vertical_camera("77000","Recall"))
        self.assertEqual(collect.vertical_camera("897000_allout","Dance In")[:2],(0,92))
        self.assertEqual(collect.vertical_camera("897000_allout","Dance")[:2],(-102,140))
        v=Mock()
        v.select.return_value=v.ready.return_value=v.snapshot.return_value=(8.67,"Recall")
        def export(td):
            return collect.export_clip(v,24,dict(name="Recall"),Path(td),"Test",Mock(),"77000_q")
        with tempfile.TemporaryDirectory() as td, patch.object(collect,"video") as video:
            video.side_effect=[media.BlankVideo(),dict(edgeFrames=0)]
            _,_,meta=export(td)
            self.assertEqual((meta["cameraTiltDrag"],meta["cameraPanY"],meta["cameraWheel"]),(109,83,1240))
            self.assertEqual([call.args[0] for call in v.shift_y.call_args_list],[83,-83,83,-83])
            v.tilt.assert_called_with(0)
            v.reset_mock()
            v.download.side_effect=ValueError("导出失败")
            with self.assertRaisesRegex(ValueError,"导出失败"):
                export(td)
            v.shift_y.assert_called_with(-83)
            v.tilt.assert_called_with(0)

    def test_kayn_camera_only_for_assassin_transform(self):
        with tempfile.TemporaryDirectory() as td, patch.object(collect,"video",return_value={"edgeFrames":0}):
            for sid in ("141000","141000_assassin","141000_slayer"):
                v=Mock()
                for name,tilt,zoom in (("Transform Assassin",-60,1320),("Transform Slayer",0,270)):
                    v.select.return_value=v.ready.return_value=v.snapshot.return_value=(6.,name)
                    _,_,meta=collect.export_clip(v,57,dict(name=name),Path(td),name,Mock(),sid)
                    v.tilt.assert_called_with(tilt)
                    v.frame.assert_called_with(zoom)
                    self.assertEqual(meta.get("cameraTiltDrag",0),tilt)

    def test_camera_tilt_is_absolute(self):
        v=object.__new__(khada.Viewer)
        v.p=Mock()
        v.p.locator.return_value.bounding_box.return_value=dict(x=0,y=0,width=1000,height=800)
        for delta in (-60,-60,0):
            v.tilt(delta)
        self.assertEqual(v.p.mouse.down.call_count,2)
        self.assertEqual(v.p.mouse.up.call_count,2)
        self.assertEqual(v.p.mouse.move.call_args_list[1].args,(520,324))
        self.assertEqual(v.p.mouse.move.call_args.args,(520,444))

    def test_no_animation_is_scoped_to_confirmed_entry(self):
        d = dict(skinId="123000",model={"sha256":"version1"})
        clip = dict(name="Death",error="原始记录")
        with patch.object(collect,"_no_animation",{("123000","Death","version1"):{"reason":"已确认"}}):
            self.assertEqual(collect.no_animation(d,clip),"已确认")
            self.assertEqual(collect.exclusion_category(d,clip),"无可见动画")
            self.assertIsNone(collect.no_animation(d,dict(clip,file="existing.mp4")))
            self.assertIsNone(collect.no_animation(d,dict(clip,name="Death In")))
            self.assertIsNone(collect.no_animation(dict(d,skinId="456000"),clip))
            self.assertIsNone(collect.no_animation(dict(d,model={"sha256":"changed"}),clip))

    def test_auxiliary_is_scoped_to_one_model_and_entry(self):
        d = dict(skinId="90000",model={"sha256":"version1"})
        clip = dict(name="Buffbones Additive")
        entry = dict(category="辅助骨骼动画",reason="仅骨骼")
        with patch.object(collect,"_no_animation",{("90000",clip["name"],"version1"):entry}):
            self.assertEqual(collect.exclusion_category(d,clip),"辅助骨骼动画")
            self.assertEqual(collect.no_animation(d,clip),"仅骨骼")
            self.assertIsNone(collect.no_animation(d,dict(clip,file="existing.mp4")))
            self.assertIsNone(collect.no_animation(d,dict(name="Idle3")))
            self.assertIsNone(collect.no_animation(dict(d,skinId="57000"),clip))
            self.assertIsNone(collect.no_animation(dict(d,model={"sha256":"version2"}),clip))

    def test_delayed_entry_blank_and_truncation(self):
        blank = bytes(160*90*3)
        visible = b"\xff"*(160*45*3) + bytes(160*45*3)
        with patch.object(media,"metadata",side_effect=lambda p:dict(size=[1920,1080],fps=60,duration=1)), \
             patch.object(media,"run") as decode:
            decode.return_value = blank*9 + visible*6
            m = media.video(None,1)
            self.assertEqual((m["visibleFrames"],m["firstVisibleSample"],m["edgeFrames"]),(6,9,6))
            with self.assertRaisesRegex(ValueError,"中断"):
                media.video(None,1.77)
            for frames in (blank*15,blank*14+visible):
                decode.return_value = frames
                with self.assertRaises(media.BlankVideo):
                    media.video(None,1)

    def test_zoom_and_archive(self):
        v = Mock()
        v.select.return_value = v.ready.return_value = v.snapshot.return_value = (.87,"Spell1 Hit")
        def download(seconds,path):
            path.write_text(str(v.frame.call_args.args[0]))
            return "site.mp4"
        v.download.side_effect = download
        c = dict(name="Spell1",group=True)
        def result(hits):
            return dict(edgeFrames=hits,checkedFrames=13,size=[1920,1080],duration=.88,fps=60,
                        visibleFrames=10,firstVisibleSample=3,codec="h264")
        reason="疑似裁切"
        def decision(src,meta,*args):
            return dict(sha256=media.sha(src),reasons=[reason],edgeFrames=meta["edgeFrames"],evidence="测试")
        with tempfile.TemporaryDirectory() as td, patch.object(collect,"video") as video, \
             patch.object(collect,"inspect_edges",side_effect=decision):
            tmp = Path(td)
            def export():
                return collect.export_clip(v,0,c,tmp,"Test",Mock(),"123000")
            video.side_effect = [media.BlankVideo(),result(4),result(2),result(1),result(1),media.BlankVideo()]
            with self.assertRaises(edge_review.UnresolvedEdge):
                export()
            video.side_effect = [result(2),result(0)]
            src,rel,m = export()
            self.assertEqual((src.read_text(),m["redirect"]),("450","Spell1 Hit"))
            self.assertNotIn("edgeReview",m)
            (tmp/rel).parent.mkdir()
            src.replace(tmp/rel)
            item = dict(c,**m,file=rel,bytes=(tmp/rel).stat().st_size,sha256=media.sha(tmp/rel))
            with patch.object(library,"video",side_effect=lambda p,t:result(0)):
                self.assertEqual(library.check_clip(tmp,1,item,True),0)
                item["visibleFrames"]=9
                with self.assertRaises(ValueError):
                    library.check_clip(tmp,1,item,True)
                del item["visibleFrames"],item["firstVisibleSample"]
                self.assertEqual(library.check_clip(tmp,1,item,True),0)
            for reason in edge_review.ALLOWED:
                video.side_effect = [result(3)]
                src,_,m = export()
                self.assertEqual(m["lastCameraWheel"],270)
                self.assertTrue(edge_review.accepted(dict(m,sha256=media.sha(src))))
                self.assertFalse(edge_review.accepted(dict(m,sha256="changed")))
            video.side_effect = [media.BlankVideo() for _ in range(6)]
            with self.assertRaises(media.BlankVideo):
                export()
            v.snapshot.return_value=(1.5,"Spell1 Hit")
            with self.assertRaisesRegex(ValueError,"时间轴变化"):
                export()

    def test_manual_edge_confirmation_is_per_file(self):
        record = dict(manual=True, sha256="a", edgeFrames=2, action="Recall",
                      file="动作/011_Recall.mp4", reasons=["回城升空与落地"],
                      evidence="shots", note="已核对落地")
        clip = dict(name="Recall", file=record["file"], sha256="a", edgeFrames=2, edgeReview=record)
        with patch.object(edge_review, "MANUAL", {"a": record}):
            self.assertTrue(edge_review.accepted(clip))
            for change in [dict(name="Spell3"), dict(file="other.mp4"), dict(edgeFrames=1),
                           dict(sha256="b", edgeReview=dict(record,sha256="b")),
                           dict(edgeReview=dict(record,manual=False)),
                           dict(edgeReview=dict(record,note="不同记录"))]:
                self.assertFalse(edge_review.accepted(clip | change))

    def test_edge_exceptions_and_mixed_events(self):
        bg = np.full((90,160,3),220,dtype=np.uint8)
        beam = bg.copy()
        beam[:36,76:84] = [100,185,245]
        samples = [("上",beam)]*3
        group, = edge_review.segments(samples)
        self.assertEqual(edge_review.classify("Recall",samples,group,0),"回城光柱")
        self.assertEqual(edge_review.classify("Spell1",samples,group,0),"疑似裁切")
        weapon = beam.copy()
        weapon[:10,90:93] = 50
        samples[-1] = ("上",weapon)
        self.assertEqual(edge_review.classify("Recall",samples,group,0),"疑似裁切")
        shadow = bg.copy()
        for n in range(3):
            shadow[-6:,55+n:105-n] -= 25
        self.assertEqual(edge_review.classify("Run",[("下",shadow)],(0,0,"下"),0),"阴影")
        shadow[-8:,70:73] = 45
        self.assertEqual(edge_review.classify("Run",[("下",shadow)],(0,0,"下"),0),"疑似裁切")
        mixed = dict(sha256="abc",edgeFrames=3,
                     edgeReview=dict(sha256="abc",edgeFrames=3,reasons=["回城光柱","疑似裁切"]))
        self.assertFalse(edge_review.accepted(mixed))
        self.assertFalse(edge_review.accepted(dict(edgeFrames=1)))

    def test_entry_needs_inward_motion(self):
        samples = []
        for i in range(7):
            frame = np.full((90,160,3),220,dtype=np.uint8)
            frame[4*i:4*i+15,70:90] = 40
            samples.append(("上" if i==0 else "",frame))
        group, = edge_review.segments(samples)
        self.assertEqual(edge_review.classify("Respawn",samples,group,0),"正常画外入场")
        samples[5]=samples[0]
        self.assertEqual(edge_review.classify("Respawn",samples,group,0),"疑似裁切")

    def test_unresolved_does_not_publish_or_repeat(self):
        h = dict(skinId="123000",name="Example",title="Test",url="test",slug="test")
        with tempfile.TemporaryDirectory() as td, patch.object(collect,"LIB",Path(td)), \
             patch.object(collect,"RUNTIME",Path(td)), patch.object(collect,"STOP",Path(td)/"stop"), \
             patch.object(collect,"checkpoint"), patch.object(collect,"log"), \
             patch.object(collect.six_views,"ensure"), patch.object(collect,"Viewer") as viewer, \
             patch.object(collect,"export_clip",side_effect=edge_review.UnresolvedEdge("裁切")) as export:
            folder=collect.directory(h)
            folder.mkdir()
            glb=folder/"demo.glb"
            glb.write_bytes(b"test")
            model=dict(file=glb.name,bytes=4,sha256=media.sha(glb),partsVerified=True)
            clips=[dict(name="Spell1")]
            collect.put(folder/"档案.json",dict(h,model=model,clips=clips))
            viewer.return_value.clips=clips
            viewer.return_value.initial=[]
            blocked=set()
            for _ in range(2):
                collect.collect(Mock(),h,False,blocked)
            export.assert_called_once()
            clip=collect.load(folder/"档案.json")["clips"][0]
            self.assertNotIn("file",clip)
            self.assertEqual(clip["error"],"裁切")
            self.assertFalse((folder/"动作").exists())


if __name__ == "__main__":
    unittest.main()
