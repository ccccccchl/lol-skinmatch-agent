"""从项目已有的简体中文 Data Dragon 端游快照重建英雄介绍。"""
import json
import os
import re
from html import unescape
from pathlib import Path
from urllib.parse import quote
from project_paths import LIB, ROOT, RUNTIME, SCRIPTS

VERSION = '16.24.1'
SOURCE = RUNTIME / '特征缓存' / (VERSION+'.json')
STORIES = SCRIPTS.parent / 'data' / '背景故事.json'
URL = f'https://ddragon.leagueoflegends.com/cdn/{VERSION}/data/zh_CN/championFull.json'
ORDER = ('被动','Q','W','E','R')
ROLES = dict(Mage='法师', Fighter='战士', Assassin='刺客', Tank='坦克', Support='辅助', Marksman='射手')

def unique(pairs):
    result = {}
    for k,v in pairs:
        if k in result:
            raise ValueError(f'重复字段 {k}')
        result[k] = v
    return result

def read(path):
    return json.loads(path.read_text('utf-8-sig'), object_pairs_hook=unique)

def plain(s):
    return unescape(re.sub('<[^>]*>', '', re.sub(r'(?i)<br\s*/?>','\n',s))).strip()

def introduction(a, z, story):
    name = a['name']
    if (a['skinId'] != z['key']+'000' or a['slug'].casefold() != z['id'].casefold()
            or (name,a['title']) != (z['title'],z['name'])
            or (story['原皮ID'],story['称号']) != (a['skinId'],a['title'])
            or not story['背景故事'].strip() or not story['链接'].startswith('https://')):
        raise ValueError('身份或背景来源不符 '+name)
    skills = {}
    for key, raw in zip(ORDER, [z['passive'],*z['spells']], strict=True):
        desc = plain(raw['description'])
        if not desc or not raw['name'].strip():
            raise ValueError(f'{name} {key} 缺少技能名称或正文')
        skills[key] = {'技能ID':raw.get('id'), '名字':raw['name'], '描述':desc,
                       '原文':raw['description'], '图标文件':raw['image']['full']}
    return {'英雄':name,'称号':a['title'],'原皮ID':a['skinId'],'平台':'端游','版本':VERSION,
            '来源文件':SOURCE.relative_to(ROOT).as_posix(),'技能来源':URL,
            '英雄详细信息':{'英雄 ID':z['key'],'英文代号':z['id'],'定位':[ROLES[t] for t in z['tags']]},
            '技能':skills,'背景故事':story['背景故事'],'背景来源':{k:story[k] for k in ('来源','链接')}}

def link(folder,path):
    return quote(Path(os.path.relpath(path,folder)).as_posix())

def render_markdown(folder,r):
    name,title = r['英雄'],r['称号']
    meta = r['英雄详细信息']
    note = f"端游 {VERSION} · {meta['英文代号']} · " + ' / '.join(meta['定位'])
    ref = r['背景来源']
    md = [f'# {name} · {title}', '',note,'',
          f'[结构化数据](英雄介绍.json) · [端游技能快照]({link(folder,SOURCE)})',
          '','## 背景故事','',r['背景故事'],'',f'背景来源为 [{ref["来源"]}]({ref["链接"]})。',
          '','## 英雄技能','',f'技能资料来自 [Riot Data Dragon {VERSION} 简体中文端游版]({URL})。']
    for slot,s in r['技能'].items():
        md+=['',f'### {slot} · {s["名字"]}','','  \n'.join(s['描述'].splitlines())]
    return '\n'.join(md)+'\n'

def main():
    dd=read(SOURCE)
    stories=read(STORIES)
    champs={z['key']+'000':z for z in dd['data'].values()}
    paths=list(LIB.glob('*/档案.json'))
    if dd['version']!=VERSION or not paths or len(paths)!=len(champs) or len(champs)!=len(dd['data']):
        raise ValueError('请检查端游版本和英雄数量')
    out={}
    for p in sorted(paths):
        a=read(p)
        if p.parent.name!=a['skinId']+'_'+a['title']:
            raise ValueError('原皮目录不匹配 '+str(p))
        r=introduction(a,champs.pop(a['skinId']),stories[a['name']])
        out[p.parent/'英雄介绍.json']=json.dumps(r,ensure_ascii=False,indent=2)+'\n'
        out[p.parent/'英雄介绍.md']=render_markdown(p.parent,r)
    changed=0
    for p,s in out.items():
        if p.is_file() and p.read_bytes()==s.encode('utf8'):
            continue
        tmp=p.with_suffix(p.suffix+'.tmp')
        tmp.write_bytes(s.encode('utf8'))
        tmp.replace(p)
        changed+=1
    print(f'端游 {VERSION}，匹配 {len(paths)} 位，{len(paths)*5} 个技能，缺技能 0，缺背景 0，写入 {changed} 个文件')

if __name__=='__main__':
    main()
