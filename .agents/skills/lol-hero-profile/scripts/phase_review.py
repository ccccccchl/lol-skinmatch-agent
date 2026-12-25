"""选中链、动作片段与模型观测。这里不把片段编号翻译成技能槽。"""
import math
import re
import statistics


def normalize(name):
    return re.sub(r'[\s_.]', '', name.lower())


def measure(form, name):
    """有效区域的相对速度中位数峰值。两条时间轴不得混用。"""
    anim = form['Blender']['动画'][name]
    times = anim['采样秒']
    regs = anim['区域']
    rel = form['相对运动'][name]
    ref = rel.get('参照')
    problem = ('关节核验失败' in anim or any(x['离群顶点'] for x in anim['逐帧包围盒'])
               or any(x['离群样本'] for x in regs.values()))
    if problem or ref not in regs or len(times) < 4:
        return None, 0
    dt = [b-a for a, b in zip(times, times[1:])]
    if min(dt) <= 0:
        return None, 0
    anchor = regs[ref]['顶点均值坐标']
    traces = []
    for key, region in rel.get('区域', {}).items():
        if region['有效比例'] != 1 or region['路径长'] <= .01:
            continue
        pts = regs[key]['顶点均值坐标']
        if len(pts) != len(times) or len(anchor) != len(times):
            continue
        diff = [[x-y for x, y in zip(p, q)] for p, q in zip(pts, anchor)]
        traces.append([math.dist(a, b)/d for a, b, d in zip(diff, diff[1:], dt)])
    curve = [statistics.median(row) for row in zip(*traces)]
    if not curve or max(curve) <= .001:
        return None, len(traces)
    step = curve.index(max(curve))
    return round((times[step]+times[step+1])/2, 4), len(traces)


def phase(name):
    """区分片段用途与游戏事件。复合名先取实际衔接目标，再取原动作。"""
    n = normalize(name)
    if 'fishingcast' in n:
        return '钓鱼抛竿'
    if 'washbrush' in n:
        return '洗笔后转'+('待机' if 'idle' in n else '跑动')
    if 'hookup' in n and 'spellhero' in n:
        return '挂接片段'
    target = re.search(r'(?:into|to|2)(?:base|passive|biped|haste|fast|she[a]?thed|element|counter|spell[1-4])?(idle|run|walk|move|attack|autoattack|dashing|swing|ruhaste|combat|haste|passive|frenzy|dash|loop)', n)
    if target:
        dest = dict(idle='待机', run='跑动', walk='行走', move='移动', attack='普攻',
                    autoattack='普攻', dashing='冲刺', swing='摆荡', ruhaste='加速跑',
                    combat='战斗姿势', haste='加速', passive='被动姿势', frenzy='狂暴姿势',
                    dash='冲刺', loop='循环')[target[1]]
        src = n[:target.start()]
        if target[0][0]=='2' and src.endswith('spell'):
            target = None
        if target:
            if 'missile' in src:
                if target[0].endswith('hasterun'):
                    dest = '加速跑'
                return '飞弹动作转'+dest
            for key, text in [('passivedash','被动位移'),('recast','重施'),('crit','暴击动作'),
                              ('enhancedattack','强化普攻'),('attack','攻击'),('dash','冲刺'),
                              ('jump','跳跃'),('land','落地'),('swing','摆荡'),('charge','蓄力'),
                              ('death','倒地'),('miss','落空分支'),('hit','打击动作'),('exit','退出'),
                              ('cast','施放'),('fling','抛掷'),('spin','旋转'),('intro','进入'),
                              ('dismount','下马'),('mount','上马'),('flip','翻转'),('catch','接回'),
                              ('break','中断'),('passive','被动姿势'),('idle','待机'),('run','跑动')]:
                if key in src:
                    return text+('后转' if text.endswith('转') else '转')+dest
            return '衔接'+dest
    if re.search('(?:into|to)spell[1-4]',n):
        return '技能间衔接'
    if 'passivedash' in n:
        return '技能后被动位移'
    if 'recast' in n:
        return '重施准备' if 'idle' in n else '重施动作'
    if 'winddown' in n or 'leadout' in n:
        return '收势'
    if 'intro' in n or 'windup' in n or 'buildup' in n or 'leadin' in n:
        return '蓄势起手'
    if 'attack' in n or 'crit' in n:
        base = ('暴击动作' if 'crit' in n else '强化攻击' if 'enhanced' in n else
                '冲刺攻击' if 'dash' in n else '跳跃攻击' if 'jump' in n else
                '普攻' if 'passive' in n else '攻击')
        if 'start' in n or 'enter' in n:
            return base+'起手'
        if re.search('settle|end|out$', n):
            return base+'收势'
        return base+'打击段' if 'hit' in n else base+'动作' if base!='暴击动作' else base
    if 'runinpassive' in n:
        return '被动姿势跑动'
    for pattern, text in [
        ('exit|outro|finish(?!er)|end(?!er)|recover|settle|(?<!all)(?:out|off)(?:idle|run|move|b|[0-9]+)?$','退出或收势'),
        ('activate|enter|takeoff|start|(?:in|into)(?:[0-9]+|idle|upper|l|r)?$|intro','进入或起手'),
        ('dismount','下马切换'),('mount','上马切换'),('revive','复起'),('death','倒地'),
        ('landing|land','落地'),('harvest','收取'),('channelarrive','引导到达'),
        ('channel','引导'),('charge(?!d)|chrg','蓄力'),('loop|cycle|hold','持续循环'),
        ('trans(?!form|cend)|tra$','姿势过渡'),('transform','形态切换'),
        ('fling|toss|throw','抛掷'),('catch','接回'),('shoot|fire|missile','发射动作'),
        ('release|cast|blast|charged|instant','施放动作'),('swallow','吞下动作'),
        ('swing','摆荡'),('dash|blink|vault|leap|jump|roll|flying','位移段'),
        ('execute','处决动作'),('hit|impact|strike|slash|smash|slam|pound|punch|powerbomb','打击动作'),
        ('miss','落空分支'),('grab|pull','抓取或牵引'),('flip','翻转'),('walk','行走'),
        ('run|chase','跑动'),('idle','待机'),('nomove|stand','原地动作'),('moving|move','移动姿势'),
        ('passive','被动动作'),('finish','收势'),('spin|circle','旋转'),('flight|air','腾空'),
        ('scream|howl','吼叫'),('melee','近战动作'),('dance|emote|celebrat','表情动作')]:
        if re.search(pattern, n):
            return text
    return None


