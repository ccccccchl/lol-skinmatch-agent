"""从已审核的离线快照生成 JSON、CSV 形态清单，不更改原皮资料。"""
import json, re, collections, struct, sys, csv, html, hashlib
from pathlib import Path
OUT=Path(__file__).resolve().parent
sys.path.insert(0,str(OUT.parent/'skills/lol-hero-library/scripts'))
sys.dont_write_bytecode=True
from project_paths import ROOT, LIB, RUNTIME
def read(p):
    return json.loads(p.read_text('utf-8-sig'))
def save(p,obj):
    (OUT/p).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
def rows(f,n):
    return [s.split('|',n-1) for s in (OUT/f).read_text('utf8').splitlines()[1:] if s.strip()]
def plain(s):
    return html.unescape(re.sub('<[^>]*>','',s))
def expect(b,msg):
    if not b: raise ValueError(msg)
dd=read(RUNTIME/'特征缓存/16.24.1.json')
roster=read(RUNTIME/'站点目录.json')
folders={p.parent.name.split('_')[0]:p.parent for p in LIB.glob('*/档案.json')}
vlines=[json.loads(l) for l in (OUT/'只读核验.jsonl').read_text('utf-8-sig').splitlines() if l.strip()]
verified={t['skinId']:t for t in vlines[:-1]}
data=dd['data']
expect(set(roster)==set(folders)==set(verified)=={z['key']+'000' for z in data.values()},'目录、原皮、核验快照或技能清单有变化，请重新审核')
policy=rows('归类依据.psv',3)
bypass={k:[cat,note] for k,cat,note in policy}
expect(len(policy)==len(bypass) and set(bypass)==set(data),'归类需一人一行')
rules=collections.defaultdict(list)
for k,*r in rows('形态规则.psv',10):
    expect(k in data and len(r)==9,'形态规则有误 '+k)
    rules[k].append(r)
# 复核优先级和计数互相独立。只有新证据或人工决定才修改计数。
boundary=set('Renekton Nasus Volibear Kennen Rammus Vladimir Yuumi Aphelios Vayne Jinx Riven Zeri Kaisa Khazix Senna DrMundo Evelynn Briar Kayle KSante Udyr Yunara Jayce Zac Quinn Yone'.split())
template={'Neeko':dict(目标='允许伪装的英雄或地图单位',继承=['显示模型','外观动作'],保留=['本体技能','本体身份']),
          'Viego':dict(目标='被占据的敌方英雄',继承=['显示模型','动作','基础技能','装备'],保留=['本体身份','自身终极技能规则'])}
def package(k,base,forms):
    ids=[f['id'] for f in forms]
    links=[]
    def edge(a,b,t):links.append(dict(从=a,到=b,条件=t))
    for j,f in enumerate(forms):
        src=ids[j-1] if k=='Kayle' and j else 'base'
        if k=='Udyr':
            for v in ids:
                if v!=f['id']: edge(v,f['id'],f['进入'])
        edge(src,f['id'],f['进入'])
        if f['类型']=='生命':
            if k in ['Anivia','Zac']:edge(f['id'],'base','复生成功')
            edge(f['id'],'@dead','重组或孵化失败' if k in ['Anivia','Zac'] else f['退出'])
        elif f['类型'] not in ['成长','分支']:
            edge(f['id'],'base',f['退出'])
    expect(len(ids)==len(set(ids)) and 'base' not in ids,'重复ID '+k)
    expect(all(t['到'] in ids+['base','@dead'] and t['从'] in ids+['base'] for t in links),'无效引用')
    return dict(基准=base,附加形态=forms,转换=links)

