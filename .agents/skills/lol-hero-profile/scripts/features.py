"""L1 1.1 观测特征与 L2 一致性检查。"""
from pathlib import Path
from math import dist
import hashlib, json, re

def check(ok, why):
    if not ok:raise ValueError(why)

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def read(p):return json.loads(p.read_bytes())

def norm(text):return re.sub(r'[\s_.]','',text.casefold())

def candidates(chain,names):
    key=norm(chain[-1])
    return [name for name in names if norm(name)==key]

def timing(v,animations):
    name=v['片段候选']
    if not name:return None
    dt=round(abs(animations[name]['秒']-v['站点秒']),5)
    return dict(模型秒=animations[name]['秒'],绝对时差秒=dt,时差超阈值=dt>.1,
              组合或多段=bool(v['站点记录']['group'] or len(v['选中链'])>1))

def metrics(a,height):
    if '关节核验失败' in a or not a['首尾关节校验数']:return dict(限制='关节核验未通过')
    ts=a['采样秒'];regions=a['区域']
    if len(ts)<2:return dict(限制='单点')
    lookup={n.lower().removesuffix('_skn'):n for n in regions}
    center=next((lookup[j] for j in ('chest','spine2','spine_02','pelvis','hip') if j in lookup),None)
    if center is None:return dict(限制='缺躯干参照')
    ref=regions[center]
    out={}
    for bone,r in regions.items():
        if bone==center:continue
        bad=set(r['离群样本'])|set(ref['离群样本'])
        coords=[tuple((p-q)/height for p,q in zip(x,y)) for x,y in zip(r['顶点均值坐标'],ref['顶点均值坐标'])]
        steps=[i for i in range(1,len(ts)) if i not in bad and i-1 not in bad]
        if not steps:continue
        delta={i:ts[i]-ts[i-1] for i in steps}
        velocity={i:tuple((x-y)/delta[i] for x,y in zip(coords[i],coords[i-1])) for i in steps}
        lengths={i:dist(coords[i],coords[i-1]) for i in steps}
        speed={i:d/delta[i] for i,d in lengths.items()}
        peak=max(speed,key=speed.get)
        accel=[2*dist(velocity[i],velocity[i-1])/(delta[i]+delta[i-1]) for i in steps if i-1 in velocity]
        good=[v for i,v in enumerate(coords) if i not in bad]
        out[bone]=dict(有效步数=len(steps),有效比例=round(len(steps)/(len(ts)-1),5),
            路径长=round(sum(lengths.values()),5),三轴跨度=[round(max(t)-min(t),5) for t in zip(*good)],
            首尾距离=round(dist(coords[0],coords[-1]),5) if 0 not in bad and len(ts)-1 not in bad else None,
            速度峰值=round(speed[peak],5),峰值秒=round((ts[peak]+ts[peak-1])/2,5) if speed[peak]>1e-5 else None,
            加速度峰值=round(max(accel),5) if accel else None)
    return dict(参照=center,参考高=height,区域=out)

def classify(c,k,sid,model,register):
    def matches(r):
        return r.get('skinId')==sid and r.get('modelSHA256')==model and r.get('name')==c['name']
    entry=c.get('modelOnly',{})
    if matches(entry) and entry.get('formKey')==k:return entry
    if k=='base':
        for r in register:
            if matches(r):return {**r,'category':r.get('category','无可见动画')}
    return None

def snapshot(l,root):
    version=l['来源']['版本']
    path=root/'.agents/运行/特征缓存'/(version+'.json')
    check(sha(path)==l['来源']['快照摘要'],'技能快照已变')
    z=read(path);hero=z['data'][l['身份']['代号']]
    check(z['version']==version and hero['key']+'000'==l['身份']['原皮ID'] and hero['title']==l['身份']['英雄'],'快照身份不一致')
    l['基础属性']=dict(资源类型=hero.get('partype'),属性原值=hero['stats'])
    for k,s in zip('QWER',hero['spells'],strict=True):
        row=l['技能'][k]
        check(row['端游技能ID']==s['id'] and row['端游']==s['description'],'技能原文或ID变化 '+k)
        row['数值原文']={key:s.get(key) for key in ('maxrank','cooldown','cost','costType','range','maxammo','resource')}
        row['待解析变量']=sorted(set(re.findall(r'{{\s*([^{}]+?)\s*}}',str(row.get('详情') or '')+' '+str(s.get('resource') or ''))))
        row['数值提示']=[name for name in ('cost','range','cooldown') if any(v<=0 or v>=10000 for v in s.get(name,[]))]

