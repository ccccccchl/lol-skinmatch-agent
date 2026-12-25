"""仅在 Blender 后台运行。输入、输出均为临时 JSON，不修改素材及用户场景。"""
import sys
import json
import math
import re
import struct
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

FPS = 60
PIXELS = 96
# 还原导入前的模型空间，Y 向上，Z 向前
AXES = np.array([[1,0,0],[0,0,1],[0,-1,0]], dtype=float)
VIEWS = {'正视': (0,0,1), '侧视': (1,0,0), '斜俯视': (0,1,1)}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def rnd(value):
    return round(float(value), 5)


def vec(values):
    return np.asarray(values, dtype=float).round(5).tolist()


def envelope(x):
    low, high = x.min(0), x.max(0)
    return dict(下界=vec(low), 上界=vec(high), 宽高深=vec(high-low))


def project(xyz, faces, regions):
    # 只测几何遮挡。各相机正交投影，以最近的三角面为准。
    tree = BVHTree.FromPolygons(xyz.tolist(), faces.tolist(), all_triangles=True)
    points = xyz[np.unique(faces)]
    out = {}
    for name, axis in VIEWS.items():
        n = Vector(axis).normalized()
        u = Vector((0,1,0)).cross(n).normalized()
        v = n.cross(u)
        uvw = points @ np.array([u[:],v[:],n[:]]).T
        low, high = uvw.min(0), uvw.max(0)
        size = high-low
        step = max(size[:2])/PIXELS
        require(step > 0, '投影退化')
        center = (high+low)*.5
        start = n*(float(high[2])+step)
        ray = -n
        hits = []
        nx, ny = np.ceil(size[:2]/step).astype(int)
        for iy in range(ny):
            row = start + v*float(center[1]+(iy+.5-ny/2)*step)
            for ix in range(nx):
                index = tree.ray_cast(row + u*float(center[0]+(ix+.5-nx/2)*step), ray)[2]
                if index is not None:
                    hits.append(index)
        require(hits, '投影为空')
        hit_faces = faces[hits]
        share = {k:rnd((mask[hit_faces].sum(1)>=2).mean()) for k,mask in regions.items()}
        out[name] = dict(宽高=vec(size[:2]), 面积=rnd(len(hits)*step*step),
                         命中像素=len(hits), 像素边长=rnd(step), 前景占比=share)
    return out


def masks_for(mesh, arm, keep, extras):
    bones = arm.data.bones
    chosen = re.compile(r'head|jaw|[lr]_(?:hand|palm|foot|paw|toe)|(?:b_)?weapon\d*|hair1?|tail1?|(?:[mfb]_)?cloth1?|wing[lr]?', re.I)
    def label(b):
        return re.sub(r'_skn$', '', b.name, flags=re.I)
    candidates = [b for b in bones if chosen.fullmatch(label(b)) or b.name in extras
                  or (re.fullmatch(r'(hair|tail)\d+', label(b), re.I) and not b.children)]
    indices = {g.index:g.name for g in mesh.vertex_groups}
    weights = [(v.index,indices[g.group],g.weight) for v in mesh.data.vertices if keep[v.index] for g in v.groups if g.weight>0]
    masks = {}
    for bone in candidates:
        subtree = {b.name for b in [bone]+list(bone.children_recursive)}
        sums = np.zeros(len(keep))
        for i, name, w in weights:
            if name in subtree:
                sums[i] += w
        if (sums >= .5).any():
            masks[bone.name] = sums >= .5
    return masks