def silhouette(anim):
    """只描述正视轮廓。用极值相对首尾的变化区分展开、回收和单向变化。"""
    samples = anim['逐帧投影']
    if len(samples) < 5 or '关节核验失败' in anim:
        return None
    if any(x['离群顶点'] for x in anim['逐帧包围盒']) or any(x['离群样本'] for x in anim['区域'].values()):
        return None
    sizes = [x['正视']['宽高'] for x in samples]
    if not all(d and min(d) > 0 for d in sizes):
        return None
    def change(values):
        return (max(values)-min(values))/max(values)
    w, h = list(zip(*sizes))
    values, axis = (w, '横向') if change(w) >= change(h) else (h, '纵向')
    first, last = values[0], values[-1]
    if change(values) < .08:
        return '轮廓宽高变化较小', '模型正视宽高的采样极差均小于各自峰值的 8%。'
    high, low = max(values), min(values)
    spread = high-low
    if high-max(first,last) >= .35*spread and high-max(first,last) >= min(first,last)-low:
        label, extreme = '展开后回收', high
    elif min(first,last)-low >= .35*spread:
        label, extreme = '收拢后展开', low
    else:
        label, extreme = ('末段较宽' if axis=='横向' else '末段较高', high) if last>first else ('末段较窄' if axis=='横向' else '末段较低', low)
    peak = anim['采样秒'][samples[values.index(extreme)]['样本']]
    label = (axis+label) if label[0]!='末' else label
    detail = f'模型正视{axis}跨度首尾为 {first:g} 和 {last:g}，约 {peak:g} 秒的采样值为 {extreme:g}（模型单位）。'
    return label, detail


def evidence(a, obs):
    terminal = a['选中链'][-1]
    assert obs['single'] and normalize(terminal) == normalize(a['动画候选'])
    parts = [f'选中「{terminal}」，视频 {obs["frames"]} 帧']
    if obs['frames'] <= 6:
        parts.append('仅辨片段用途，帧数不足以划分内部阶段')
    if obs['parts'] or obs['fail']:
        parts.append('模型局部异常，不据此判运动峰')
    elif obs['peak'] is not None:
        parts.append(f'模型全长 {obs["t"]:g} 秒，{obs["num"]} 个区域的相对速度中位数在约 {obs["peak"]:g} 秒最高')
    else:
        parts.append('缺少稳定的相对运动峰')
    if obs['delta'] > .1:
        parts.append(f'两者时长相差 {obs["delta"]:g} 秒，未对齐时间轴')
    return '。'.join(parts)+'。'
