# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["playwright==1.58.0","imageio-ffmpeg==0.8.2","pillow==13.0.0","moderngl==5.13.0","numpy==2.5.5"]
# ///
"""八位英雄的动作形态离线提取与核验。每段视频保留原菜单编号及原字节。"""
import sys, json, re, shutil, tempfile, argparse, csv
from pathlib import Path
sys.dont_write_bytecode=True
from project_paths import FORM_DESIGN, ROOT, RUNTIME, REPORTS
import collect as c
from library import check_clip
from media import check_model, require, sha
from khada import idle_fallback
from pose_mesh import posed_mesh
import six_views as sv

# 入口必须同时满足编号与动作类型。若网页菜单变化则重新核对规则。
ACTIONS={
 "quinn":[25,*range(37,47)],
 "reksai":[17,18,23,31,39,40,43,45,46,47,49,50,51,55,57,58],
 "jayce":[13,15,*range(17,30),31,32,33,34,36,38,40,42,48],
 "yunara":list(range(59,73)), "senna":list(range(72,83)),
 "yone":list(range(87,101)), "sion":list(range(25,38)),
 "karthus":[12,34,37,41]}
# 片段名、采样秒数、菜单规则、结构显示覆盖、图注
POSES={
 'quinn':('Spell4_Run_Flap',.34,'Spell4',None,'与华洛同一片段、同一时间和坐标系，双模型组合'),
 'reksai':('Idle1_Burrowed',1.,'Burrow|Emerge|Spell2|Spell4 Run',None,'遁地姿势保留地下身体，游戏地表遮挡见原片'),
 'jayce':('raw_Jayce_ranged_idle1',1.5,'Ranged|^Spell4$',None,'远程待机，武器骨骼展开为炮'),
 'yunara':('Spell4_NoMove',.47,'^Spell4',None,'静止施放 R，第 6 至 8 颗念珠骨骼缩放为零，不含回城龙首和尾部'),
 'senna':('Spell3_Idle',1.30,'^Spell3',['Body','Cloak'],'幽魂待机的底层身体及披风结构示意，网页会隐藏网格，黑雾见技能视频'),
 'yone':('Spell3_Run01',.41,'^Spell3',None,'灵体奔跑，刀光与归体特效见原片'),
 'sion':('Passive_Idle1',.83,'^Passive',['Sion'],'被动待机隐藏武器，死亡片段按网页动态显隐'),
 'karthus':('Idle_Passive',.68,'Passive$',['Karthus','Karthus_Body'],'被动待机隐藏法杖，Death 不作为灵体动作')
}

def prepare(slug,base,root,key,name):
    animation,t,rx,override,note=POSES[slug]
    model=base['model']
    check_model(root,model)
    require(animation in model['animationNames'],'GLB 缺少形态片段')
    parts=override or [p['name'] for p in model['siteParts'] if p['visible']]
    if slug=='yunara': parts+=['Bead_6','Bead_7','Bead_8']
    pose=dict(animation=animation,seconds=t,label=animation+'  ·  '+str(t)+' s',note=note)
    if slug=='senna': pose.update(siteVisible=[],structuralPreview=True)
    if slug=='reksai':pose['groundY']=0
    if slug=='quinn':
        partner=root/'关联实体'/'valor'
        val=c.load(partner/'档案.json')
        require(val['skinId']==base['skinId'] and val['alias']=='quinnvalor' and val['assetKind']=='companion','关联实体身份不符')
        check_model(partner,val['model'])
        sv.verify(partner,val)
        pose['companion']=dict(path='关联实体/valor',alias=val['alias'],sha256=val['model']['sha256'],
                               animation=animation,seconds=t,visible=['Base_MAT'])
    clips=[]
    for i in ACTIONS[slug]:
        entry=base['clips'][i-1]
        require(re.search(rx,entry['name'],re.I) and not entry.get('error') and c.accepted(entry)
                and not idle_fallback(entry,entry['selected']),'需复核动作 '+entry['name'])
        check_clip(root,i,entry,False)
        clips.append(dict(entry,sourceIndex=i,sourceFile=entry['file']))
    ref=dict(model,file='../../完整模型.glb',siteParts=[dict(p,visible=p['name'] in parts) for p in model['siteParts']])
    return dict({k:base[k] for k in ('skinId','slug','title','name','url')},
                assetKind='pose',formKey=key,formName=name,siteLabel=animation,pose=pose,
                model=ref,clips=clips,sourceArchive='../../档案.json',sourceSiteParts=model['siteParts'])

def geometry(root,d):
    pose=d['pose']
    visible=sv.signature(d)['visible']
    yield from posed_mesh(root/'完整模型.glb',visible,pose['animation'],pose['seconds'])
    if 'companion' in pose:
        a=pose['companion']
        yield from posed_mesh(root/a['path']/'完整模型.glb',a['visible'],a['animation'],a['seconds'])

def verify(folder,d,deep=False):
    actual=c.load(folder/'档案.json')
    require(d==actual,'形态定义、动画或来源发生变化 '+str(folder))
    sv.verify(folder,d)
    for clip in d['clips']:
        check_clip(folder,clip['sourceIndex'],clip,deep)
    require({f.name for f in (folder/'动作').glob('*.mp4')}=={Path(x['file']).name for x in d['clips']},'动作目录不符')

def publish(root,d,dest):
    dest.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=RUNTIME,prefix='.pose-') as tmp:
        stage=Path(tmp)/d['formKey']
        (stage/'六视图').mkdir(parents=True)
        (stage/'动作').mkdir()
        sv.build(stage/'六视图',root/'完整模型.glb',d,posed=geometry(root,d))
        for clip in d['clips']:
            shutil.copyfile(root/clip['sourceFile'],stage/clip['file'])
        c.put(stage/'档案.json',d)
        verify(stage,d)
        require(sha(root/'完整模型.glb')==d['model']['sha256'],'源文件发生变化')
        stage.rename(dest)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['build','verify'])
    parser.add_argument('--deep',action='store_true')
    args=parser.parse_args()
    roster={h['slug']:h for h in c.load(c.INDEX).values()}
    rules=[l.split('|',9) for l in (FORM_DESIGN/'形态规则.psv').read_text('utf8').splitlines()[1:]]
    results=[]
    for slug in ACTIONS:
        rule,=[r for r in rules if r[0].lower()==slug]
        root=c.directory(roster[slug])
        base=c.load(root/'档案.json')
        require(c.same_asset(base,roster[slug]),'原皮身份不符')
        d=prepare(slug,base,root,rule[2],rule[3])
        dest=c.directory(d)
        if args.mode=='build' and not dest.exists(): publish(root,d,dest)
        verify(dest,d,args.deep)
        results.append([base['name'],rule[3],d['siteLabel'],d['pose']['seconds'],len(d['clips']),
                        len({cl.get('redirect',cl['name']) for cl in d['clips']}),dest.relative_to(ROOT).as_posix(),d['pose']['note']])
        print(*results[-1],flush=True)
    if args.mode=='build':
        with (REPORTS/'主模型形态提取.csv').open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f)
            w.writerow(['英雄','形态','六视图动作','秒','视频','独立播放入口','目录','说明'])
            w.writerows(results)
    print('形态',len(results),'视频',sum(r[4] for r in results),'深度核验',args.deep)

if __name__=='__main__':main()
