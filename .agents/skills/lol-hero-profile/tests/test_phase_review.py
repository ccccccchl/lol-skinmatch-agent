import sys,unittest
from pathlib import Path
sys.path.insert(0,str((Path(__file__).resolve().parents[1]/'scripts')))
from phase_review import phase,normalize,evidence,measure,silhouette
class Review(unittest.TestCase):
    def test_chain(self):
        self.assertNotEqual(normalize('Spell1 -90'),normalize('Spell1_90'))
        self.assertEqual(phase('Spell3_recast_to_idle'),'重施转待机')
        self.assertEqual(phase('Spell1_Attack1_to_Run'),'攻击转跑动')
        self.assertEqual(phase('Spell2_Dismount'),'下马切换')
        self.assertEqual(phase('fishing_cast'),'钓鱼抛竿')
        self.assertEqual(phase('spell_WashBrush_ToIdle'),'洗笔后转待机')
        self.assertIsNone(phase('Spell1_AllOut'))
        self.assertEqual(phase('Spell4_Loop'),'持续循环')
        self.assertEqual(phase('Spell4_Windup'),'蓄势起手')
    def test_missile_transitions(self):
        for branch in ['Missile', 'Missile2']:
            name = 'Spell2 '+branch
            self.assertEqual(phase(name+' To Haste Run'),'飞弹动作转加速跑')
            self.assertEqual(phase(name+' To Idle'),'飞弹动作转待机')
            self.assertEqual(phase(name+' Base'),'发射动作')
        self.assertEqual(phase('Spell2 Miss To Idle'),'落空分支转待机')
    def test_motion(self):
        m={'采样秒':[0,.1,.2,.3,.4],'逐帧包围盒':[],'区域':{},'逐帧投影':[{'样本':i,'正视':{'宽高':[x,2]}} for i,x in enumerate([2,3,4,3,2])]}
        self.assertEqual(silhouette(m)[0],'横向展开后回收')
        for name,x in [('body',[0,1,2,3,4]),('hand',[0,1,4,5,6])]:m['区域'][name]={'离群样本':[],'顶点均值坐标':[[v,0,0] for v in x]}
        form={'Blender':{'动画':{'a':m}},'相对运动':{'a':{'参照':'body','区域':{'hand':{'有效比例':1,'路径长':2}}}}}
        self.assertEqual(measure(form,'a'),(.15,1))
        m['区域']['hand']['离群样本']=[2]
        self.assertIsNone(silhouette(m))
        self.assertEqual(measure(form,'a'),(None,0))
if __name__=='__main__':unittest.main()
