"""卡达公开网页原生导出。仅使用页面列出的默认原皮及可选动作。"""
import re
import math
from playwright.sync_api import expect
from media import require, verified_cut

BASE="https://3d.buguoguo.cn"
ROWS='.k-clips__row[role="option"]:not(.k-clips__row--kid)'


def playback_parts(active):
    # 组合动作的分隔符独占一行。Spell1 · Pull2 等名称本身也含间隔号。
    parent, *child = re.split(r"\n\s*·\s*\n",active, maxsplit=1)
    return parent.strip(), child[0].strip() if child else ""


def playback_name(active):
    return playback_parts(active)[0]


def redirect_matches(clip, shown, selected):
    name = clip["name"]
    if not shown.casefold().startswith(name.casefold()+" "):
        return False
    # 方向跳转只选中实际入口，组合入口可能同时选中父项与实际子项。
    return selected == [shown] or (clip.get("group", False) and len(selected) == 2
                                   and set(selected) == {name, shown})


def idle_fallback(clip, active):
    parent, child = playback_parts(active)
    if active == clip.get("selected") and verified_cut(clip):
        return False
    return (not clip.get("group") and not re.search("idle", parent, re.I)
            and bool(re.fullmatch(r"Idle\d*(?: Base)?", child, re.I)))


def in_transition(clip, active):
    parent, child = playback_parts(active)
    if not child or clip.get("group"):
        return False
    # 例如魔龙的 Spell2 会先显示 Spell2 · Spell2 In。子项和时间轴可能分两次更新。
    if parent == clip.get("name") and re.fullmatch(r"Spell\d+",parent,re.I):
        return bool(re.fullmatch(re.escape(parent)+r"[ _]+(?:In|Intro|Start|LeadIn)",child,re.I))
    if not re.search(r"\b(?:run|idle)\d*\b", parent, re.I):
        return False
    # 明确点选的起势、过渡和组合入口需原样保留。只等自动附带的起势。
    marker = r"\b(?:to|into|start|in|intro|leadin)\d*\b"
    if re.search(marker, parent, re.I):
        return False
    return bool(re.search(marker, child, re.I)
                or re.search(r"(?:to|into)(?:run|idle)\d*\b", child, re.I))


def roster(page):
    page.goto(BASE+"/league",wait_until="domcontentloaded",timeout=60000)
    page.locator("a.k-champ").first.wait_for()
    n=int(re.search(r"(\d+)\s*英雄",page.locator("main").inner_text()).group(1))
    cards=page.locator("a.k-champ").evaluate_all("""es=>es.map(a=>[
          a.innerText.split('\\n')[0],a.href.split('/').pop(),a.querySelector('img').src])""")
    heroes={}
    for title,slug,image in cards:
        sid=re.search(r'/(\d+000)\.webp',image).group(1)
        require(title and re.fullmatch('[a-z0-9-]+',slug), f"目录异常 {title} {slug}")
        heroes[sid]=dict(skinId=sid,title=title.strip(),slug=slug,
                         url=f"{BASE}/model-viewer?id={sid}")
    require(len(heroes)==n>0,"目录条目数量不符")
    return heroes


