"""根据来源补入 1.1 字段。未核实的动作阶段和局部运动只提供观察线索。"""
import re
from collections import defaultdict
from features import check

def active_review_notes(notes):
    """仅过滤历史网页槽位核对事项，保留同一动作的其他缺证记录。"""
    return [r for r in notes if r['事项'].split(' · ')[-1] not in
            ('网页槽位待对照', '网页技能槽位待对照', '站点槽位待对照')]

RULES=[
    (r'(?:into|to)(?:idle|run|walk|attack|spell|combat)|transition','过渡'),
    (r'(?:windup|start|intro|lead[in]+|charge|in)(?:\d*|idle)$','起势'),
    (r'(?:loop|channel|hold|cycle)(?:\d*)$','持续'),
    (r'recast\d*$','重施'),
    (r'(?:release|cast|shoot|fire)\d*$','释放'),
    (r'(?:out|finish|end|winddown|windupend|recover|exit|land)\d*$','收势'),
]
def hint(v):
    if v['帧数']<=6:return None,None
    text=re.sub(r'[\s_.]','',v['选中链'][-1].lower())
    text=re.sub(r'-?(?:45|90|135|179|180)$','',text)
    for pattern,phase in RULES:
        hit=re.search(pattern,text)
        if hit and (hit[0] not in ('in','out','end') or re.search(r'(?:[\s_.0-9]|[a-z](?=[A-Z]))'+hit[0]+r'$',v['选中链'][-1],re.I)):
            return phase,'选中链末项含 '+hit[0]+'，仅作检索提示'
    return None,None

def activity(f,cand):
    m=f.get('相对运动',{}).get(cand,{}).get('区域',{})
    valid=[b for b,r in m.items() if r['有效比例']==1 and r['路径长']>.01]
    return sorted(valid,key=lambda b:-m[b]['路径长'])[:3]

def action_fields(a,f,v):
    phase,basis=hint(v)
    if not a.get('阶段提示'):
        a.update(阶段提示=phase,阶段依据=basis)
    if not a.get('关联依据'):
        a['关联依据']='原有阶段标注，见证据限定' if a['关联事件'] else None
    a['发力判读']='已标注' if a['参与发力'] else '不适用' if a['名称']=='初始姿势' else '未判定'
    a['活动区域']=activity(f,v['片段候选'])

def typed(p):
    """只补旧稿缺少的字段，保留已有事件条件、状态和武器关系。"""
    for e in p['行为事件']:
        cond=e['前置事件']+e['要求状态']
        e.setdefault('技能归属','hero')
        e.setdefault('效果起点',None)
        e.setdefault('同一目标',True if re.search(r'同一(?:个)?(?:目标|敌人)|相同目标',e['触发条件']+e['结果']) else None)
        e.setdefault('条件组合','单项' if len(cond)==1 else '见触发条件' if cond else None)
    for r in p['状态']:
        r.setdefault('附着对象ID','hero' if r['附着对象'] in ('自身',p['英雄']['名称']) else None)
        for key in ('进入事件','退出事件','可共存','互斥'):
            r.setdefault(key,[])
    p.setdefault('规则武器',[])