def topology(job, mesh):
    """导入器会去除重复三角面、重复索引退化面以及未被引用的顶点。"""
    raw = Path(job['file']).read_bytes()
    size = struct.unpack_from('<I',raw,12)[0]
    gltf = json.loads(raw[20:size+20])
    cleaned = used = duplicate = degenerate = 0
    for part in gltf['meshes'][0]['primitives']:
        acc = gltf['accessors'][part['indices']]
        view = gltf['bufferViews'][acc['bufferView']]
        offset = size+28+view.get('byteOffset',0)+acc.get('byteOffset',0)
        dtype = {5121:'u1',5123:'<u2',5125:'<u4'}[acc['componentType']]
        ids = np.frombuffer(raw, dtype=dtype, offset=offset, count=acc['count'])
        tri = np.sort(ids.reshape(-1,3),axis=1)
        ok = (tri[:,0]!=tri[:,1]) & (tri[:,1]!=tri[:,2])
        distinct = len(np.unique(tri[ok],axis=0))
        degenerate += int((~ok).sum())
        duplicate += int(ok.sum())-distinct
        cleaned += distinct
        used += len(np.unique(ids))
    nv, nf = len(mesh.data.vertices), len(mesh.data.polygons)
    require(nv in (used,job['verts']) and nf in (cleaned,job['faces']) and
            cleaned+degenerate+duplicate==job['faces'], f'导入拓扑差异无法解释 {nv} {nf}')
    return dict(原顶点=job['verts'], 导入顶点=nv, 原三角面=job['faces'], 导入三角面=nf,
                原重复面=duplicate, 原索引退化面=degenerate)


