"""在选定的 GLB 动作时间点做骨骼蒙皮。网格、材质和贴图均来自原件。"""
import json
import struct
import numpy as np
from media import require
import six_views


def sample(t, values, at, rotation):
    end = int(np.searchsorted(t, at))
    if end == 0 or end == len(t):
        return values[0 if end == 0 else -1]
    k = (at - t[end-1]) / (t[end] - t[end-1])
    a, b = values[end-1], values[end]
    if rotation:
        if a @ b < 0: b = -b
        angle = np.arccos(np.clip(a @ b, 0, 1))
        if angle > 1e-5:
            return (a*np.sin((1-k)*angle) + b*np.sin(k*angle))/np.sin(angle)
    return a + k*(b-a)


def matrix(node):
    q = np.asarray(node.get('rotation',[0,0,0,1]))
    x,y,z,w = q / np.linalg.norm(q)
    m = np.eye(4)
    m[:3,:3] = np.array([
        [1-2*y*y-2*z*z, 2*x*y-2*z*w, 2*x*z+2*y*w],
        [2*x*y+2*z*w, 1-2*x*x-2*z*z, 2*y*z-2*x*w],
        [2*x*z-2*y*w, 2*y*z+2*x*w, 1-2*x*x-2*y*y]
    ]) * node.get('scale',[1,1,1])
    m[:3,3] = node.get('translation',[0,0,0])
    return m


def posed_mesh(path, visible, animation, seconds, opaque=()):
    raw = path.read_bytes()
    n = struct.unpack_from('<I',raw,12)[0]
    g = json.loads(raw[20:20+n])
    def read(i):
        a = g['accessors'][i]
        v = g['bufferViews'][a['bufferView']]
        dim = {'VEC3':3,'VEC4':4,'SCALAR':1,'MAT4':16}[a['type']]
        dtype = np.dtype({5126:'<f4',5123:'<u2',5121:'u1',5125:'<u4'}[a['componentType']])
        offset = n+28+v.get('byteOffset',0)+a.get('byteOffset',0)
        require('sparse' not in a,'不支持稀疏通道')
        return np.ndarray((a['count'],dim),dtype,raw,offset,
                          (v.get('byteStride',dim*dtype.itemsize),dtype.itemsize))

    nodes = g['nodes']
    require(all('matrix' not in item for item in nodes),'节点变换类型不符')
    mesh, = [item for item in nodes if 'mesh' in item]
    skin = g['skins'][mesh['skin']]
    inv = read(skin['inverseBindMatrices']).reshape(-1,4,4).transpose(0,2,1)
    def palette():
        world = {}
        def walk(i,parent):
            world[i] = parent @ matrix(nodes[i])
            for child in nodes[i].get('children',[]): walk(child,world[i])
        for i in g['scenes'][g.get('scene',0)]['nodes']: walk(i,np.eye(4))
        return np.stack([world[i] for i in skin['joints']]) @ inv
    bind = palette()
    require(np.isfinite(bind).all(),'绑定姿势异常')
    clip, = [a for a in g['animations'] if a['name']==animation]
    duration = 0
    for ch in clip['channels']:
        s = clip['samplers'][ch['sampler']]
        require(s.get('interpolation','LINEAR')=='LINEAR','动画插值不符')
        t = read(s['input']).ravel()
        duration = max(duration,float(t[-1]))
        values = read(s['output']).astype(float)
        target = ch['target']
        prop = target['path']
        nodes[target['node']][prop] = sample(t,values,seconds,prop=='rotation')
    require(0<=seconds<=duration,'动作时间越界')
    transforms = palette()
    primitives = [p for p in g['meshes'][mesh['mesh']]['primitives']
                  if g['materials'][p['material']]['name'] in visible]
    require(len(primitives)==len(visible),'部件清单不符')
    for p,geo in zip(primitives,six_views.geometry(path,visible,opaque),strict=True):
        pos,uv,idx,im,tint,blend = geo
        attrs = p['attributes']
        require('JOINTS_1' not in attrs,'存在额外蒙皮权重')
        joints = read(attrs['JOINTS_0'])
        weights = read(attrs['WEIGHTS_0']).astype(float)
        sums = weights.sum(axis=1,keepdims=True)
        require(sums.min()>0,'未绑定顶点')
        weights /= sums
        def skin_pos(matrices):
            mixes = np.einsum('ij,ijab->iab',weights,matrices[joints])
            return np.einsum('ijk,ik->ij',mixes[:,:3,:3],pos)+mixes[:,:3,3]
        err = np.max(np.abs(skin_pos(bind)-pos))
        require(err<.02, f'逆绑定校验偏差 {err:.5f}')
        xyz = skin_pos(transforms).astype('f4')
        require(np.isfinite(xyz).all(),'非有限顶点')
        yield xyz,uv,idx,im,tint,blend

