"""抽帧亮彩像素观察。只用于定位画面变化，不推断粒子或命中。"""
from features import sha,check

def signals(path,v):
    from PIL import Image
    import numpy as np
    n=len(v['证据帧'])
    check(sha(path)==v['抽帧摘要'],'抽帧文件变化')
    with Image.open(path) as im:
        check(im.size==(480*n,270),'抽帧条规格已变')
        im.draft('RGB',(240*n,135))
        pixels=np.asarray(im.convert('RGB').resize((120*n,68),Image.Resampling.BOX),dtype=np.int16)
    rgb=pixels.reshape(68,n,120,3).transpose(1,0,2,3)
    high=rgb.max(axis=-1)
    mask=(high>=210)&(high-rgb.min(axis=-1)>=60)
    out=[]
    for i,frame in enumerate(v['证据帧']):
        y,x=np.nonzero(mask[i])
        out.append(dict(秒=round(frame/v['帧率'],4),亮彩像素=len(x),画幅占比=round(len(x)/8160,6),
            相对中心=[round((float(x.mean())+.5)/120,4),round((float(y.mean())+.5)/68,4)] if len(x) else None))
    return out

def add_signals(l,home):
    for f in [*l['形态'].values(),*l.get('独立伙伴',{}).values()]:
        for v in f['视频'].values():v['抽帧观测']=signals(home/v['抽帧'],v)
    l['增补来源']['计算脚本']['frame_signals.py']=sha(__import__('pathlib').Path(__file__))
    note='抽帧观测将既有抽帧条按每帧120×68缩小，统计RGB最大值≥210且极差≥60的亮彩像素。分母为整幅8160像素，中心以左上为原点。服装、武器和光效均可能贡献。只限采样时点，不推断特效持续时长。'
    if note not in l['口径']:l['口径'].append(note)
    return l
