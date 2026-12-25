# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "imageio-ffmpeg==0.8.2", "moderngl==5.13.0"]
# ///
"""Blender 4.5+ 后台采样。可由 extract_l1.py 调用，也可对已有分形态 L1 单独补测。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

WORKER = Path(__file__).with_name('blender_l1.py')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def inputs(root, data, joints):
    jobs = {}
    for key, form in data['形态'].items():
        source, model = form['来源'], form['模型']
        folder = (root/source['目录']).resolve()
        hero = folder if key=='base' else folder.parents[1]
        glb = (folder/model['文件']).resolve()
        views = folder/'六视图/清单.json'
        require(hero.parent==root/'英雄库' and glb.is_relative_to(hero) and glb.suffix.lower()=='.glb', '模型路径异常')
        require(sha(glb)==model['摘要'] and sha(views)==source['视图清单摘要'] and
                sha(folder/'档案.json')==source['档案摘要'], '素材已更新，请重新提取基础 L1')
        manifest = json.loads(views.read_bytes())
        require(manifest['sourceSHA256']==model['摘要'] and manifest['skinId']==data['身份']['原皮ID'], '形态身份不符')
        clips = {}
        for n, a in form['动画'].items():
            anchors = {b:[v['坐标'][0],v['坐标'][-1]] for b,v in a['模型空间轨迹'].items()}
            clips[n] = dict(seconds=a['秒'],start=a['关键时刻秒'][0],anchors=anchors)
        jobs[key] = dict(file=str(glb),sha=model['摘要'],visible=manifest['visible'],pose=manifest['pose'],
                         verts=model['顶点'],faces=model['三角面'],clips=clips,joints=joints)
    return jobs


def enhance(data, root, blender='blender', joints=()):
    exe = shutil.which(blender)
    if not exe:
        raise FileNotFoundError('找不到 Blender 4.5，请通过 --blender 指定 blender.exe')
    from mesh_semantics import validate
    target = data
    data = {**target,'形态':{k:dict(v) for k,v in target['形态'].items()}}
    jobs = inputs(root.resolve(),data,joints)
    with tempfile.TemporaryDirectory(prefix='hero-bpy-') as tmp:
        src, dst = Path(tmp)/'jobs.json', Path(tmp)/'result.json'
        src.write_text(json.dumps(jobs, ensure_ascii=False),encoding='utf-8')
        subprocess.run([exe,'--background','--factory-startup','--disable-autoexec','--python-exit-code','1',
                        '--python',str(WORKER.resolve()),'--',str(src),str(dst)], check=True)
        report = json.loads(dst.read_bytes())
    results = report.pop('形态')
    require(results.keys()==jobs.keys(), '形态覆盖不全')
    for key, result in results.items():
        require(result['模型摘要']==jobs[key]['sha'] and result['动画'].keys()==jobs[key]['clips'].keys(), '动画覆盖不全')
        data['形态'][key]['Blender'] = result
        print(key, len(result['动画']), '段动画', sum(len(a['采样秒']) for a in result['动画'].values()), '次变形网格求值')
    data['Blender'] = dict(**report, 方法版本='mesh-1.0', 脚本摘要=sha(WORKER), 额外区域=list(joints), 口径=[
        'bpy 导入 GLB，按同名轨道及槽位单独求值。只取六视图清单的可见材质，固定遮罩，可能漏掉按动作切换的部件。共用模型按形态分别测量，动画归属另查视频。',
        '宽高深为 GLB 的 X、Y、Z，Y 向上，Z 向前。模型单位，数值保留五位小数。60 fps 用于时间换算，每段含首尾等距 33 次，零时长仅一次。扫掠盒是采样包围盒的并集外框。',
        '距可见顶点坐标中位数超过绑定姿势最长边 1.75 倍的顶点记为离群，相关三角面不进入动态包围盒和投影。须复核有意分离与拉伸。',
        '区域按骨骼子树权重和≥0.5 取可见顶点，可重叠。坐标为各帧该组顶点的算术均值，含异常样本。有效跨度忽略离群，路径长只累计相邻且均有效的点，单帧无路径。不是关节、物理重心、射程或实战速度。',
        '每四次采样做正交投影，从 +Z、+X、+Y 与 +Z 等分方向看。几何面积按命中像素乘像素边长平方估计。前景占比按首次命中三角面中至少两点属于该组的像素数除以全部命中数。忽略透明、特效和光照，不代表实战镜头。'])
    validate(data)
    target.update(data)
    return target


def save(data, path):
    blob = json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(blob)
    try:
        os.replace(f.name,path)
    finally:
        Path(f.name).unlink(missing_ok=True)


if __name__=='__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('l1', type=Path)
    ap.add_argument('out', type=Path, help='同级新 JSON 文件')
    ap.add_argument('--root',type=Path,default=Path.cwd())
    ap.add_argument('--blender',default='blender')
    ap.add_argument('--joint',action='append',default=[])
    args = ap.parse_args()
    require(not args.out.exists() and args.out.parent.resolve()==args.l1.parent.resolve() and
            not args.out.resolve().is_relative_to(args.root.resolve()/'英雄库'), '请在 L1 旁指定库外新文件')
    data = json.loads(args.l1.read_bytes())
    from features import upgrade_l1
    from frame_signals import add_signals
    save(add_signals(upgrade_l1(enhance(data,args.root,args.blender,args.joint),args.root),args.l1.parent),args.out)

