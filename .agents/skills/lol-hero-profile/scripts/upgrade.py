# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["numpy==2.5.5","pillow==13.0.0","imageio-ffmpeg==0.8.2","moderngl==5.13.0","jsonschema>=4.20,<5"]
# ///
"""仅在新目录中迁移历史成品。原始抽帧和来源始终只读。"""
import argparse,shutil,sys,json,os
from pathlib import Path
import importlib.util
from features import read,sha,check,upgrade_l1
from semantics_v11 import upgrade_l2
spec=importlib.util.spec_from_file_location('hero_profile',Path(__file__).with_name('profile.py'))
profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(profile)

def write(path,x,pretty=False):
    with path.open('x',encoding='utf8') as fp:
        json.dump(x,fp,indent=2 if pretty else None,ensure_ascii=False,allow_nan=False,separators=(',',': ') if pretty else (',',':'))

def migrate(source,dest,root):
    root=root.resolve();source=source.resolve();dest=dest.resolve()
    check(source.parent.parent==root==dest.parent.parent and source!=dest and dest.parent.name!='英雄库','输出必须是同深度的新目录')
    l=read(source/'L1.json');p=read(source/'L2.json')
    check(p['来源']==profile.source(l,source/'L1.json') and p['版本']=='open-1.0','原档不匹配')
    check(not l['来源'].get('仅预检') and p['英雄']['名称']==l['身份']['英雄'],'原稿身份或覆盖错误')
    if '形态依据' in l:check(l['形态依据']['摘要']==sha(root/'.agents/形态体系/英雄形态清单.json'),'形态依据有变化')
    check(sha(root/l['形态']['base']['来源']['目录']/'英雄介绍.json')==l['来源']['介绍摘要'],'英雄介绍已变')
    check(not dest.exists(),'拒绝覆盖 '+str(dest))
    upgrade_l1(l,root)
    from frame_signals import add_signals
    add_signals(l,source)
    upgrade_l2(l,p)
    dest.mkdir(parents=True,exist_ok=False)
    if (source/'抽帧').is_dir():shutil.copytree(source/'抽帧',dest/'抽帧')
    for k,f in l.get('独立伙伴',{}).items():
        for v in f['视频'].values():
            check(sha(root/f['来源']['目录']/v['文件'])==v['摘要'] and sha(dest/v['抽帧'])==v['抽帧摘要'],'伙伴来源变化')
        if k=='valor':
            pet=read(source/'华洛实测.json')
            check(pet['形态'][k]['模型']['摘要']==f['模型']['摘要'],'伙伴模型不匹配')
            pet['形态'][k]=f
            write(dest/'华洛实测.json',pet)
    write(dest/'L1.json',l)
    p['来源']=profile.source(l,dest/'L1.json')
    write(dest/'L2.json',p,True)
    del l,p
    profile.check(dest/'L1.json',dest/'L2.json')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('dest',type=Path)
    parser.add_argument('--root',type=Path,default=Path.cwd())
    args=parser.parse_args()
    migrate(args.source,args.dest,args.root)