def upgrade_l2(l,p):
    check(p['版本']=='open-1.0','迁移输入必须是 open-1.0')
    p['版本']='open-1.1'
    typed(p)
    # 只沿用输入对象已有的空间描述与部件特征。
    dim=p['十维语义'][2]
    for desc in dim['形态描述']:
        for obj in p['对象']:
            if desc['形态'] not in obj['适用形态'] or obj['类别'] not in ('N3','N4'):
                continue
            text=obj['空间特征'] if obj['类别']=='N3' else obj['形态描述']
            if text and text not in desc['描述']:
                desc['描述']+=' 【'+obj['名称']+'】'+text
            dim['证据']=list(dict.fromkeys(dim['证据']+obj['证据']))
    forms=l['形态'];evidence=p['证据']
    def add(id,name,ptr):
        check(id not in evidence,'重复证据 '+id)
        evidence[id]=dict(名称=name,L1路径=ptr,链接='L1.json',抽帧=None,秒=[])
    # 将具体数值和骨骼名放在证据表，避免把骨骼名称写成已识别对象。
    for k,f in forms.items():
        add(k+'.regions',f['名称']+'局部色彩与轮廓','/形态/'+k+'/局部实测')
        for angle,stats in f['局部实测']['视图核对'].items():
            if stats['覆盖率']<.95:
                p['待核验'].append(dict(事项=f['名称']+' · 局部投影覆盖受限',说明=f"{angle}对应面覆盖率为 {stats['覆盖率']:.1%}，局部颜色和边缘占比仅适用于已对齐部分。",证据=[k+'.regions',k+'.'+angle]))
        for d in p['十维语义'][1:5]:d['证据'].append(k+'.regions')
        for d in p['十维语义'][3]['形态描述']:
            if d['形态']!=k:continue
            area=f['局部实测']['区域']
            head=next((n for n in area if n.lower().removesuffix('_skn')=='head'),None)
            if head:
                top=area[head]['视角'].get('正视图')
                if top and top['像素']>=16:
                    d['描述']+=f" 正视时，{head} 子树（含附属部件）占可对应前景的 {top['前景占比']:.1%}，占外缘的 {top['外缘占比']:.1%}。"
                    if top['主辅色']:
                        color=top['主辅色'][0]
                        text=next(x for x in p['十维语义'][4]['形态描述'] if x['形态']==k)
                        text['描述']+=f" 正视的 {head} 子树内，最常见色箱约为 {color['色值']}，占该区域 {color['占比']:.1%}。"
        for name in f.get('相对运动',{}):
            add(k+'.relative.'+name,f['名称']+'相对运动 '+name,'/形态/'+k+'/相对运动/'+name)
    same=defaultdict(list);extra=[]
    for a in p['动作']:
        k=a['形态'];f=forms[k];i=a['id'];v=f['视频'][i.split('.')[-1]];n=v['片段候选']
        check(v['入口']==a['名称'] and v['选中链']==a['选中链'],'选中链已变 '+i)
        if a['动画候选']!=n:
            check(not a['动画候选'] and n,'已有匹配变化 '+i)
            a['动画候选']=n
            a['证据']+=[k+'.ani.'+n,k+'.mesh.'+n]
            text=(a['证据限定'] or '').replace('未唯一匹配模型片段，保留网页入口与视频。','')
            a['证据限定']='按选中链保留方向符号后得到唯一片名候选，方向待核对。'+text
            if v['时长对照']['时差超阈值']:
                extra.append(dict(事项='方向候选时差较大',说明=f"{i} 站点和模型相差 {v['时长对照']['绝对时差秒']:g} 秒，分别保留时间轴。",证据=[i,k+'.mesh.'+n]))
        action_fields(a,f,v)
        if n:
            a['证据'].append(k+'.relative.'+n)
            same[k,n].append(a)
    existing={(r['起点'],r['终点']) for r in p['关系'] if r['关系说明']=='共用模型片段'}
    for (k,n),group in same.items():
        first=group[0]['id']
        for a in group[1:]:
            if (a['id'],first) not in existing and (first,a['id']) not in existing:
                p['关系'].append(dict(起点=a['id'],终点=first,关系说明='共用模型片段',成立条件='同形态下两个入口的候选均为 '+n+'。',证据=[a['id'],first]))
    pending=[]
    for r in active_review_notes(p['待核验']):
        if r['事项'].endswith((' · 未读取入口',' · 片名未匹配')):continue
        pending.append(r)
    for k,f in forms.items():
        for label in ['片名未匹配','未读取入口']:
            if f[label]:pending.append(dict(事项=f['名称']+' · '+label,说明='、'.join(f[label]),证据=[k+'.model']))
        if f['无视频例外']:
            add(k+'.exceptions',f['名称']+'无视频登记','/形态/'+k+'/无视频例外')
            for row in f['无视频例外']:
                pending.append(dict(事项='范围说明 · '+row['category'],说明=row['name']+'。'+row['reason'],证据=[k+'.exceptions']))
    p['待核验']=pending+extra
    return p

def action_events(p):
    """按动作号返回全部已关联事件，首项为单值入口，旧档缺关系时仍可读。"""
    events={e['id']:e for e in p['行为事件']}
    actions={a['id']:a for a in p['动作']}
    links=defaultdict(list)
    for edge in p['关系']:
        if edge['关系说明']!='对应技能事件':continue
        i,eid=edge['起点'],edge['终点']
        check(i in actions and eid in events,'技能事件关系端点无效 '+i)
        check(actions[i]['形态'] in events[eid]['适用形态'],'动作串形态 '+i)
        check(eid not in links[i],'重复的动作事件关系 '+i+' '+eid)
        links[i].append(eid)
    result={}
    for i,a in actions.items():
        first=a['关联事件']
        others=links.get(i,[])
        check(not others or first in others,'动作与事件关系不一致 '+i)
        result[i]=[first]+[e for e in others if e!=first] if first else []
    return result

