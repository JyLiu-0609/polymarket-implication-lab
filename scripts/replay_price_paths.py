"""Recount historical price coverage from ordered, anonymous round memberships."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from polyarb.util import digest

FROZEN = ROOT / 'docs/acceptance/orbit-price-paths-2026-12-26.json'
SOURCE = 'f08149549e159ee65e6630f137995162fa337c3255c1a0abc0e72e119ac29265'
PROJECTION = '711f425c5d3f2f5a2d7450d4eb10563b33b9630bc3584fb0bfddefa56aa27542'


def project(sample):
    """Produce only anonymous equality keys, not recoverable market IDs or quotes."""
    if digest(sample) != SOURCE:
        raise ValueError('different local sample')
    pairs, groups, topics, multi, rounds = {}, {}, {}, set(), []
    for r, _ in sample['records']:
        s, stream = r['survey'], r['stream']
        follow = {(a,b) for a,b,_ in s['recovered']}
        requests = []
        for lo,hi,topic,g,_,ok,positive,_ in s['rows']:
            if positive or not g or g=='unclassified' or topics.setdefault(g,topic)!=topic:
                raise ValueError('outside frozen projection schema')
            p = pairs.setdefault((lo,hi),len(pairs))
            label = groups.setdefault(g,len(groups))
            if g.startswith('events:') and ',' in g:
                multi.add(label)
            stage = 2 if (lo,hi) in follow else int(ok)
            requests.append([p,label,stage])
        rounds.append([s['day'],stream['state'],stream['requested_seconds'],stream['covered_seconds'],
                       [groups[g] for g,_,_ in s['new_events']],requests])
    return dict(topics=list(topics.values()),multi=sorted(multi),rounds=rounds)


def recount(data, date=None):
    # Set arithmetic, using a whole initial batch before considering any recoveries.
    rows = [r for r in data['rounds'] if date is None or r[0]==date]
    labels, newly, complete = set(), set(), set()
    attempts = Counter()
    initial, faster, recovered, keys = set(), set(), set(), set()
    counts = Counter()
    for _,state,_,seconds,new,items in rows:
        newly.update(new)
        hits = set()
        for p,g,result in items:
            both = {('p',p),('g',g)}
            keys.update(both)
            labels.add(g)
            attempts[g] += 1
            counts[result] += 1
            if result==1:
                initial.update(both)
            if result==2:
                hits.update(both)
                if state=='completed' and seconds>0:
                    complete.add(g)
        faster.update(hits-initial)
        recovered.update(hits)

    def split(selected):
        return dict(snapshot=len((selected & initial)-faster),
                    earlier=len(selected & initial & faster),
                    only_follow=len((selected & recovered)-initial),
                    never=len(selected-initial-recovered))

    def groups(which):
        return {('g',g) for g in which}

    domains={}
    for topic in sorted(set(data['topics'])):
        subset={g for g in labels if data['topics'][g]==topic}
        if subset:
            domains[topic]=dict(requests=sum(attempts[g] for g in subset),
                                groups=split(groups(subset)),new=split(groups(subset&newly)))
    return dict(domains=domains,requests=sum(counts.values()),initial=counts[1],recovered=counts[2],
                rounds=len(rows),rounds_by_day=dict(Counter(r[0] for r in rows)),
                states=dict(Counter(r[1] for r in rows)),
                requested_seconds=sum(r[2] for r in rows),
                observed_seconds=round(sum(r[3] for r in rows),3),
                groups=split(groups(labels)),pairs=split(keys-groups(labels)),
                new=split(groups(newly)),composite=split(groups(labels & set(data['multi']))),
                incomplete_only=split(groups(labels-complete))['only_follow'],
                unclassified=0,
                new_only_topics=dict(Counter(data['topics'][g] for _,g in
                                             (groups(newly)&recovered)-initial)))


# Frozen first-title projection for this specific anonymous sample. Each other
# window-first group has a distinct matched stock name or sports matchup.
# The source-dir check below tests the titles and memberships independently.
SHARED_SUBJECTS = {
    'XRP': (91,93,95,97,131,132,167,201,205,209),
    'Solana': (94,96,98,115,166,200,204,208),
    'Ethereum': (46,48,174,202,207,211),
    'Bitcoin': (173,203,206,210),
}


def memberships(data,date):
    rows=[r for r in data['rounds'] if not date or r[0]==date]
    new={g for r in rows for g in r[4]}
    ok={g for r in rows for _,g,stage in r[5] if stage}
    shared={n:name for name,ids in SHARED_SUBJECTS.items() for n in ids}
    partitions={}
    for g in new:
        partitions.setdefault(shared.get(g,g),set()).add(g)
    return {tuple(sorted(gs)):len(gs&ok) for gs in partitions.values()}


def replay(data, sample=None):
    if digest(data)!=PROJECTION:
        raise ValueError('different projection')
    output = {}
    for date in [None]+sorted({r[0] for r in data['rounds']}):
        result = recount(data,date)
        subjects=memberships(data,date)
        if sample is not None:
            from polyarb.price_paths import attribute
            report = attribute([(r,u) for r,u in sample['records']
                                if date is None or r['survey']['day']==date])
            items=report.pop('items')
            numbers={g:i for i,g in enumerate(dict.fromkeys(row[3] for r,_ in sample['records']
                                                              for row in r['survey']['rows']))}
            ui=report.pop('subjects')
            actual={tuple(sorted(numbers[g] for g in b['groups'])):b['priced'] for b in ui['buckets']}
            if (actual!=subjects or ui['classified']!=ui['groups']
                    or ui['groups']!=sum(result['new'].values())):
                raise ValueError('subject memberships differ for '+str(date))
            report['new_only_topics']=dict(Counter(x['topic'] for x in items
                                                   if x['kind']=='only_follow' and x['new_group']))
            report['domains']={}
            for item in items:
                domain=report['domains'].setdefault(item['topic'],dict(
                    requests=0,groups=dict.fromkeys(report['groups'],0),new=dict.fromkeys(report['new'],0)))
                domain['requests']+=item['attempts']
                domain['groups'][item['kind']]+=1
                if item['new_group']:
                    domain['new'][item['kind']]+=1
            if report!=result:
                raise ValueError('set recount differs from observer for '+str(date))
        result['title_subjects']=dict(subjects=len(subjects),priced=sum(n>0 for n in subjects.values()),
            groups=sum(map(len,subjects)),repeated=sorted(len(x) for x in subjects if len(x)>1))
        output[date or 'total']=result
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir',type=Path,help='optional private frozen sample directory')
    args=parser.parse_args()
    data=json.loads(FROZEN.read_text())
    sample=None
    if args.source_dir:
        sample=json.loads((args.source_dir/'cohort.local.json').read_text())
        if project(sample)!=data:
            raise ValueError('different source projection')
    print(json.dumps(replay(data,sample),indent=2,sort_keys=True))