def upgrade_l1(l,root):
    from regions import measure
    root=Path(root)
    snapshot(l,root)
    registry=root/'.agents/报表/无可见动画.json'
    reg=read(registry);sid=l['身份']['原皮ID']
    l['测量版本']='1.1'
    l['增补来源']=dict(例外登记摘要=sha(registry),计算脚本={n:sha(Path(__file__).with_name(n)) for n in ('features.py','regions.py')})
    for k,f in {**l['形态'],**l.get('独立伙伴',{})}.items():
        folder=root/f['来源']['目录']
        check(sha(folder/'档案.json')==f['来源']['档案摘要'] and sha(folder/'六视图/清单.json')==f['来源']['视图清单摘要'],'档案或六视图清单已变 '+k)
        src=read(folder/'档案.json');views=read(folder/'六视图/清单.json')
        model=f['模型']['摘要']
        check(src['skinId']==sid and src.get('formKey','base')==k and model==views['sourceSHA256']==src['model']['sha256']==sha(folder/f['模型']['文件']),'来源身份冲突 '+k)
        for view in f['六视图'].values():
            file=folder/view['文件']
            check(sha(file)==views['files'][file.name]['sha256'],'六视图文件变化 '+k)
        f['局部实测']=measure(folder,f,sid)
        height=f['局部实测']['参考高']
        if 'Blender' in f:
            f['相对运动']={name:metrics(a,height) for name,a in f['Blender']['动画'].items()}
        records={c['file']:c for c in src['clips'] if c.get('file')}
        check(l['来源'].get('仅预检') or len(f['视频'])==len(records),'视频数异常')
        for v in f['视频'].values():
            c=records[v['文件']]
            check(v['摘要']==c['sha256'] and v['入口']==c['name'] and v['选中链']==[s.strip() for s in c['selected'].split('·')],'视频源已变 '+v['入口'])
            opts=candidates(v['选中链'],f['动画'])
            v['同名候选']=opts;v['片段候选']=opts[0] if len(opts)==1 else None
            v['匹配依据']='选中链末项唯一' if v['片段候选'] else '初始姿势' if v['入口']=='初始姿势' else '同名歧义' if opts else '无同名'
            v['方向数值']=re.findall(r'(?<![a-zA-Z0-9])[+-]?(?:45|90|135|179|180)(?!\d)',v['选中链'][-1])
            v['站点记录']={n:c[n] for n in ('fx','group','cameraWheel','cameraTiltDrag','cameraPanY','cameraAngle','redirect','selectedEnd','edgeFrames','checkedFrames','modelCut') if n in c}
            v['时长对照']=timing(v,f['动画'])
        f['片名未匹配']=sorted(set(f['动画'])-{v['片段候选'] for v in f['视频'].values()})
        f['无视频例外']=[];f['未读取入口']=[]
        for c in src['clips']:
            if c.get('file') and not l['来源'].get('仅预检'):continue
            r=classify(c,k,sid,model,reg)
            if r:f['无视频例外'].append(r)
            else:f['未读取入口'].append(c['name'])
    notes=[
        '选中链末项仅去空白、下划线和点号，保留角度符号。方向数值来自名称。站点 fx 是元数据。时差超过 0.1 秒仅作核查线索，组合视频不与片段强制对齐。',
        '属性、冷却、距离和消耗等为同版本快照原值。数值提示标记非正或不小于一万的字段。变量未替换，不能直接换算伤害。',
        '参考姿势取可见材质。局部按子树权重≥0.5，保留实测区域或绑定子树至少25点的非空区域。中心为外框中点。长边比参考高以主模型参考高度为分母。父子区域重叠。组合姿势按清单加入伙伴投影，伙伴单独标明。',
        '六向正交投影384方图，最近面至少两顶点属于区域。前景分母为原图缩小后alpha≥128且命中模型的像素，外缘分母为其中每行每列首尾的并集。未命中视角省略。主辅色取4位通道色箱前两项均色，少于16像素不统计。明度为RGB的0.2126、0.7152、0.0722加权值，非发光参数。',
        '相对运动按Blender区域中心减去同帧参照中心，再除参考高。只消除平移。路径、跨度按参考高计，速度和加速度按秒差分，峰值时刻为区间中点，剔除任一方离群的步长。']
    l['口径']=list(dict.fromkeys(l['口径']+notes))
    return l