def form_assets(folder,base,key):
    root=folder/'形态'/key
    if not (root/'档案.json').is_file():return None
    d=read(root/'档案.json')
    expect(d['formKey']==key and all(d[k]==base[k] for k in ('skinId','title','slug','name'))
           and d['url']==base['url']+('&alias='+d['alias'] if d.get('alias') else ''),'形态身份错误 '+str(root))
    model=d.get('model',{})
    if not model.get('partsVerified') or not (root/'六视图/清单.json').is_file(): return None
    v=read(root/'六视图/清单.json')
    expect(v['formKey']==key and v['skinId']==base['skinId'] and v['siteLabel']==d['siteLabel']
           and v['sourceSHA256']==model['sha256'] and v['visible']==sorted(
               p['name'] for p in model['siteParts'] if p['visible']),'形态视图来源变化 '+str(root))
    def local(file):
        p=root/file
        expect(p.is_file() and p.resolve().is_relative_to(root.resolve()),'形态文件缺失或越界 '+str(p))
        return p.relative_to(folder).as_posix()
    clips=d['clips']
    passed=[c for c in clips if c.get('file') and 'edgeFrames' in c and not c.get('error')]
    model_only={}
    for i,c in enumerate(clips,1):
        entry=c.get('modelOnly')
        if (entry and 'file' not in c and entry.get('modelSHA256')==model['sha256']
                and entry.get('name')==c['name'] and entry.get('formKey')==d.get('formKey')
                and entry.get('skinId')==d['skinId'] and entry.get('category')=='仅保留模型动作'):
            model_only[f"{i:03} {c['name']}"]=entry['reason']
    pose=d.get('pose')
    partner=None
    fx=None
    if pose:
        expect(d.get('assetKind')=='pose' and pose==v['pose']
               and model['sha256']==base['model']['sha256'] and model['file']=='../../完整模型.glb'
               and pose['animation'] in base['model']['animationNames'],'形态动作来源变化')
        for c in clips:
            ref=base['clips'][c['sourceIndex']-1]
            expect(c['name']==ref['name'] and c['sha256']==ref['sha256'] and c['sourceFile']==ref['file'],'复用视频来源变化')
        if (root/'网页特效参考/清单.json').is_file():
            info=read(root/'网页特效参考/清单.json')
            expect(info['sourceSHA256']==model['sha256'] and info['url']==base['url']
                   and all(info[k]==pose[k] for k in ('animation','seconds'))
                   and [f['file'] for f in info['files']]==[s+'视图.png' for s in '正后左右俯仰'],'特效来源变化')
            fx=dict(说明=info['note'],清单=local('网页特效参考/清单.json'),图片=[])
            for f in info['files']:
                image=local('网页特效参考/'+f['file'])
                expect(hashlib.sha256((folder/image).read_bytes()).hexdigest()==f['sha256'],'特效图片变化')
                fx['图片'].append(image)
        if pose.get('companion'):
            rel=pose['companion']['path']
            expect(rel=='关联实体/valor' and base['slug']=='quinn','伙伴路径错误')
            val=read(folder/rel/'档案.json')
            expect(val.get('alias')=='quinnvalor' and val['model']['sha256']==pose['companion']['sha256'],'华洛来源变化')
            partner=dict(名称=val['formName'],目录=rel,模型=rel+'/完整模型.glb',总览=rel+'/六视图/六视图总览.png',
                         网页=val['url'],档案=rel+'/档案.json',视频=[rel+'/'+c['file'] for c in val['clips'] if c.get('file')])
    return dict(入口=d['siteLabel'],网址=d['url'],来源='主模型动作' if pose else '额外模型' if d.get('alias') else '形态按钮',
                模型=base['model']['file'] if pose else local('完整模型.glb'),模型摘要=model['sha256'],可见部件=v['visible'],
                姿势=pose,伙伴=partner,网页特效=fx,
                与基准共用GLB=model['sha256']==base['model']['sha256'],
                共用模型形态=[],同可见部件形态=[],
                总览=local('六视图/六视图总览.png'),视图=local('六视图/清单.json'),档案=local('档案.json'),
                GLB动画=model['animations'],网页入口=len(clips),通过视频=len(passed),
                已采独立动作=len({c.get('redirect',c['name']) for c in passed}),
                视频=[local(c['file']) for c in passed],待比对=d.get('unmatched',[]),
                **({'仅保留模型动作':model_only} if model_only else {}))
