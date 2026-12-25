"""仅核对输入档案中已有的动作、证据与关系，不推断英雄的技能归属。"""
from collections import defaultdict
from features import check


def validate_review(l, p, links):
    acts = {a['id']: a for a in p['动作']}
    events = {e['id']: e for e in p['行为事件']}
    states = {s['id']: s for s in p['状态']}
    pending = {i for row in p['待核验'] if row['事项'].endswith('技能阶段未确定')
               for i in row['证据']}
    edges = defaultdict(dict)
    bound = defaultdict(set)
    for edge in p['关系']:
        key, target = edge['起点'], edge['终点']
        if edge['关系说明'] == '对应技能事件':
            edges[key][target] = edge
        elif edge['关系说明'] == '对应状态':
            bound[target].add(key)

    for form, f in l['形态'].items():
        groups = f.get('动作分组', {})
        members = defaultdict(set)
        prefix = '' if form == 'base' else form + '.'
        for i, video in f['视频'].items():
            note = video.get('动作复核')
            review = video.get('技能演示复核')
            if not note and not review:
                continue
            key = prefix + i
            a = acts[key]
            ids = links[key]
            check(a['形态'] == form and a['名称'] == video['入口'] and
                  a['选中链'] == video['选中链'] and a['动画候选'] == video['片段候选'],
                  '复核入口或选中链不符 ' + key)
            check(key not in pending and a['阶段提示'] and set(ids) == set(edges[key]),
                  '动作复核与事件关系不一致 ' + key)
            if note:
                slot = note['技能槽位']
                check(all(events[e]['槽位'] == slot for e in ids), '动作槽位不符 ' + key)
                group = note.get('动作组')
                if group:
                    check(group in groups and groups[group]['槽位'] == slot, '动作组不符 ' + key)
                    members[group].add(i)
                    g = groups[group]
                    if '模型片段' in g:
                        check(g['模型片段'] == video['片段候选'], '动作组模型片段不符 ' + key)
                    if '施放序号' in g:
                        check(len(ids) == len(g['施放序号']), '共用事件数量不符 ' + key)
                if '同片入口' in note:
                    ref = note['同片入口'].removeprefix(prefix)
                    check(ref != i and ref in f['视频'] and video['片段候选'] and
                          f['视频'][ref]['片段候选'] == video['片段候选'], '同片入口不符 ' + key)
            if review:
                path = f'/形态/{form}/视频/{i}/技能演示复核'
                refs = {ref for ref in a['证据'] if p['证据'][ref]['L1路径'] == path}
                check(refs and ids == review['事件'] and a['阶段提示'] == review['用途']
                      and a['证据限定'] == review['限定'] and review['依据'] in (a['阶段依据'] or ''),
                      '演示复核与动作不一致 ' + key)
                support = set(review.get('补充证据', []))
                branches = review.get('事件条件')
                if branches is not None:
                    check(set(branches) == set(ids), '事件条件不全 ' + key)
                if ids:
                    check(events[ids[0]]['槽位'] == review['技能槽位'] and
                          review['依据'] in (a['关联依据'] or ''), '主事件与复核不符 ' + key)
                for eid in ids:
                    edge, event = edges[key][eid], events[eid]
                    slot = event['槽位']
                    branch = branches[eid] if branches is not None else review
                    check(slot == branch['技能槽位'] and slot in a['证据'] and
                          {key, slot, *support} <= set(edge['证据']) and support <= set(a['证据'])
                          and refs.intersection(edge['证据'], event['证据']), '演示事件证据不符 ' + key)
                    if branches is not None:
                        check(edge['成立条件'] == branch['成立条件'], '事件条件不符 ' + key)

        for name, group in groups.items():
            expected = group['动作入口']
            check(len(expected) == len(members[name]) and set(expected) == members[name],
                  '分组与逐入口记录不符 ' + name)
            if '主片' in group:
                check(group['主片'] in expected, '主片不在动作组内 ' + name)
            if group.get('类别') == 'N5':
                check(name in states and form in states[name]['适用形态'] and
                      {prefix + i for i in expected} ==
                      {k for k in bound[name] if acts[k]['形态'] == form}, '关联状态不符 ' + name)
