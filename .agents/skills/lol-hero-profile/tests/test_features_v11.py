# /// script
# requires-python = ">=3.11"
# ///
"""不修改数据的 1.1 回归测试。"""
import json
from pathlib import Path
import sys, unittest
HOME=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HOME/'scripts'))
from features import candidates, classify, metrics, read,sha
from semantics_v11 import validate_v11,hint,active_review_notes,action_events
ROOT=HOME.parents[2]
DIR=ROOT/'英雄特征'

class FeatureTest(unittest.TestCase):
    def test_shared_recast(self):
        p=dict(动作=[dict(id='v096',形态='base',关联事件='R2')],
               行为事件=[dict(id=i,适用形态=['base']) for i in ('R1','R2','R3')],
               关系=[dict(起点='v096',终点=i,关系说明='对应技能事件') for i in ('R3','R2')])
        self.assertEqual(action_events(p),{'v096':['R2','R3']})
        p['动作'][0]['关联事件']='R1'
        with self.assertRaisesRegex(ValueError,'关系不一致'):action_events(p)
        p['关系']=[]
        self.assertEqual(action_events(p),{'v096':['R1']})
    def test_skip_web_slot_only(self):
        notes=[dict(事项='原皮常态 · 网页槽位待对照',证据=['v001','v002']),
               dict(事项='原皮常态 · 技能阶段未确定',证据=['v002']),
               dict(事项='片名未匹配',证据=['base.model'])]
        self.assertEqual(active_review_notes(notes),notes[1:])
        self.assertEqual(len(notes),3)
    def test_sign_and_ambiguity(self):
        names=['A_Spell1_90','A_Spell1_-90','Idle_Combat','IdleCombat']
        self.assertEqual(candidates(['A Spell1 -90'],names),names[1:2])
        self.assertEqual(candidates(['A Spell1 90'],names),names[:1])
        self.assertEqual(len(candidates(['Idle Combat'],names)),2)
        self.assertEqual(hint({'帧数':10,'选中链':['Spell3 Recast']})[0],'重施')
        self.assertEqual(hint({'帧数':3,'选中链':['Spell3 Recast']})[0],None)
    def test_exemption_exact(self):
        rec={'name':'Death','skinId':'30000','modelSHA256':'a'}
        self.assertTrue(classify(rec,'base','30000','a',[rec]))
        for k,sid,model in [('alt','30000','a'),('base','31000','a'),('base','30000','b')]:
            self.assertIsNone(classify(rec,k,sid,model,[rec]))
    def test_relative_motion(self):
        r={'顶点均值坐标':[[0,0,0],[0,1,0],[0,2,0]],'离群样本':[]}
        a={'采样秒':[0,1,2],'首尾关节校验数':1,'区域':{'Spine2':r,'Hand':dict(r)}}
        self.assertEqual(metrics(a,2)['区域']['Hand']['路径长'],0)
        a['区域']['Hand']['离群样本']=[1]
        self.assertFalse(metrics(a,2)['区域'])
        a['关节核验失败']={}
        self.assertNotIn('区域',metrics(a,2))
    def test_nonduplicate(self):
        path=next(q for q in sorted(DIR.glob("*/L2.json")) if any(o["类别"]=="N3" for o in read(q)["对象"]))
        l=read(path.with_name("L1.json"));p=read(path)
        validate_v11(l,p)
        obj=next(r for r in p['对象'] if r['类别']=='N3')
        obj['空间特征']=obj['运动特征']
        with self.assertRaisesRegex(ValueError,'位置与运动重复'):validate_v11(l,p)
    def test_companion(self):
        f=read(DIR/'奎因/L1.json')['形态']['flight']['局部实测']
        self.assertIn('伙伴/quinnvalor',f['区域'])
        self.assertGreater(min(r['覆盖率'] for r in f['视图核对'].values()),.98)
    def test_archive(self):
        for path in DIR.glob('*/L2.json'):
            p=read(path)
            action_events(p)
            self.assertEqual(p['版本'],'open-1.1')
            self.assertEqual(sha(path.with_name('L1.json')),p['来源']['摘要'])
            objects={r['id']:r for r in p['对象']}
            for obj in objects.values():
                if obj['类别']=='N3':self.assertNotEqual(obj['空间特征'],obj['运动特征'])
                if obj['类别']=='N4':
                    for k in obj['适用形态']:self.assertNotEqual(obj['形态描述'],objects[k]['形态描述'])
        t=read(DIR/'核验结果.json')['统计']
        self.assertEqual(t['视频']+t['未读入口']+t['无视频例外'],t['菜单'])
        self.assertEqual(t['英雄'],len(list(DIR.glob('*/L2.json'))))
if __name__=='__main__':unittest.main()
