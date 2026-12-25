"""用合成入口检查复核流程，不保存英雄判定。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from reviewed_l1 import validate_review
from semantics_v11 import action_events, action_fields, typed, upgrade_l2


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.video = dict(入口='sample', 选中链=['sample'], 片段候选='clip', 帧数=10)
        self.action = dict(id='v001', 形态='base', 名称='sample', 选中链=['sample'], 动画候选='clip',
                           参与发力=[], 阶段提示='阶段', 阶段依据='观测', 证据限定='范围',
                           关联事件='A', 关联依据='观测', 证据=['ref','Q','W'])
        self.note = dict(事件=['A','B'], 技能槽位='Q', 用途='阶段', 依据='观测', 限定='范围',
                         事件条件={'A':dict(技能槽位='Q',成立条件='条件一'),
                                    'B':dict(技能槽位='W',成立条件='条件二')})
        self.video['技能演示复核'] = self.note
        self.form = dict(视频={'v001':self.video})
        self.l = dict(形态={'base':self.form})
        self.p = dict(动作=[self.action], 状态=[], 待核验=[], 关系=[], 行为事件=[],
                      证据={'ref':dict(L1路径='/形态/base/视频/v001/技能演示复核'),
                            'Q':dict(L1路径='/技能/Q'),'W':dict(L1路径='/技能/W')})
        for eid, row in self.note['事件条件'].items():
            slot = row['技能槽位']
            self.p['行为事件'].append(dict(id=eid, 槽位=slot, 适用形态=['base'], 证据=['ref']))
            self.p['关系'].append(dict(起点='v001', 关系说明='对应技能事件', 终点=eid,
                                       成立条件=row['成立条件'], 证据=['v001',slot,'ref']))

    def validate(self):
        validate_review(self.l, self.p, action_events(self.p))

    def test_shared_action(self):
        self.validate()
        self.p['关系'].reverse()
        self.validate()
        self.p['关系'].pop(0)
        with self.assertRaisesRegex(ValueError, '复核与动作'):
            self.validate()

    def test_conditions(self):
        self.p['关系'][1]['成立条件'] = '条件一'
        with self.assertRaisesRegex(ValueError, '事件条件'):
            self.validate()

    def test_slot(self):
        self.p['行为事件'][1]['槽位'] = 'Q'
        with self.assertRaisesRegex(ValueError, '事件证据'):
            self.validate()

    def test_evidence(self):
        self.p['证据']['ref']['L1路径'] = '/形态/base/视频/v002/技能演示复核'
        with self.assertRaisesRegex(ValueError, '复核与动作'):
            self.validate()

    def test_pending(self):
        self.p['待核验'] = [dict(事项='当前形态 · 技能阶段未确定',证据=['v001'])]
        with self.assertRaisesRegex(ValueError, '复核与事件'):
            self.validate()

    def test_chain(self):
        self.video['选中链'] = ['other']
        with self.assertRaisesRegex(ValueError, '选中链'):
            self.validate()

    def test_state_group_without_event(self):
        del self.video['技能演示复核']
        self.video['动作复核'] = dict(技能槽位='Q',动作组='pose')
        self.form['动作分组'] = {'pose':dict(类别='N5',槽位='Q',动作入口=['v001'])}
        self.p['状态'] = [dict(id='pose',适用形态=['base'])]
        self.action.update(关联事件=None,关联依据=None)
        self.p['关系'] = [dict(起点='v001',关系说明='对应状态',终点='pose')]
        self.validate()
        self.p['关系'].clear()
        with self.assertRaisesRegex(ValueError, '关联状态'):
            self.validate()

    def test_group_members(self):
        del self.video['技能演示复核']
        self.video['动作复核'] = dict(技能槽位='Q',动作组='group')
        self.p['行为事件'][1]['槽位'] = 'Q'
        group = dict(槽位='Q',动作入口=['v001'],施放序号=[1,2])
        self.form['动作分组'] = {'group':group}
        self.validate()
        group['动作入口'].append('v001')
        with self.assertRaisesRegex(ValueError, '分组'):
            self.validate()

    def test_no_implicit_binding(self):
        self.video['网页标签'] = 'W'
        action_fields(self.action,self.form,self.video)
        self.assertEqual(self.action['关联依据'], '观测')
        self.action.update(关联事件=None, 关联依据=None)
        action_fields(self.action,self.form,self.video)
        self.assertIsNone(self.action['关联事件'])
        self.assertIsNone(self.action['关联依据'])

    def test_upgrade_uses_source_only(self):
        self.video.pop('技能演示复核')
        self.form.update(名称='form',局部实测=dict(视图核对={},区域={}),片名未匹配=[],未读取入口=[],无视频例外=[])
        self.action.update(关联事件=None,关联依据=None)
        self.video['网页标签']='Q'
        self.p.update(版本='open-1.0',英雄=dict(名称='item'),行为事件=[],关系=[],
                      对象=[dict(类别='N3',适用形态=['base'],名称='object',空间特征='space',证据=['ref'])],
                      十维语义=[dict(形态描述=[dict(形态='base',描述='')],证据=[]) for _ in range(10)])
        upgrade_l2(self.l,self.p)
        self.assertEqual(self.p['版本'],'open-1.1')
        self.assertIsNone(self.action['关联事件'])
        self.assertIn('space',self.p['十维语义'][2]['形态描述'][0]['描述'])
        self.assertEqual(self.p['关系'],[])

    def test_preserve_existing_fields(self):
        p = dict(英雄=dict(名称='example'), 规则武器=[dict(id='w')],
                 状态=[dict(附着对象='自身',进入事件=['A'])],
                 行为事件=[dict(前置事件=[],要求状态=[],触发条件='',结果='',效果起点='w')])
        typed(p)
        self.assertEqual(p['规则武器'],[dict(id='w')])
        self.assertEqual(p['状态'][0]['进入事件'],['A'])
        self.assertEqual(p['行为事件'][0]['效果起点'],'w')


if __name__ == '__main__':
    unittest.main()
