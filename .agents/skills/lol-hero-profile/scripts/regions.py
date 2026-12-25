"""把正交六视图中的颜色与模型最近面对应。仅读取已有图像和 GLB。"""
from pathlib import Path
import json, struct, sys
import numpy as np
import moderngl
from PIL import Image

sys.path.append(str(Path(__file__).resolve().parents[2]/'lol-hero-library/scripts'))
import six_views, pose_mesh

SIZE=384

def vector(v):
    return np.asarray(v,dtype=float).round(5).tolist()

def palette(colors):
    # 按固定 4 bit 色箱合并，返回最常见两箱的实际均值和占比。
    rgb=colors.astype('i4')
    labels=(rgb//16)@np.array([256,16,1],dtype='i4')
    count=np.bincount(labels)
    top=np.argsort(-count,kind='stable')[:2]
    return [dict(色值='#%02x%02x%02x'%tuple(np.rint(rgb[labels==i].mean(axis=0)).astype(int)),
                 占比=round(float(count[i]/len(labels)),5)) for i in top if count[i]]

def parts(path, f, sid):
    raw=path.read_bytes()
    length=struct.unpack_from('<I',raw,12)[0]
    g=json.loads(raw[20:20+length])
    def array(key):
        a=g['accessors'][key]; v=g['bufferViews'][a['bufferView']]
        dtype=np.dtype({5121:'u1',5123:'<u2',5125:'<u4',5126:'<f4'}[a['componentType']])
        return np.ndarray((a['count'],4),dtype,raw,length+28+v.get('byteOffset',0)+a.get('byteOffset',0),
                          (v.get('byteStride',4*dtype.itemsize),dtype.itemsize))
    vis=f['可见部件']; pose=f['视图姿势'];opaque=six_views.OPAQUE_PARTS.get(str(sid),())
    shapes=(six_views.geometry(path,vis,opaque) if pose=='bind' else
            pose_mesh.posed_mesh(path,vis,pose['animation'],pose['seconds'],opaque))
    prim=[p for p in g['meshes'][0]['primitives'] if g['materials'][p['material']]['name'] in vis]
    arrays=[];offset=0;faces=[];pos=[];draw=[]
    skin=np.array(g['skins'][0]['joints'])
    for p,(xyz,uv,idx,im,tint,blend) in zip(prim,shapes,strict=True):
        attrs=p['attributes']
        arrays.append((skin[array(attrs['JOINTS_0'])],array(attrs['WEIGHTS_0'])))
        faces.append(idx+offset);offset+=len(xyz);pos.append(xyz)
        draw.append((xyz,uv,idx,im,tint,blend))
    bones=f['骨骼']
    desc={name:[r['编号']] for name,r in bones.items()}
    for name,r in bones.items():
        parent=r['父节点']
        while parent in bones:
            desc[parent].append(r['编号']);parent=bones[parent]['父节点']
    joints,weights=[np.concatenate(x) for x in zip(*arrays)]
    pts=np.concatenate(pos);tri=np.concatenate(faces)
    regions={}
    # 测量骨骼与具有足够几何支撑的其余骨骼，保留嵌套结构。
    selected=f.get('Blender',{}).get('区域顶点',{})
    for name,ids in desc.items():
        if name not in selected and bones[name]['子树顶点']<25:continue
        mask=(np.isin(joints,ids)*weights).sum(axis=1)>=.5
        if not mask.any():continue
        points=pts[mask]; dims=np.ptp(points,axis=0)
        regions[name]=(mask[tri].sum(axis=1)>=2,dict(父节点=bones[name]['父节点'],顶点=len(points),
            中心=vector((points.min(0)+points.max(0))/2),宽高深=vector(dims),视角={}))
    return draw,pts,regions

def measure(folder,f,sid):
    draw,pts,regions=parts(folder/f['模型']['文件'],f,sid)
    height=float(np.ptp(pts[:,1]))
    pose=f['视图姿势']
    if isinstance(pose,dict) and 'companion' in pose:
        from features import check,read,sha
        companion=pose['companion']
        parent=(folder/f['模型']['文件']).resolve().parent
        sub=(parent/companion['path']).resolve()
        check(sub.is_relative_to(parent),'伙伴路径越界')
        archive=read(sub/'档案.json')
        model=sub/archive['model']['file']
        check(archive['skinId']==sid and archive.get('alias')==companion['alias'] and
              sha(model)==companion['sha256']==archive['model']['sha256'],'伙伴模型错配')
        extra=list(pose_mesh.posed_mesh(model,companion['visible'],companion['animation'],companion['seconds']))
        primary=sum(len(x[2]) for x in draw)
        secondary=sum(len(x[2]) for x in extra)
        regions={k:(np.pad(m,(0,secondary)),v) for k,(m,v) in regions.items()}
        points=np.concatenate([x[0] for x in extra])
        regions['伙伴/'+companion['alias']]=(np.arange(primary+secondary)>=primary,
            dict(父节点=None,顶点=len(points),中心=vector((points.min(0)+points.max(0))/2),宽高深=vector(np.ptp(points,axis=0)),视角={}))
        draw.extend(extra)
        pts=np.concatenate((pts,points))
    minp,maxp=pts.min(0),pts.max(0)
    span=float(max(maxp-minp))
    if min(span,height)<=0:raise ValueError('无有效参考尺寸')
    ctx=moderngl.create_standalone_context()
    try:
        prog=ctx.program(vertex_shader="""#version 330
            uniform mat3 basis;
            uniform vec3 center;
            in vec3 position; in vec2 texcoord;
            out vec2 uv;
            void main(){gl_Position=vec4(basis*(position-center),1.); uv=texcoord;}""",
            fragment_shader="""#version 330
            uniform sampler2D surface;
            uniform int start;
            uniform float alpha;
            in vec2 uv;out float label;
            void main(){
                if(alpha>=0. && texture(surface,uv).a*alpha<0.5)discard;
                label=float(start+gl_PrimitiveID+1);
            }""")
        target=ctx.simple_framebuffer((SIZE,SIZE),components=1,dtype='f4')
        prog['center'].value=tuple((minp+maxp)/2)
        ctx.enable(moderngl.DEPTH_TEST|moderngl.CULL_FACE)
        meshes=[];start=0
        for xyz,uv,idx,im,tint,blend in draw:
            tex=ctx.texture(im.size,4,im.tobytes());tex.build_mipmaps()
            vao=ctx.vertex_array(prog,[(ctx.buffer(np.column_stack((xyz,uv)).astype('f4').tobytes()),
                '3f 2f','position','texcoord')],ctx.buffer(idx.tobytes()))
            meshes.append((vao,tex,start,float(tint[3]) if blend else -1.))
            start+=len(idx)
        views={}
        for title,_,right,up in six_views.VIEWS:
            basis=np.array([right,up,-np.cross(right,up)])*(1.8/span)
            prog['basis'].write(basis.T.astype('f4').tobytes())
            target.use();target.clear()
            for vao,tex,offset,alpha in meshes:
                prog['start'].value=offset;prog['alpha'].value=alpha
                tex.use();vao.render()
            labels=np.frombuffer(target.read(components=1,dtype='f4'),'<f4').reshape(SIZE,SIZE)[::-1].astype(int)-1
            with Image.open(folder/f['六视图'][title]['文件']) as im:
                rgba=np.asarray(im.convert('RGBA').resize((SIZE,SIZE),Image.Resampling.BOX))
            keep=rgba[:,:,3]>=128
            hit=(labels>=0)&keep
            # 轮廓只计沿水平或垂直方向可直接看到的外缘。
            border=np.zeros_like(keep)
            for a,view in ((keep,border),(keep[::-1],border[::-1]),(keep.T,border.T),(keep.T[::-1],border.T[::-1])):
                edge=a.argmax(axis=0);cols=np.where(a.any(axis=0))[0]
                view[edge[cols],cols]=True
            ids=labels[hit];pixels=rgba[hit,:3];rim=border[hit]
            if not len(ids):raise ValueError('投影无法对齐 '+title)
            views[title]=dict(前景=int(keep.sum()),对应面像素=len(ids),外缘=int(rim.sum()),
                              覆盖率=round(float(hit.sum()/keep.sum()),5))
            for key,(faces,info) in regions.items():
                m=faces[ids];num=int(m.sum())
                if not num:continue
                color=pixels[m];light=color@np.array([.2126,.7152,.0722])
                info['视角'][title]=dict(像素=num,前景占比=round(num/len(ids),5),
                    外缘占比=round(float((rim&m).sum()/max(1,rim.sum())),5),
                    明度均值=round(float(light.mean()),2),明度标准差=round(float(light.std()),2),
                    主辅色=palette(color) if num>=16 else [])
        for _,r in regions.values():
            r['长边比参考高']=round(max(r['宽高深'])/height,5)
        return dict(分辨率=SIZE,参考高=round(height,5),视图核对=views,区域={k:v for k,(_,v) in regions.items()})
    finally:
        ctx.release()
