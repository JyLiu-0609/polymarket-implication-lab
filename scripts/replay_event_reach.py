"""Link two frozen reviews to preceding quotes by anonymous event membership."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import replay_price_paths as prices
from scripts import replay_review_allocation as reviews
from polyarb.price_paths import attribute
from polyarb.review_window import checked, event_ids, event_reach, without_slot, require
from polyarb.util import digest, epoch

LINKS=ROOT/'docs/acceptance/orbit-event-reach-2026-12-26.json'
EXPECTED='329d5b9c5ff61f323f1c8c05cec97bd1df276ab65f25a808b7ec10ec31eda8ed'


def link(sample,cohort):
    """Local only. Verify every shared receipt. Reset pseudonyms across cohorts."""
    records=sample['records']
    rows=cohort['rows']
    stop=next(i for i,(r,t) in enumerate(records) if r['id']==rows[0]['id'])
    require(all(written < epoch(rows[0]['started']) for _,written in records[:stop]),
            'future_history')
    labels={}
    directions={}
    ids={}

    def encode(g):
        members=event_ids(g)
        require(members,'unknown_event_id')
        return [ids.setdefault(k,len(ids)+1) for k in members]

    for r,_ in records[:stop]:
        for request in r['survey']['rows']:
            label=request[3]
            if label not in labels:
                labels[label]=encode(label)
    for j,r in enumerate(rows):
        q,written=records[stop+j]
        require(written==r['published'] and q['survey']['started']==r['started']
                and all(q[k]==r[k] for k in ('id','checks','valid','first','repeat','at')),
                'different_shared_receipt')
        for _,_,g,_,_,_ in checked(r):
            if g and g not in directions:
                directions[g]=encode(g)
    return dict(stop=stop,prices=list(labels.values()),reviews=list(directions.values()))


def recount(pricing, cohort, links):
    """Event set intersections, independent of the observer's per-ID ranking."""
    asked=set()
    priced=set()
    for row in pricing['rounds'][:links['stop']]:
        for _,gid,stage in row[-1]:
            ids=links['prices'][gid]
            asked.update(ids)
            if stage:
                priced.update(ids)
    seen,reviewed,proved,requested,valid=(set() for _ in range(5))
    for row in cohort['rows']:
        for i,(_,_,g,_,proof,result) in enumerate(row['items']):
            require(g is not None,'unclassified_frozen_label')
            ids=links['reviews'][g-1]
            seen.update(ids)
            if i not in row['no_slot']:
                reviewed.update(ids)
            if proof:
                proved.update(ids)
            if result!='unrequested':
                requested.update(ids)
            if result.endswith('_priced'):
                valid.update(ids)
    require(valid<=requested<=proved<=reviewed<=seen and priced<=asked,'inconsistent_reach')
    return {k:dict(no_slot=len(subset-reviewed),other=len(subset & (reviewed-proved)),
                   unquoted=len(subset & (proved-requested)),blocked=len(subset & (requested-valid)),
                   priced=len(subset & valid))
            for k,subset in [('unseen',seen-asked),('attempted',(seen & asked)-priced),
                             ('priced',seen & priced)]}


def verify(links,source=None):
    require(digest(links)==EXPECTED,'different_linkage')
    pricing=json.loads(prices.FROZEN.read_text())
    review=json.loads(reviews.REPORT.read_text())
    require(digest(pricing)==prices.PROJECTION and digest(review)==links['review_digest'],'different_parent')
    reviews.verify(review,source/'review-allocation' if source else None)
    if source:
        sample=json.loads((source/'price-attribution/cohort.local.json').read_text())
        require(prices.project(sample)==pricing,'different_price_archive')
    results={}
    for stage in ('first','later'):
        data=links[stage]
        matrix=recount(pricing,review[stage],data)
        if source:
            cohort=json.loads((source/'review-allocation'/(stage+'.local.json')).read_text())
            require(link(sample,cohort)==data,'wrong_join')
            before=attribute(sample['records'][:data['stop']])
            prior=[(x['group'],x['kind']!='never') for x in before['items']]
            result=event_reach(prior,[checked(r) for r in cohort['rows']],
                               [without_slot(r['run']) for r in cohort['rows']])
            require(matrix==result['buckets'] and not result['unknown_visits'],'different_counts')
        results[stage]=matrix
    return results


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir',type=Path,help='optional private parent of both frozen directories')
    args=parser.parse_args()
    print(json.dumps(verify(json.loads(LINKS.read_text()),args.source_dir),indent=2))
