"""从 Blender 数值提炼可直接核查的中文观察，保留动作和技能含义给视觉、文本标注。"""
from math import dist


def validate(l1):
    forms = l1.get('形态',{})
    if 'Blender' not in l1 and not any('Blender' in f for f in forms.values()):
        return
    if l1['Blender']['方法版本']!='mesh-1.0':
        raise ValueError('未知的 Blender 测量口径')
    for key, f in forms.items():
        mesh = f['Blender']
        audit = mesh['拓扑核对']
        if (mesh['模型摘要']!=f['模型']['摘要'] or mesh['动画'].keys()!=f['动画'].keys()
            or audit['原三角面']!=f['模型']['三角面'] or audit['原顶点']!=f['模型']['顶点']
            or not 0<mesh['可见三角面']<=audit['导入三角面'] or not 0<mesh['可见顶点']<=audit['导入顶点']):
            raise ValueError(key+' 的模型或动画覆盖错误')
        if '可见部件' in f and (f['可见部件']!=mesh['可见材质'] or f['视图姿势']!=mesh['参考姿势']):
            raise ValueError(key+' 的可见部件或参考姿势错配')
        for name, a in mesh['动画'].items():
            src = f['动画'][name]
            ts, boxes = a['采样秒'],a['逐帧包围盒']
            n = 33 if src['秒']>0 else 1
            error = a['最大关节误差']
            if (len(ts)!=n or len(boxes)!=n or abs(ts[0]-src['关键时刻秒'][0])>.0001
                or abs(ts[-1]-src['关键时刻秒'][-1])>.0001 or ts!=sorted(set(ts))
                or (error is not None and not 0<=error<.002)
                or [v['样本'] for v in a['逐帧投影']]!=list(range(0,n,4))
                or a['区域'].keys()!=mesh['区域顶点'].keys()):
                raise ValueError(f'{key}/{name} 采样或关节核对失败')
            for frame in a['逐帧投影']:
                for angle in ('正视','侧视','斜俯视'):
                    share = frame[angle]['前景占比']
                    if share.keys()!=a['区域'].keys() or any(not 0<=v<=1 for v in share.values()):
                        raise ValueError(name+' 投影区域异常')
            for bone, r in a['区域'].items():
                off = set(r['离群样本'])
                path = r['顶点均值坐标']
                steps = [dist(u,v) for i,(u,v) in enumerate(zip(path,path[1:])) if i not in off and i+1 not in off]
                length = r['有效路径长']
                if (len(path)!=n or not off<=set(range(n)) or (length is None)!= (not steps)
                    or (steps and abs(length-sum(steps))>.001)):
                    raise ValueError(f'{key}/{name}/{bone} 区域路径异常')


def reference(mesh):
    ref = mesh['参考网格']
    w,h,d = ref['宽高深']
    a = ref['投影']
    bigger,smaller = sorted(['正视','侧视'],key=lambda k:-a[k]['面积'])
    ratio = a[bigger]['面积']/a[smaller]['面积']
    shape = f'参考姿势下，模型宽、高、深分别为 {w:.2f}、{h:.2f}、{d:.2f} 个模型单位。'
    contour = f'参考姿势的{bigger}投影面积约为{smaller}的 {ratio:.2f} 倍。'
    return shape,contour


def peak(a,bone,axis=1):
    r = a['区域'][bone]
    return max((p[axis],t) for i,(p,t) in enumerate(zip(r['顶点均值坐标'],a['采样秒'])) if i not in r['离群样本'])


def observation(a):
    """同片段对照优先。不同长度的片段不按累计路程排序。"""
    ts = a['采样秒']
    if len(ts)==1:
        return '只有一个采样姿势，无法判断运动方向。'
    regions = a['区域']
    off = [(key,len(v['离群样本'])) for key,v in regions.items() if v['离群样本']]
    if any(p['离群顶点'] for p in a['逐帧包围盒']):
        if off:
            key,n = max(off,key=lambda x:x[1])
            return f'{key} 区域在 {len(ts)} 个采样中有 {n} 个偏离主体，不能据此还原完整运动轨迹。'
        return '部分顶点远离主体，需结合画面核对部件显隐。'
    scale = max(a['扫掠包围盒']['宽高深'])
    lookup={key.lower().removesuffix('_skn'):key for key in regions}
    for suffix,label in [('paw','爪'),('hand','手'),('palm','掌'),('foot','足')]:
        l,r = lookup.get('l_'+suffix),lookup.get('r_'+suffix)
        if not {l,r}<=regions.keys():
            continue
        lengths = [regions[b]['有效路径长'] for b in (l,r)]
        if max(lengths)<.15*scale:
            continue
        if max(lengths)>3*min(lengths):
            side = '左' if lengths[0]>lengths[1] else '右'
            return f'{side}{label}区域活动更明显。左右两侧区域中心的采样路径分别为 {lengths[0]:.2f} 和 {lengths[1]:.2f} 个模型单位。'
        lv,lt = peak(a,l)
        rv,rt = peak(a,r)
        if lt==rt and ts[0]<lt<ts[-1] and min(regions[b]['有效跨度'][1] for b in (l,r))>.3*scale:
            return f'左右两侧的{label}部区域在片段第 {lt:g} 秒同时达到采样最高点。'
    heights = [x['宽高深'][1] for x in a['逐帧包围盒']]
    if min(heights)>0 and max(heights)/min(heights)>1.25:
        return f'含随身部件的整体高度在采样中从最低 {min(heights):.2f} 到最高 {max(heights):.2f} 个模型单位。'
    return ''

