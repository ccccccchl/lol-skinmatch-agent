# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "imageio-ffmpeg==0.8.2", "moderngl==5.13.0"]
# ///
"""从指定英雄本地原皮及其形态读取实测数据。只写入新目录。"""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse, hashlib, json, re, struct, subprocess
import imageio_ffmpeg
import numpy as np
from PIL import Image

def read(p):return json.loads(p.read_text('utf-8-sig'))
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def require(ok,msg):
    if not ok:raise ValueError(msg)
def local(folder,rel,expected):
    file=(folder/rel).resolve()
    require(file.is_relative_to(BASE) and sha(file)==expected, f'来源越界或摘要不符 {file}')
    return file
def run(*args):
    return subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-threads','2',*args])

def extract(key,D):
    d=read(D/'档案.json')
    require(d.get('formKey','base')==key and d['skinId']==source['原皮ID'],f'形态身份冲突 {D}')
    expected=d['model']['sha256']
    model=local(D,d['model']['file'],expected)
    views=read(D/'六视图/清单.json')
    require(views['sourceSHA256']==expected and views['skinId']==d['skinId'],'视图身份冲突')
    files=sorted(f for f in views['files'] if re.fullmatch('0[1-6]_.+视图.png',f))
    require(len(files)==6,'视图不齐')
    P=OUT/'抽帧'/key
    P.mkdir(exist_ok=True,parents=True)
    from features import norm
    def read_video(pair):
        i,c=pair
        v='v'+c['file'].split('/')[-1].split('_')[0].zfill(3)
        path=local(D,c['file'],c['sha256'])
        raw=run('-i',path,'-map','0:v:0','-vf','scale=480:270','-fps_mode','passthrough','-pix_fmt','rgb24','-threads','1','-f','rawvideo','-')
        frames=np.frombuffer(raw,'u1').reshape(-1,270,480,3)
        n=len(frames)
        require(n>=2 and abs(n/c['fps']-c['duration'])<.06,'帧数异常')
        # 四分位采样外补一帧，取未采样位置中与约0.1秒前差异最大者
        step=max(1,min(n//3,round(c['fps']/10)))
        rgb=frames[:,::5,::5].astype('i2')
        changes=abs(rgb[step:]-rgb[:-step]).mean(axis=(1,2,3))
        ids=set(np.linspace(0,n-1,5).round().astype(int).tolist())
        if n<=6:ids=set(range(n))
        else:ids.add(next(int(k)+step for k in np.argsort(-changes) if k+step not in ids))
        ids=sorted(ids)
        strip=np.concatenate([frames[j,:,:] for j in ids],axis=1)
        Image.fromarray(strip).save(P/(v+'.jpg'),quality=94)
        chain=[s.strip() for s in c['selected'].split('·')]
        candidates=[a['name'] for a in g['animations'] if norm(a['name'])==norm(chain[-1])]
        ani=candidates[0] if len(candidates)==1 else None
        return v,dict(入口=c['name'],选中链=chain,片段候选=ani,同名候选=candidates,网页标签=c['tag'] or None,文件=c['file'],摘要=c['sha256'],
            分辨率=c['size'],帧率=c['fps'],站点秒=c['seconds'],视频秒=c['duration'],帧数=n,证据帧=ids,
            帧差峰值=round(float(changes.max()),3),抽帧='抽帧/'+key+'/'+v+'.jpg',抽帧摘要=sha(P/(v+'.jpg')))
    b=model.read_bytes()
    l=struct.unpack_from('<I',b,12)[0]
    g=json.loads(b[20:l+20])
    def arr(i):
        a=g['accessors'][i];v=g['bufferViews'][a['bufferView']]
        dt=np.dtype({5123:'<u2',5125:'<u4',5126:'<f4'}[a['componentType']])
        n={'VEC2':2,'VEC3':3,'VEC4':4,'SCALAR':1,'MAT4':16}[a['type']]
        return np.ndarray((a['count'],n),dt,b,l+28+v.get('byteOffset',0)+a.get('byteOffset',0),(v.get('byteStride',dt.itemsize*n),dt.itemsize))
    require(len(g['meshes'])==len(g['skins'])==1 and not any('matrix' in n for n in g['nodes']),'需复核非标准骨架')
    parts=g['meshes'][0]['primitives']
    require(all(p.get('mode',4)==4 and 'indices' in p for p in parts),'需要索引三角网格')
    pos,ji,w=(np.concatenate([arr(p['attributes'][k]) for p in parts]) for k in ['POSITION','JOINTS_0','WEIGHTS_0'])
    skin=g['skins'][0]['joints']
    joints=np.array(skin)[ji]
    parents={c:i for i,n in enumerate(g['nodes']) for c in n.get('children',[])}
    raw=[n.get('name',str(i)) for i,n in enumerate(g['nodes'])]
    names=[n if raw.count(n)==1 else f'{n}@{i}' for i,n in enumerate(raw)]
    def vec(a):return np.array(a,dtype=float).round(5).tolist()
    def palette(pix):
        pal=Image.fromarray(pix.reshape(-1,1,3)).quantize(6,dither=Image.Dither.NONE)
        colors=pal.getpalette()
        return [{'色值':'#%02x%02x%02x'%tuple(colors[k*3:k*3+3]),'比例':round(n/len(pix),5)} for n,k in sorted(pal.getcolors(),reverse=True)]
    def projections():
        res={}
        for fn in files:
            with Image.open(local(D/'六视图',fn,views['files'][fn]['sha256'])) as im:
                rgba=np.asarray(im)
                mask=rgba[:,:,3]>=128
                y,x=np.where(mask)
                m=mask[y.min():y.max()+1,x.min():x.max()+1]
                h,width=m.shape;flip=m[:,::-1]
                res[fn[3:-4]]=dict(文件='六视图/'+fn,宽高像素=[width,h],前景像素=len(y),填充率=round(float(m.mean()),5),
                    镜像交并比=round(float((m&flip).sum()/(m|flip).sum()),5),
                    相对质心=vec([(x.mean()-x.min()+.5)/width,(y.mean()-y.min()+.5)/h]),主色=palette(rgba[mask,:3]))
        return res
    def nodes():
        out={}
        for i in skin:
            ids=[i]
            for idx in ids:ids.extend(g['nodes'][idx].get('children',[]))
            v=pos[(np.isin(joints,ids)*w).sum(axis=1)>=.5]
            out[names[i]]=dict(编号=i,父节点=names[parents[i]] if i in parents else None,子树顶点=len(v),尺寸=vec(np.ptp(v,axis=0)) if len(v) else None,
                包围盒中心=vec((v.min(0)+v.max(0))/2) if len(v) else None)
        return out
    def animation(a):
        tracks={};stats={};ts=[]
        for c in a['channels']:
            s=a['samplers'][c['sampler']]
            require(s.get('interpolation','LINEAR')=='LINEAR','未知插值')
            t=arr(s['input'])[:,0].astype(float)
            val=arr(s['output']).astype(float)
            idx=c['target']['node'];kind=c['target']['path']
            tracks[idx,kind]=(t,val)
            ts.append(t)
            if kind=='rotation':
                q=val/np.linalg.norm(val,axis=1,keepdims=True)
                angles=np.degrees(2*np.arccos(np.clip(abs(q@q[0]),0,1)))
                stats[names[idx]]=round(float(angles.max()),2)
        # 在原关键帧时间并集计算模型空间轨迹。四元数按最短弧插值。
        times=np.unique(np.concatenate(ts))
        def sample(idx,k,default):
            if (idx,k) not in tracks:return np.tile(g['nodes'][idx].get(k,default),(len(times),1))
            t,v=tracks[idx,k]
            if len(t)==1:return np.tile(v[0],(len(times),1))
            a=np.clip(np.searchsorted(t,times)-1,0,len(t)-2)
            f=np.clip((times-t[a])/(t[a+1]-t[a]),0,1)[:,None]
            u,z=v[a],v[a+1]
            if k!='rotation':return u*(1-f)+z*f
            dot=(u*z).sum(axis=1,keepdims=True)
            z=np.where(dot<0,-z,z)
            theta=np.arccos(np.clip(abs(dot),0,1))
            den=np.maximum(np.sin(theta),1e-9)
            return np.where(theta<.001,u*(1-f)+z*f,(np.sin(theta*(1-f))*u+np.sin(theta*f)*z)/den)
        matrices={}
        def world(idx):
            if idx in matrices:return matrices[idx]
            q=sample(idx,'rotation',[0,0,0,1])
            x,y,z,r=(q/np.linalg.norm(q,axis=1,keepdims=True)).T
            m=np.tile(np.eye(4),(len(times),1,1))
            m[:,:3,:3]=np.stack([1-2*y*y-2*z*z,2*x*y-2*r*z,2*x*z+2*r*y,2*x*y+2*r*z,1-2*x*x-2*z*z,2*y*z-2*r*x,2*x*z-2*r*y,2*y*z+2*r*x,1-2*x*x-2*y*y],axis=1).reshape(-1,3,3)*sample(idx,'scale',[1,1,1])[:,None,:]
            m[:,:3,3]=sample(idx,'translation',[0,0,0])
            matrices[idx]=world(parents[idx])@m if idx in parents else m
            return matrices[idx]
        paths={}
        for name in names:
            label=re.sub('_skn$','',name,flags=re.I)
            if not re.fullmatch('root|head|jaw|[lr]_(hand|palm|foot|paw|toe)|(?:b_)?weapon[0-9]*|hair[0-9]*|tail[0-9]*|mb_cloth',label,re.I) and name not in args.joint:continue
            p=world(names.index(name))[:,:3,3]
            paths[name]=dict(路径长=round(float(np.linalg.norm(np.diff(p,axis=0),axis=1).sum()),5),位移跨度=vec(np.ptp(p,axis=0)),坐标=vec(p))
        return dict(秒=round(float(times[-1]-times[0]),5),关键时刻秒=vec(times),节点最大局部转角度=stats,模型空间轨迹=paths)
    
    V={}
    if not args.no_video:
        with ThreadPoolExecutor(2) as pool:
            V=dict(pool.map(read_video,enumerate([c for c in d['clips'] if c.get('file')],1)))
        require(len(V)==sum(bool(c.get('file')) for c in d['clips']),'视频编号重复')
    A={a['name']:animation(a) for a in g['animations']}
    require(len(A)==len(g['animations']),'动画名称重复')
    return dict(名称=d.get('formName','基准形态'),来源=dict(目录=D.relative_to(ROOT).as_posix(),站点=d.get('url'),档案摘要=sha(D/'档案.json'),视图清单摘要=sha(D/'六视图/清单.json')),
        模型=dict(文件=d['model']['file'],摘要=expected,网格=1,图元=len(parts),顶点=len(pos),三角面=sum(len(arr(p['indices']))//3 for p in parts),关节=len(skin),尺寸=vec(np.ptp(pos,axis=0)),部件=d['model'].get('siteParts',[])),
        视图姿势=views.get('pose'),可见部件=views.get('visible'),材质=g['materials'],六视图=projections(),骨骼=nodes(),动画=A,视频=V,
        菜单数=len(d['clips']),未读取入口=[x['name'] for x in d['clips'] if args.no_video or not x.get('file')],
        片名未匹配=sorted(set(A)-{v['片段候选'] for v in V.values()}),站点待比对=d.get('unmatched',[]))

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('hero_dir',type=Path)
    ap.add_argument('out',type=Path)
    ap.add_argument('--no-video',action='store_true',help='只做模型与视图预检')
    ap.add_argument('--joint',action='append',default=[],help='额外测量的关节名，可重复')
    ap.add_argument('--blender',default='blender',help='Blender 4.5 可执行文件路径')
    ap.add_argument('--no-blender',action='store_true',help='明确跳过变形网格求值，仅生成基础 L1')
    args=ap.parse_args()
    BASE=args.hero_dir.resolve()
    ROOT=BASE.parents[1]
    OUT=args.out.resolve()
    require(BASE.parent.name=='英雄库' and not OUT.is_relative_to(BASE.parent),'请选择项目原皮目录及库外新输出目录')
    source=read(BASE/'英雄介绍.json')
    d=read(BASE/'档案.json')
    version=source['版本']
    require(source['平台']=='端游' and re.fullmatch(r'\d+\.\d+\.\d+',version),'仅支持端游快照')
    snapshot=ROOT/'.agents/运行/特征缓存'/(version+'.json')
    dd=read(snapshot)
    z,=[h for h in dd['data'].values() if h['key']+'000'==d['skinId']]
    require(dd['version']==version and source['原皮ID']==d['skinId'] and z['title']==source['英雄']==d['name'],'身份或版本错误')
    slots=dict(zip('PQWER',[z['passive']]+z['spells'],strict=True))
    for key,spell in slots.items():
        rec=source['技能']['被动' if key=='P' else key]
        require(rec['原文']==spell['description'] and rec['名字']==spell['name'],'端游技能不匹配 '+key)
    dirs={'base':BASE}
    for p in sorted((BASE/'形态').glob('*/档案.json')):
        k=p.parent.name
        require(k not in dirs and p.resolve().is_relative_to(BASE),'形态路径冲突')
        dirs[k]=p.parent
    OUT.mkdir(parents=True,exist_ok=False)
    result=dict(身份=dict(英雄=d['name'],称号=d['title'],代号=z['id'],原皮ID=d['skinId'],端游ID=z['key'],定位=z['tags'],背景=source['背景故事']),
        来源=dict(版本=version,平台='端游',介绍摘要=sha(BASE/'英雄介绍.json'),快照摘要=sha(snapshot),仅预检=args.no_video),
        技能={k:dict(名称=v['name'],端游=v['description'],详情=v.get('tooltip'),端游技能ID=v.get('id')) for k,v in slots.items()},
        形态={k:extract(k,v) for k,v in dirs.items()},
        口径=['网格统计按所有图元累加，包含隐藏部分，跨图元共享顶点不去重。视图按清单的姿势和可见部件。','前景 alpha≥128，主色取六色量化，轮廓按紧包围框计算。骨骼子树以累计蒙皮权重≥0.5 统计，可重叠。','模型空间路径仅取选中关节。转角为相对首帧局部最短夹角峰值。视频时间和轨迹不能直接当成游戏数值。'])
    from enrich_l1 import enhance, save
    if not args.no_blender:
        try:
            enhance(result, ROOT, args.blender, args.joint)
        except Exception:
            save(result, OUT/'L1_基础版.json')
            print('Blender 步骤失败，保留 L1_基础版.json，可用 enrich_l1.py 重试。')
            raise
    from features import upgrade_l1
    result['增测关节']=args.joint
    for p in sorted((BASE/'关联实体').glob('*/档案.json')):
        k=p.parent.name
        require(k not in dirs and p.resolve().is_relative_to(BASE),'伙伴路径冲突')
        pet=dict(身份=result['身份'],来源=result['来源'],形态={k:extract(k,p.parent)})
        if not args.no_blender:
            enhance(pet,ROOT,args.blender,[])
            result['伙伴实测']=pet['Blender']
        result.setdefault('独立伙伴',{}).update(pet['形态'])
    upgrade_l1(result,ROOT)
    from frame_signals import add_signals
    add_signals(result,OUT)
    save(result, OUT/'L1.json')
    for k,v in result['形态'].items():print(k,v['名称'],len(v['动画']),'动画',len(v['视频']),'视频',len(v['未读取入口']),'未读')

