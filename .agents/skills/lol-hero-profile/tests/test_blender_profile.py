# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema>=4.20,<5"]
# ///
"""本项目离线回归。使用现有档案，不写回英雄目录。"""
from pathlib import Path
import sys
import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from importlib.util import spec_from_file_location, module_from_spec

HOME = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0,str(HOME/'scripts'))
import mesh_semantics as mesh
from enrich_l1 import inputs, WORKER, sha
spec = spec_from_file_location('hero_profile',HOME/'scripts/profile.py')
profile = module_from_spec(spec)
spec.loader.exec_module(profile)
ROOT = HOME.parents[2]
DIR = ROOT/'英雄特征/奈德丽'
L1,L2 = DIR/'L1.json', DIR/'L2.json'


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.data = profile.read(L1)
        self.forms = self.data['形态']

    def test_files_and_coverage(self):
        mesh.validate(self.data)
        self.assertEqual(sha(WORKER),self.data['Blender']['脚本摘要'])
        jobs = inputs(ROOT,self.data,[])
        self.assertEqual({k:len(v['clips']) for k,v in jobs.items()},{'base':21,'cougar':27})
        clips = [a for f in self.forms.values() for a in f['Blender']['动画'].values()]
        self.assertEqual(sum(len(a['采样秒']) for a in clips),1552)
        self.assertTrue(all(a['首尾关节校验数']>0 for a in clips))
        profile.check(L1,L2)

    def test_action_roles_and_states(self):
        for path in (ROOT/'英雄特征').glob('*/L2.json'):
            with self.subTest(hero=path.parent.name):
                p = profile.read(path)
                states = {s['id'] for s in p['状态']}
                edges = {(e['起点'],e['终点']) for e in p['关系'] if e['关系说明']=='主要发力'}
                for edge in p['关系']:
                    if edge['关系说明']=='对应状态':
                        self.assertIn(edge['终点'],states)
                for a in p['动作']:
                    for obj in a['参与发力']:
                        self.assertIn((a['id'],obj),edges)

    def test_draft(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/'draft.json'
            profile.draft(L1,ROOT,out)
            draft = profile.read(out)
        self.assertEqual(len(draft['动作']),58)
        self.assertEqual(sum('.mesh.' in k for a in draft['动作'] for k in a['证据']),56)
        self.assertTrue(all('投影' in row['描述'] for row in draft['十维语义'][3]['形态描述']))

    def test_action_contrasts(self):
        cat = self.forms['cougar']['Blender']['动画']
        self.assertIn('右爪',mesh.observation(cat['Attack1']))
        self.assertIn('左爪',mesh.observation(cat['Attack2']))
        self.assertIn('同时',mesh.observation(cat['Spell3']))
        self.assertIsNone(cat['Turn_0']['区域']['Tail5']['有效路径长'])
        self.assertEqual(cat['Spell4'],cat['RAW_Idle1'])
        q = self.forms['base']['Blender']['动画']['Spell1']
        self.assertIn('偏离',mesh.observation(q))
        self.assertLess(q['扫掠包围盒']['宽高深'][1],3)

    def test_invalid_motion(self):
        self.forms['cougar']['Blender']['动画']['Attack1']['区域']['R_Paw']['有效路径长']=0
        with self.assertRaisesRegex(ValueError,'区域路径异常'):
            mesh.validate(self.data)

    def test_swapped_clip(self):
        doc = profile.read(L2)
        a = next(r for r in doc['动作'] if r['id']=='cougar.v002')
        a['证据'] = [i.replace('cougar.mesh.Attack1','cougar.mesh.Attack2') for i in a['证据']]
        with patch.object(profile,'read',side_effect=[self.data,doc]):
            with self.assertRaisesRegex(ValueError,'Blender 片段引用错配'):
                profile.check(L1,L2)


if __name__=='__main__':
    unittest.main()