class Viewer:
    def __init__(self,p,h):
        self.p=p
        self.cb=p.get_by_role("combobox",name="动画",exact=True)
        self.rows=p.locator(ROWS)
        self.slider=p.get_by_role("slider",name="动画时间轴")
        p.goto(h['url'],wait_until="domcontentloaded",timeout=65000)
        expect(self.cb).to_be_enabled(timeout=60000)
        require(p.url==h['url'] and p.locator("#k-pane-about h2").first.inner_text().strip()==h["title"],
                "原皮 ID 或标题不符")
        h["name"]=p.locator(".k-about__title").first.inner_text(timeout=5000).strip()
        self.form=None
        if "formKey" in h:
            self.form=h
            self.option=p.locator("#k-pane-about button").filter(has=p.get_by_text(h["siteLabel"],exact=True))
            if not h.get("alias"):
                expect(self.option).to_have_attribute("data-lol-form",h["siteLabel"])
                self.option.click()
                p.wait_for_timeout(1000)
                expect(self.cb).to_be_enabled(timeout=30000)
            self.check_form()
        p.locator("#k-tab-export").click()
        for label in ["16:9","1080p","完整文件 全部动画"]:
            opt=p.get_by_role("radio",name=label,exact=True)
            if not opt.is_checked(): opt.click()
            expect(opt).to_be_checked()
        switch=p.get_by_role("switch",name="移除隐藏网格")
        if switch.is_checked(): switch.click()
        expect(switch).not_to_be_checked()
        self.initial=self.cb.locator('.k-clips__parent').all_inner_texts() or [self.cb.inner_text().splitlines()[0]]
        self.cb.click()
        self.rows.first.wait_for()
        # 展开项会重复列出同名片段。主列表同时包含组合动作和独立片段。
        self.clips=self.rows.evaluate_all("""es=>es.map(e=>({
           name:e.querySelector('.k-clips__name').innerText.trim(),
           tag:e.querySelector('.k-clips__tail')?.innerText.trim()||'',
           fx:!!e.querySelector('[aria-label="含特效"]'),
           group:!!e.querySelector('button[aria-expanded]')
        }))""")
        require(len(self.clips)>1 and all(c["name"] for c in self.clips),"无法读取动作列表")
        self.close_menu()
        self.zoom=0
        self.frame(270)

    def check_form(self):
        if not getattr(self,"form",None): return
        require(self.p.url==self.form["url"],"形态地址变化")
        if self.form.get("alias"):
            expect(self.option).to_have_class(re.compile(r"\bborder-primary\b"),timeout=5000)
            require(self.option.locator("img").get_attribute("src").endswith(
                "/"+self.form["alias"]+".webp"),"额外模型图标与选中形态不符")
        else:
            expect(self.option).to_have_attribute("aria-pressed","true",timeout=3000)

    def tilt(self, drag):
        delta=drag-getattr(self,"tilt_drag",0)
        if not delta: return
        box=self.p.locator("#k-stage").bounding_box()
        x,y=box["x"]+.52*box["width"],box["y"]+.48*box["height"]
        self.p.mouse.move(x,y)
        self.p.mouse.down()
        try:
            self.p.mouse.move(x,y+delta,steps=16)
        finally:
            self.p.mouse.up()
        self.p.wait_for_timeout(450)
        self.tilt_drag=drag

    def overhead(self):
        self.tilt(250)

    def shift_y(self, pixels):
        """在当前缩放下沿屏幕竖直方向平移，正值给上方留出空间。"""
        box=self.p.locator("#k-stage").bounding_box()
        x,y=box["x"]+box["width"]*.51,box["y"]+box["height"]*.5
        self.p.mouse.move(x,y)
        self.p.mouse.down(button="right")
        try:
            self.p.mouse.move(x,y+pixels,steps=12)
        finally:
            self.p.mouse.up(button="right")
        self.p.wait_for_timeout(350)

    def frame(self, target):
        if self.zoom!=target:
            self.p.locator("#k-stage").hover()
            self.p.mouse.wheel(0,target-self.zoom)
            self.p.wait_for_timeout(480)
            self.zoom=target

    def close_menu(self):
        if self.cb.get_attribute("aria-expanded")=="true":
            self.p.keyboard.press('Escape')
        self.rows.first.wait_for(state='hidden',timeout=4000)

    def button(self,label):
        return self.p.get_by_role("button",name=label,exact=True)

    def model(self,out):
        self.check_form()
        expect(self.p.get_by_role("radio",name="完整文件 全部动画")).to_be_checked()
        expect(self.p.get_by_role("switch",name="移除隐藏网格")).not_to_be_checked()
        with self.p.expect_download(timeout=120000) as event:
            self.button("导出 .glb").click()
        return self.save(event.value,out)

    def parts(self):
        p=self.p
        p.locator("#k-tab-advanced").click()
        try:
            pane=p.locator("#k-pane-advanced")
            header=pane.get_by_role("heading",name=re.compile("全部部件"))
            header.wait_for(timeout=10000)
            expected=int(re.search(r"\d+",header.inner_text()).group())
            buttons=pane.locator("button[aria-pressed]")
            parts=buttons.evaluate_all("""els=>els.map(e=>({
                name:e.getAttribute('aria-label')||e.innerText.trim()||e.title,
                visible:e.getAttribute('aria-pressed')==='true'}))""")
            require(len(parts)==expected and all(x["name"] for x in parts),"部件名单待核实")
            return parts
        finally:
            p.locator("#k-tab-export").click()

    def save(self,download,out):
        require(download.suggested_filename.lower().endswith(out.suffix),"下载扩展名不符")
        download.save_as(out)
        download.delete()
        return download.suggested_filename

    def select(self,index):
        c=self.clips[index]
        if self.cb.get_attribute("aria-expanded")!="true": self.cb.click()
        row=self.rows.nth(index)
        label=row.locator(".k-clips__name")
        require(label.inner_text().strip()==c["name"],"列表顺序变化")
        label.click()
        self.close_menu()
        self.p.wait_for_timeout(360)
        active=self.cb.inner_text().strip()
        shown=playback_name(active)
        if c["name"] != shown:
            # 有些技能入口会跳到一个具体方向。再次选择并核对菜单的选中项。
            self.cb.click()
            label.click()
            self.close_menu()
            self.p.wait_for_timeout(400)
            active=self.cb.inner_text().strip()
            self.cb.click()
            selected=self.rows.evaluate_all("""es=>es.filter(e=>e.getAttribute('aria-selected')==='true')
                            .map(e=>e.querySelector('.k-clips__name').innerText.trim())""")
            self.close_menu()
            require(shown == playback_name(active) and redirect_matches(c,shown,selected),
                    f"选择未生效 {c['name']} → {active}")
        return self.ready(index,shown)

    def snapshot(self, index, expected):
        active = self.cb.inner_text().strip()
        require(playback_name(active) == expected, f"播放入口变化 {expected} → {active}")
        require(not idle_fallback(self.clips[index],active), f"动作回落到待机，需复核 {active}")
        seconds = float(self.slider.get_attribute("aria-valuemax"))
        require(math.isfinite(seconds) and seconds >= 0, "动画时间轴异常")
        return seconds, active

    def ready(self, index, expected):
        previous = None
        # 过渡中即使连续读到相同的时长，也不能把它当作主动作。
        for _ in range(81):
            seconds, active = self.snapshot(index,expected)
            if in_transition(self.clips[index],active):
                previous = None
            elif previous == (seconds,active):
                return seconds, active
            else:
                previous = (seconds,active)
            self.p.wait_for_timeout(500 if seconds == 0 else 125)
        raise ValueError(f"主动作时间轴未稳定，保留待核对 {active}")

    def download(self,seconds,out):
        self.check_form()
        p=self.p
        expect(p.get_by_role("radio",name="1080p")).to_be_checked()
        expect(p.get_by_role("radio",name="16:9")).to_be_checked()
        if seconds==0:
            self.button("录制 .mp4 16:9").click()
            stop=self.button("停止")
            stop.wait_for(timeout=30000)
            # 留出启动和尾帧抖动余量，成片固定为 1.00 秒。
            p.wait_for_timeout(1200)
            with p.expect_download(timeout=60000) as event:
                stop.click()
        else:
            with p.expect_download(timeout=max(60000,int(seconds*12000))) as event:
                self.button("导出 .mp4 16:9").click()
        self.check_form()
        return self.save(event.value,out)