def build(k,z):
    sid=z['key']+'000'
    folder=folders[sid];d=read(folder/'档案.json');info=read(folder/'英雄介绍.json')
    view=read(folder/'六视图/清单.json')
    vr=verified[sid]
    expect(d['skinId']==sid==view['skinId'] and z['title']==d['name']==info['英雄'] and d['slug']==k.lower() and
           d['model']['sha256']==view['sourceSHA256'] and vr['modelOK'] and vr['viewsOK'],k+'身份或来源不匹配')
    with (folder/d['model']['file']).open('rb') as f:
        size=struct.unpack('<4s4I',f.read(20))[3];g=json.loads(f.read(size))
    anim=[a.get('name','') for a in g['animations']]
    expect(anim==d['model']['animationNames'] and len(d['clips'])==vr['entries'],k+'动作列表变化')
    hidden=[p['name'] for p in d['model']['siteParts'] if not p['visible']]
    clips={c['name']:c for c in d['clips']}
    def norm(t):return re.sub('[ _.\\-]','',t.casefold())
    files={norm(c['name']):c.get('file') for c in d['clips']}
    expect(info.get('平台')=='端游' and info['版本']==dd['version'] and info['英雄详细信息']['英雄 ID']==z['key'],k+'端游资料校验失败')
    tags={}
    for t,s in zip('PQWER',[z['passive']]+z['spells'],strict=True):
        entry=info['技能']['被动' if t=='P' else t]
        expect(entry['原文']==s['description'] and entry['名字']==s['name'],k+'技能资料不一致')
        tags[t]=dict(名称=entry['名字'],描述=entry['描述'])
    base=rules[k][0][0] if rules[k] else '原皮常态'
    forms=[]
    for ref,key,name,kind,slots,trigger,exit_,fields,pattern in rules[k]:
        expect(ref==base and set(slots)<=set(tags),k+'基准或技能错误')
        rx=re.compile(pattern,re.I)
        hit=[a for a in anim if rx.search(a)]
        parts=[p for p in hidden if rx.search(p)]
        videos=list(dict.fromkeys(files[norm(a)] for a in hit if files.get(norm(a))))
        source='动态目标' if kind=='动态' else ('隐藏部件与动画' if parts and hit else '隐藏部件' if parts else '动画线索' if hit else '技能文本')
        form=dict(id=key,名称=name,类型=kind,继承='base',来源槽=list(slots),进入=trigger,退出=exit_,覆盖域=fields.split(','),
                  参考类型=source,候选动画=hit,候选部件=parts,对应入口视频=videos,
                  形态素材状态='运行时引用' if kind=='动态' else '未独立验收',
                  外部引用=template.get(k),L1差量=None,L2差量={'名称':name,'触发':trigger})
        item=form_assets(folder,d,key)
        if item:
            status='动作姿势六视图及原片已提取' if item['姿势'] else '模型与六视图已入库'
            if item['姿势'] and item['姿势'].get('structuralPreview'):status='结构示意，网页黑雾见视频'
            if item['网页特效']:status='结构六视图、网页特效参考及原片已提取'
            form.update(形态素材=item,基准线索=source,参考类型=item['来源'],形态素材状态=status)
        forms.append(form)
    for f in forms:
        item=f.get('形态素材')
        if item:
            same=[g['形态素材'] for g in forms if g is not f
                  and g.get('形态素材',{}).get('模型摘要')==item['模型摘要']]
            item['共用模型形态']=[a['入口'] for a in same]
            item['同可见部件形态']=[a['入口'] for a in same if a['可见部件']==item['可见部件']]
    fixed=sum(f['类型']!='动态' for f in forms); dynamic=len(forms)-fixed
    review=[x for r in vr['review'] if isinstance(r,dict) for x in r.get('模型动作待比对',[])]
    selected=[dict(入口=c['name'],选中=c.get('selected','').strip()) for c in clips.values() if c.get('selected','').strip()!=c['name'] and c.get('selected')]
    expect(vr['passed']+len(vr['noAnimation'])+len(vr.get('auxiliaryAnimation',{}))==len(d['clips']), k+'条目不平衡')
    return dict(id=k,原皮ID=sid,英雄=d['name'],称号=d['title'],N=len(forms),固定=fixed,动态=dynamic,
        主体=dict(id='base',名称=base,模型=d['model']['file'],视图='六视图/清单.json',动作索引='档案.json',
                 技能索引='端游技能',继承策略='先读基准，已标记覆盖域必须重新核验'),
        **package(k,base,forms),另存分类=bypass[k][0],归类说明=bypass[k][1],边界复核=k in boundary,
        素材目录=folder.relative_to(ROOT).as_posix(),技能版本=info['版本'],端游技能=tags,
        原皮=dict(模型摘要=d['model']['sha256'],GLB动画=len(anim),部件数=len(d['model']['siteParts']),隐藏部件=hidden,
                  六视图=True,网页入口=vr['entries'],通过视频=vr['passed'],站点选中差异=selected,
                  无可见动画=vr['noAnimation'],辅助骨骼动画=vr.get('auxiliaryAnimation',{}),待比对=review))
