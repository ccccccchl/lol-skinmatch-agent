# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema>=4.20,<5"]
# ///
"""为 open-1.0 或 open-1.1 档案创建草稿，或只读核验档案。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
from jsonschema import Draft202012Validator
import mesh_semantics as mesh
from semantics_v11 import action_fields,typed,validate_v11

HOME=Path(__file__).resolve().parents[1]
def read(p):return json.loads(p.read_text('utf-8-sig'))
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def require(test,msg):
    if not test:raise ValueError(msg)
SCHEMA=read(HOME/'references/L2.schema.json')
def get_forms(l):
    return l.get('形态') or {'base':l}
def source(l,path):
    meta=l['来源']
    require(meta.get('平台','端游')=='端游' and '原皮ID' in l['身份'],'需要有端游身份的正式 L1')
    patch=meta.get('版本') or meta['端游版本']
    return dict(原皮ID=l['身份']['原皮ID'],平台='端游',补丁=patch,文件=path.name,摘要=digest(path))
def draft(path,root,out):
    l=read(path)
    forms=get_forms(l)
    mesh.validate(l)
    E={};A=[];O=[];H=[];warnings=[]
    def rel(p):return Path(os.path.relpath(p,path.parent)).as_posix()
    def add(i,label,ptr,href,strip=None,ts=None):
        require(i not in E,'重复证据 '+i)
        E[i]=dict(名称=label,L1路径=ptr,链接=rel(href),抽帧=strip,秒=ts or [])
    def folder(j):
        m=j['来源']
        return root/(m.get('目录') or m['原皮目录'])
    intro=folder(forms['base'])/'英雄介绍.md'
    add('bio','背景故事','/身份/背景',intro)
    for k,v in l['技能'].items():add(k,k+' · '+v['名称'],'/技能/'+k,intro)
    for k,j in forms.items():
        label=j.get('名称','基准形态')
        ptr='/形态/'+k+'/' if '形态' in l else '/'
        base=folder(j)
        add(k+'.model',label+'模型',ptr+'模型',base/'档案.json')
        for n,r in j['六视图'].items():add(k+'.'+n,label+' · '+n,ptr+'六视图/'+n,base/r['文件'])
        for n in j['动画']:add(k+'.ani.'+n,label+' · '+n,ptr+'动画/'+n,path)
        measured=j.get('Blender')
        refs=[k+'.model']
        if measured:
            add(k+'.bind',label+' · 参考网格',ptr+'Blender/参考网格',path)
            refs.append(k+'.bind')
            for n,a in measured['动画'].items():
                add(k+'.mesh.'+n,label+' · Blender · '+n,ptr+'Blender/动画/'+n,path)
                if any(x['离群顶点'] for x in a['逐帧包围盒']):
                    warnings.append(dict(事项=label+' · '+n+' · 离群采样',说明=mesh.observation(a),证据=[k+'.mesh.'+n]))
        for n,v in j['视频'].items():
            uid=n if k=='base' else k+'.'+n
            ts=[round(f/v['帧率'],3) for f in v['证据帧']]
            add(uid,label+' '+n+' · '+v['入口'],ptr+'视频/'+n,base/v['文件'],v['抽帧'],ts)
            ev=[uid]
            note=''
            candidate=v['片段候选']
            if candidate:
                ev.append(k+'.ani.'+candidate)
                if measured:
                    ev.append(k+'.mesh.'+candidate)
                    note=mesh.observation(measured['动画'][candidate])
            A.append(dict(id=uid,形态=k,名称=v['入口'],选中链=v['选中链'],动画候选=candidate,关联事件=None,
                          参与发力=[],画面描述=note,证据限定=None,证据=ev))
        for t in ['片名未匹配','未读取入口']:
            if j.get(t):warnings.append(dict(事项=label+' · '+t,说明='、'.join(j[t]),证据=[k+'.model']))
        H.append(dict(id=k,名称=label,普攻方式='',主动入口={},随身武器=[],部件=[],证据=refs))
        O.append(dict(id=k,类别='主体' if k=='base' else 'N1',名称=label,适用形态=[k],
                      形态描述='',空间特征=mesh.reference(measured)[0] if measured else '',运动特征='',视觉识别特征='',证据=refs))
    dims=[]
    for item in SCHEMA['properties']['十维语义']['prefixItems']:
        props=item['properties']
        dims.append(dict(编号=props['编号']['const'],维度=props['维度']['const'],综合描述='',
                         形态描述=[dict(形态=k,描述='') for k in forms],证据=[]))
    for k,j in forms.items():
        if 'Blender' in j:
            for idx,note in zip((1,3),mesh.reference(j['Blender'])):
                dim=dims[idx]
                next(d for d in dim['形态描述'] if d['形态']==k)['描述']=note
                dim['证据'].append(k+'.bind')
    hero=l['身份']
    data=dict(版本='open-1.0',来源=source(l,path),英雄=dict(id='hero',名称=hero['英雄'],称号=hero['称号'],简介='',证据=['bio']),
              检索标签=[],形态=H,十维语义=dims,对象=O,状态=[],行为事件=[],动作=A,关系=[],待核验=warnings,证据=E)
    if l.get('测量版本')=='1.1':
        data['版本']='open-1.1'
        typed(data)
        for a in A:
            j=forms[a['形态']]
            action_fields(a,j,j['视频'][a['id'].split('.')[-1]])
    with out.open('x',encoding='utf8') as f:json.dump(data,f,ensure_ascii=False,indent=2)
    print('草稿',out,'形态',len(H),'动作',len(A),'证据',len(E),'空字段需读证据后补写。')

def check(path,out):
    l=read(path);p=read(out);forms=get_forms(l)
    mesh.validate(l)
    errors=sorted(Draft202012Validator(SCHEMA).iter_errors(p),key=lambda e:e.json_path)
    if errors:raise ValueError(f'结构错误 {len(errors)} 处\n'+'\n'.join(e.json_path+' '+e.message[:140] for e in errors[:12]))
    expected_version='open-1.1' if l.get('测量版本')=='1.1' else 'open-1.0'
    require(p['版本']==expected_version and p['来源']==source(l,path),'L1 摘要、版本或来源已变')
    require(not l['来源'].get('仅预检'),'预检无视频证据，请先完整提取')
    require((p['英雄']['名称'],p['英雄']['称号'])==(l['身份']['英雄'],l['身份']['称号']),'英雄不一致')
    def keyset(rows,k='id'):
        ids={r[k] for r in rows}
        require(len(ids)==len(rows),'重复 '+k)
        return ids
    objects={r['id']:r for r in p['对象']}
    fs=keyset(p['形态']);states=keyset(p['状态'])
    require(set(forms)<=fs and 'base' in fs,'L1 形态未覆盖')
    require([r['id'] for r in p['对象'] if r['类别']=='主体']==['base'],'应有一个 base 主体')
    require({i for i,r in objects.items() if r['类别']=='N1'}==fs-{'base'},'N1 与形态索引不一致')
    require(all(r['类别'] in ('主体','N1','N2','N3','N4') for r in p['对象']) and all(r['类别']=='N5' for r in p['状态']),'N 类型不正确')
    events={r['id']:r for r in p['行为事件']}
    records=[p['英雄']]+p['对象']+p['状态']+p['行为事件']+p['动作']
    ids=keyset(records)
    keyset(p['检索标签'],'编码');keyset(p['检索标签'],'标签')
    for t in p['检索标签']:require(set(t['关联记录'])<=ids,'标签悬空 '+t['编码'])
    for d in p['十维语义']:require(keyset(d['形态描述'],'形态')==fs,'缺形态描述 '+d['维度'])
    for r in p['对象']+p['状态']+p['行为事件']:require(set(r['适用形态'])<=fs,'未知形态 '+r['id'])
    for r in p['关系']:require({r['起点'],r['终点']}<=ids,'关系悬空 '+r['起点'])
    for row in p['形态']:
        for field,kind in [('随身武器','N3'),('部件','N4')]:
            for i in row[field]:
                obj=objects[i]
                require(obj['类别']==kind and row['id'] in obj['适用形态'],'错用装备或部件 '+i)
        for slot,i in row['主动入口'].items():
            require(events[i]['槽位']==slot and row['id'] in events[i]['适用形态'],'主动入口错配 '+i)
    for i,x in events.items():
        require(x['执行者'] in objects or x['执行者']==p['英雄']['id'],'无效执行者 '+i)
        require(set(x['要求状态'])<=states and set(x['前置事件'])<=events.keys() and i not in x['前置事件'],'条件悬空 '+i)
        require(x['切换至'] in fs|{None},'切换目标不存在 '+i)
    require({x['槽位'] for x in events.values()}==set(l['技能']),'行为事件应覆盖 L1 各技能槽')
    E=p['证据']
    for r in records+p['形态']+p['十维语义']+p['关系']+p['待核验']:
        require(set(r['证据'])<=E.keys(),'未定义证据 '+str(r['证据']))
    videos={}
    for k,j in forms.items():
        prefix='/形态/'+k if '形态' in l else ''
        for n,v in j['视频'].items():videos[prefix+'/视频/'+n]=(k,v)
    for i,e in E.items():
        v=l
        for part in e['L1路径'].removeprefix('/').split('/'):
            v=v[int(part)] if isinstance(v,list) else v[part]
        require((out.parent/e['链接']).is_file(),'证据文件缺失 '+i)
        if '/Blender/' in e['L1路径']:
            require((out.parent/e['链接']).resolve()==path,'Blender 证据未指向当前 L1 '+i)
        if e['L1路径'] in videos:
            require(digest(out.parent/e['链接'])==v['摘要'],'视频摘要不符 '+i)
            require(e['抽帧'] and digest(out.parent/e['抽帧'])==v['抽帧摘要'],'抽帧已变 '+i)
            require(len(e['秒'])==len(v['证据帧']) and all(abs(t-n/v['帧率'])<=.001 for t,n in zip(e['秒'],v['证据帧'])),'抽样时间不符 '+i)
    seen=set()
    for a in p['动作']:
        pointers={E[k]['L1路径'] for k in a['证据']} & videos.keys()
        require(len(pointers)==1,'动作需绑定自身视频 '+a['id'])
        ptr=pointers.pop();form,v=videos[ptr]
        require(ptr not in seen and form==a['形态'] and v['入口']==a['名称'] and v['选中链']==a['选中链'] and a['动画候选']==v['片段候选'],'入口、形态或片名错配 '+a['id'])
        seen.add(ptr)
        if 'Blender' in forms[form]:
            expected='/形态/'+form+'/Blender/动画/'
            candidate=v['片段候选']
            measured={E[k]['L1路径'] for k in a['证据'] if '/Blender/动画/' in E[k]['L1路径']}
            require(measured==({expected+candidate} if candidate else set()),'Blender 片段引用错配 '+a['id'])
        event=a['关联事件']
        if event:
            require(form in events[event]['适用形态'],'动作串形态 '+a['id'])
            # 只检查明确引用本站点标记的来源陈述。独立动作证据不以网页槽位为准。
            if a.get('关联依据')=='站点槽位与事件记录':
                require(events[event]['槽位']==v.get('网页标签'),'关联依据与引用的站点标记不符 '+a['id'])
        for ref in a['参与发力']:
            require(ref in objects and form in objects[ref]['适用形态'],'发力对象串形态 '+ref)
    require(seen==videos.keys(),'视频入口未全部登记')
    if p['版本']=='open-1.1':validate_v11(l,p)
    print(json.dumps({'核验':'通过','英雄':p['英雄']['名称'],**{k:len(v) for k,v in p.items() if isinstance(v,list)}},ensure_ascii=False))

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('mode',choices=['draft','check'])
    cli.add_argument('l1',type=Path)
    cli.add_argument('--file',type=Path,help='同目录文件名')
    cli.add_argument('--root',type=Path,default=Path.cwd(),help='生成草稿时使用的项目根目录')
    args=cli.parse_args()
    try:
        path=args.l1.resolve()
        out=path.parent/(args.file or ('L2.草稿.json' if args.mode=='draft' else 'L2.json'))
        require(out.resolve().parent==path.parent and path!=out.resolve(),'输出须与 L1 同目录且文件名不同')
        if args.mode=='draft':draft(path,args.root.resolve(),out)
        else:check(path,out)
    except (KeyError,TypeError,ValueError,OSError,IndexError) as exc:cli.exit(1,f'未通过：{exc}\n')