def measure(job):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = FPS
    scene.render.fps_base = 1
    require('FINISHED' in bpy.ops.import_scene.gltf(filepath=job['file'], merge_vertices=False), 'GLB 导入失败')
    arm, = [o for o in scene.objects if o.type=='ARMATURE']
    mesh, = [o for o in scene.objects if o.type=='MESH' and
             any(m.type=='ARMATURE' and m.object==arm for m in o.modifiers)]
    audit = topology(job,mesh)
    require(not any(o.animation_data for o in scene.objects if o!=arm), '存在非骨架对象动画，须单独复核')
    require(mesh.data.shape_keys is None, '存在形态键，须同时激活对应轨道')
    materials = [s.name for s in mesh.material_slots]
    visible = job['visible']
    require(visible and set(visible)<=set(materials), f'可见部件无法匹配 {visible} / {materials}')
    faces = np.array([p.vertices[:] for p in mesh.data.polygons if materials[p.material_index] in visible], dtype=int)
    require(len(faces) and faces.shape[1]==3, '缺少可见三角面')
    keep = np.zeros(len(mesh.data.vertices), dtype=bool)
    keep[faces] = True
    regions = masks_for(mesh, arm, keep, job['joints'])
    ad = arm.animation_data
    tracks = {}
    if ad:
        ad.use_nla = False
        for track in ad.nla_tracks:
            strip, = track.strips
            tracks[track.name] = (strip.action,strip.action_slot)
        ad.action = None
    require(set(job['clips'])==set(tracks), f"动画轨道与 GLB 不一致 {set(job['clips']) ^ set(tracks)}")

    def activate(name):
        if ad:
            ad.action = None
        for bone in arm.pose.bones:
            bone.matrix_basis = Matrix.Identity(4)
        if name is not None:
            action, slot = tracks[name]
            ad.action = action
            ad.action_slot = slot
            return list(action.frame_range)

    def sample(frame):
        scene.frame_set(math.floor(frame), subframe=float(frame%1))
        dg = bpy.context.evaluated_depsgraph_get()
        obj = mesh.evaluated_get(dg)
        me = obj.to_mesh()
        try:
            require(len(me.vertices)==len(keep), '求值改变拓扑')
            buf = np.empty(len(keep)*3, dtype=np.float32)
            me.vertices.foreach_get('co', buf)
            mat = np.array(obj.matrix_world)
            xyz = (buf.reshape(-1,3)@mat[:3,:3].T + mat[:3,3])@AXES.T
            require(np.isfinite(xyz).all(), '网格有非有限坐标')
            return xyz
        finally:
            obj.to_mesh_clear()

    activate(None)
    bind = sample(0)
    ref = bind[keep]
    scale = np.ptp(ref, axis=0).max()
    require(scale>0, '绑定网格退化')
    base = dict(**envelope(ref), 投影=project(bind,faces,regions))
    pose = job['pose']
    if isinstance(pose,dict):
        lo, hi = activate(pose['animation'])
        frame = pose['seconds']*FPS
        require(lo-.01<=frame<=hi+.01, '参考姿势越界')
        points = sample(frame)
        base = dict(**envelope(points[keep]), 投影=project(points,faces,regions))
    else:
        require(pose=='bind', '未知视图姿势')

    def clip(name, meta):
        lo, hi = activate(name)
        require(abs(lo/FPS-meta['start'])<.0001 and abs((hi-lo)/FPS-meta['seconds'])<.0001, '动画时长不符 '+name)
        frames = np.linspace(lo, hi, 33 if hi>lo else 1)
        poses, views, centers = [], [], {k:[] for k in regions}
        checks = []
        for i, frame in enumerate(frames):
            xyz = sample(frame)
            if i in (0,len(frames)-1):
                for bone, coords in meta['anchors'].items():
                    if bone in arm.pose.bones:
                        actual = AXES @ np.array(arm.matrix_world @ arm.pose.bones[bone].head)
                        checks.append(np.linalg.norm(actual-coords[int(i>0)]))
            # 远移隐藏的部件会制造巨大的假包围盒。保留异常数量和原始位置。
            med = np.median(xyz[keep],axis=0)
            near = np.linalg.norm(xyz-med,axis=1)<=scale*1.75
            valid = np.all(near[faces],axis=1)
            use = faces[valid]
            require(len(use)>0, '此帧没有可用的三角面')
            lost = int((keep & ~near).sum())
            pos = xyz[np.unique(use)] if lost else xyz[keep]
            poses.append(dict(**envelope(pos), 离群顶点=lost))
            for key, mask in regions.items():
                c = xyz[mask].mean(0)
                centers[key].append((c, bool(near[mask].all())))
            if i%4==0:
                views.append(dict(样本=i, **project(xyz,use,regions)))
        err = max(checks,default=None)
        require(err is None or err<.002, f'{name} 关节首尾校验失败 {err}')
        stats = {}
        for k, values in centers.items():
            path = np.array([c for c,_ in values])
            ok = np.array([flag for _,flag in values])
            steps = np.linalg.norm(np.diff(path,axis=0),axis=1)
            good = ok[:-1]&ok[1:]
            stats[k] = dict(顶点均值坐标=vec(path), 离群样本=np.flatnonzero(~ok).tolist(),
                            有效路径长=rnd(steps[good].sum()) if good.any() else None,
                            有效跨度=vec(np.ptp(path[ok],axis=0)) if ok.any() else None)
        swept = envelope(np.array([p[t] for p in poses for t in ['下界','上界']]))
        return dict(采样秒=vec(frames/FPS), 首尾关节校验数=len(checks), 最大关节误差=rnd(err) if err is not None else None,
                    扫掠包围盒=swept, 逐帧包围盒=poses, 区域=stats, 逐帧投影=views)

    result = dict(模型摘要=job['sha'], 拓扑核对=audit, 可见材质=visible, 可见三角面=len(faces), 可见顶点=int(keep.sum()),
                  绑定宽高深=vec(np.ptp(ref,axis=0)), 参考姿势=pose, 参考网格=base,
                  区域顶点={k:int(m.sum()) for k,m in regions.items()},
                  未匹配指定区域=sorted(set(job['joints'])-set(regions)), 动画={})
    for name, meta in job['clips'].items():
        result['动画'][name] = clip(name,meta)
    return result


if __name__=='__main__':
    src,dst = sys.argv[sys.argv.index('--')+1:]
    jobs = json.loads(Path(src).read_bytes())
    report = dict(版本=bpy.app.version_string, 构建=bpy.app.build_hash.decode(), 采样帧率=FPS, 投影长边像素=PIXELS,
                  形态={k:measure(job) for k,job in jobs.items()})
    Path(dst).write_text(json.dumps(report,ensure_ascii=False,allow_nan=False),encoding='utf-8')