heroes=sorted([build(k,z) for k,z in data.items()],key=lambda h:(-h['N'],h['id']))
byid={h['id']:h for h in heroes}
for k,n in {'Kayn':2,'Kayle':3,'Udyr':4,'Nidalee':1,'Vayne':0,'Neeko':1,'Viego':1,'Aphelios':0,'Zac':1}.items():
    expect(byid[k]['N']==n,k+'回归检查失败')
forms=[f for h in heroes for f in h['附加形态']]
assets=[f['形态素材'] for f in forms if '形态素材' in f]
summary={'主体':len(heroes),'零附加':sum(h['N']==0 for h in heroes),'有附加':sum(h['N']>0 for h in heroes),
         '形态模型套数':len(assets),'形态网页入口':sum(a['网页入口'] for a in assets if not a['姿势']),
         '形态通过视频':sum(a['通过视频'] for a in assets if not a['姿势']),
         '形态仅保留模型动作':sum(len(a.get('仅保留模型动作',{})) for a in assets),
         '动作提取套数':sum(bool(a['姿势']) for a in assets),
         '主档复用视频':sum(a['通过视频'] for a in assets if a['姿势']),
         '独立伙伴数':sum(bool(a['伙伴']) for a in assets),
         '伙伴视频':sum(len(a['伙伴']['视频']) for a in assets if a['伙伴']),
         '新增不同GLB':len({a['模型摘要'] for a in assets}-{h['原皮']['模型摘要'] for h in heroes}),
         '复用基准GLB':sum(a['与基准共用GLB'] for a in assets),
         '固定':sum(h['固定'] for h in heroes),'动态':sum(h['动态'] for h in heroes),
         'N分布':dict(sorted(collections.Counter(h['N'] for h in heroes).items())),
         '按类型':dict(collections.Counter(f['类型'] for f in forms)),
         '边界复核':sum(h['边界复核'] for h in heroes),
         '端游技能完整':sum(len(h['端游技能'])==5 for h in heroes),
         '待比对英雄':sum(bool(h['原皮']['待比对']) for h in heroes),
         '待比对名称':sum(len(h['原皮']['待比对']) for h in heroes),
         **{key:sum(h['原皮'][key] for h in heroes) for key in ('网页入口','通过视频','GLB动画')}}
obj=dict(结构版本='1.0',口径='原皮主体 + 固定形态定义 + 动态引用模板，设计建议',端游版本=dd['version'],
         统计=summary,英雄=heroes)
save('英雄形态清单.json',obj)
with (OUT/'英雄形态清单.csv').open('w',encoding='utf-8-sig',newline='') as fp:
    w=csv.writer(fp)
    w.writerow('原皮ID 英雄 代号 基准 N 固定 动态 附加形态 另存分类 归类说明 边界复核 端游技能版本 动画待比对 形态入口 形态模型路径'.split())
    for h in heroes:
        items=[f['形态素材'] for f in h['附加形态'] if '形态素材' in f]
        w.writerow([h[t] for t in ('原皮ID','英雄','id','基准','N','固定','动态')]+
            [' / '.join(f['名称'] for f in h['附加形态']), h['另存分类'],h['归类说明'],'是' if h['边界复核'] else '否',
             h['技能版本'],len(h['原皮']['待比对']),' / '.join(a['入口'] for a in items),
             ' | '.join(h['素材目录']+'/'+a['模型'] for a in items)])
print(json.dumps(summary,ensure_ascii=False))
print('仅有文本或动态引用',[(h['id'],f['名称']) for h in heroes for f in h['附加形态'] if f['参考类型'] in ['技能文本','动态目标']])