def validate_v11(l,p):
    from features import candidates,timing,metrics
    from reviewed_l1 import validate_review
    validate_review(l,p,action_events(p))
    objects={o['id']:o for o in p['对象']}
    states={s['id'] for s in p['状态']}
    events={e['id'] for e in p['行为事件']}
    check(l['基础属性']['属性原值'] and all(l['技能'][k]['数值原文']['maxrank'] for k in 'QWER'),'基础属性或技能缺测')
    for k,f in {**l['形态'],**l.get('独立伙伴',{})}.items():
        local=f['局部实测']
        check(local['参考高']>0 and set(local['视图核对'])==set(f['六视图']) and len(f['六视图'])==6,'局部视图不齐')
        for x in local['区域'].values():
            for y in x['视角'].values():
                check(0<=y['前景占比']<=1 and 0<=y['外缘占比']<=1,'局部投影占比异常')
        check(f['菜单数']==len(f['视频'])+len(f['无视频例外'])+len(f['未读取入口']),'菜单统计不平')
        for exc in f['无视频例外']:
            check(exc['modelSHA256']==f['模型']['摘要'] and exc['skinId']==l['身份']['原皮ID'] and exc.get('formKey','base')==k,'例外身份不符')
        for v in f['视频'].values():
            check(len(v['抽帧观测'])==len(v['证据帧']) and all(abs(x['秒']-i/v['帧率'])<=.0001 and 0<=x['画幅占比']<=1 for i,x in zip(v['证据帧'],v['抽帧观测'])),'抽帧观测缺失')
            opts=candidates(v['选中链'],f['动画'])
            check(opts==v['同名候选'] and v['片段候选']==(opts[0] if len(opts)==1 else None),'方向或候选错配')
            check(timing(v,f['动画'])==v['时长对照'],'时间轴错配')
        check(f['片名未匹配']==sorted(set(f['动画'])-{v['片段候选'] for v in f['视频'].values()}),'未匹配清单异常')
        if 'Blender' in f:
            check(f['相对运动'].keys()==f['动画'].keys(),'相对运动覆盖缺失')
            for name,a in f['Blender']['动画'].items():
                check(f['相对运动'][name]==metrics(a,local['参考高']),'相对运动异常 '+name)
    for obj in objects.values():
        if obj['类别']=='N3':check(obj['空间特征'].strip()!=obj['运动特征'].strip(),'位置与运动重复 '+obj['名称'])
        if obj['类别']=='N4':
            for k in obj['适用形态']:check(obj['形态描述'].strip()!=objects[k]['形态描述'].strip(),'部件复用主体 '+obj['名称'])
    for a in p['动作']:
        check((a['发力判读']=='已标注')==bool(a['参与发力']),'发力判读不符')
        for edge in p['关系']:
            if edge['起点']==a['id'] and edge['关系说明'] in ('主要发力','仅可见','随动','支撑'):
                check(a['形态'] in objects[edge['终点']]['适用形态'] and (edge['终点'] in a['参与发力'])==(edge['关系说明']=='主要发力'),'参与关系错配 '+a['id'])
        check(bool(a['阶段提示'])==bool(a['阶段依据']) and bool(a['关联依据'])==bool(a['关联事件']),'缺少依据')
        check(a['活动区域']==activity(l['形态'][a['形态']],a['动画候选']),'活动区域错配')
    for e in p['行为事件']:
        check(e['技能归属']=='hero' and e['效果起点'] in {*objects,None,'hero'},'未知效果起点')
    for r in p['状态']:
        check(r['附着对象ID'] in {*objects,None,'hero'} and set(r['进入事件']+r['退出事件'])<=events,'状态事件错配')
        check(set(r['互斥']+r['可共存'])<=states-{r['id']} and not set(r['互斥'])&set(r['可共存']),'状态关系冲突')
    check(len({r['id'] for r in p['规则武器']})==len(p['规则武器']),'规则武器重复')
    for w in p['规则武器']:
        check(w['主手事件'] in events and set(w['证据'])<=p['证据'].keys() and w['模型对象'] in {*objects,None},'规则武器错配')
