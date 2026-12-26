"""Triage deadline pairs in a stored catalog. No admission, pricing or history inference."""
from collections import defaultdict,Counter
from datetime import datetime
from itertools import combinations
from zoneinfo import ZoneInfo

from .market_catalog import unpack,market_body
from .rule_comparison import fields
from .util import Blocked,digest,epoch,utc

EASTERN=ZoneInfo("America/New_York")
RELATIVE='between market creation and the specified date, 11:59 pm et'
CUTOFF='by the specified date, 11:59 pm et'


def is_deadline(text):
    return isinstance(text,str) and any(t in text.lower() for t in (CUTOFF,RELATIVE))


def cutoff(m):
    label=m['groupItemTitle']
    date=datetime.strptime(label,'%B %d, %Y').replace(hour=23,minute=59,tzinfo=EASTERN)
    if (date.strftime('%B ')+str(date.day)+date.strftime(', %Y')!=label or
            epoch(m['endDate'])!=date.timestamp()):
        raise ValueError('cutoff')
    return date


def subject(m):
    suffix=' by '+m['groupItemTitle']+'?'
    q=m['question']
    return q[:-len(suffix)] if q.endswith(suffix) else None


def event(m):
    labels=m.get('events') or []
    if isinstance(labels,list) and len(labels)==1 and isinstance(labels[0],dict) and labels[0].get('id'):
        return str(labels[0]['id'])
    return None


def screen(a,b):
    """Compare time and exception terms only. Reverse zero is a hypothetical world."""
    def result(state,*,gap=None):
        return dict(a=a['id'],b=b['id'],event=event(a),state=state,gap=gap,
                    reverse_counterexample_payout=0 if state in ('read_terms','nested_time_only','history_needed') else None,
                    admission=False,priceable=None)
    if not event(a) or event(a)!=event(b):
        return result('different_event')
    if not is_deadline(a.get('description')) or a['description']!=b.get('description'):
        return result('different_body')
    try:
        early,late=cutoff(a),cutoff(b)
        if early==late:
            return result('date_mismatch')
        if early>late:
            a,b=b,a
            early,late=late,early
    except (TypeError,ValueError,KeyError,OverflowError,Blocked):
        return result('date_mismatch')
    if not subject(a) or subject(a)!=subject(b):
        return result('different_subject')
    # Identical descriptions can still carry distinct exception and event terms.
    x,y=fields(a),fields(b)
    policies=('events','resolutionSource','fallbackResolutionType','resolutionMechanism',
              'voidPolicy','missingDataPolicy','cancellationPolicy','negRisk','inline_context',
              'additionalContext','clarifications','sportsMarketType','line','gameStartTime')
    changed=[key for key in policies if digest(x[key])!=digest(y[key])]
    if changed:
        return dict(result('policy_mismatch'),changed=changed)
    if not x['fallbackResolutionType'] or not x['resolutionMechanism'] or x['negRisk'] is not False:
        return result('unknown_policy')
    text=a['description'].lower()
    if RELATIVE not in text:
        return result('read_terms')
    try:
        start_a,start_b=(epoch(m['createdAt']) for m in (a,b))
        if start_a>=early.timestamp() or start_b>=late.timestamp():
            return result('unknown_start')
    except (TypeError,KeyError,ValueError,Blocked,OverflowError):
        return result('unknown_start')
    if start_a<start_b:
        return result('history_needed',gap=[a['createdAt'],b['createdAt'] if start_b<early.timestamp() else a['endDate']])
    return result('nested_time_only')


def scan(db):
    """One consistent, bounded local index. A retained nomination is not an approval."""
    total=db.execute('SELECT count(*) FROM markets').fetchone()[0]
    n=db.execute("SELECT count(*) FROM markets WHERE status='eligible'").fetchone()[0]
    if n>12000:
        raise Blocked('deadline_screen_limit')
    groups=defaultdict(list)
    skipped=used=0
    for row in db.execute("SELECT id,title,body FROM markets WHERE status='eligible' ORDER BY id"):
        m=unpack(row)
        text=m.get('description')
        if (not isinstance(m,dict) or m.get('id')!=row['id'] or not isinstance(text,str) or not text.strip()
                or m.get('question')!=row['title'] or m.get('negRisk') is not False or not event(m)):
            skipped+=1
            continue
        if not is_deadline(text):
            continue
        used+=len(row['body'])
        if used>16*1024*1024:
            raise Blocked('deadline_screen_limit')
        groups[event(m),digest(text)].append(m)
    archive=defaultdict(Counter)
    for item in db.execute("""SELECT json_extract(body,'$.candidate.a'),json_extract(body,'$.candidate.b'),
                            status,count(*) FROM nominations GROUP BY 1,2,3"""):
        archive[item[0],item[1]][item[2]]=item[3]
    rows=[]
    markets={}
    for members in groups.values():
        if len(members)<2 or len({m.get('endDate') for m in members})<2:
            continue
        if len(members)>60:
            raise Blocked('deadline_screen_limit')
        for a,b in combinations(members,2):
            if a.get('endDate')==b.get('endDate'):
                continue
            r=screen(a,b)
            r.update(nominations=dict(archive.get((r['a'],r['b']),{})),
                     opposite=dict(archive.get((r['b'],r['a']),{})))
            rows.append(r)
            for m in (a,b):
                markets[m['id']]=market_body(m)
            if len(rows)>1000 or len(markets)>512:
                raise Blocked('deadline_screen_limit')
    if sum(len(str(m).encode()) for m in markets.values())>8*1024*1024:
        raise Blocked('deadline_screen_limit')
    rows.sort(key=lambda r:(r['a'],r['b']))
    return dict(total=total,eligible=n,skipped=skipped,events=len({r['event'] for r in rows}),
                rows=rows,markets=markets,states=dict(Counter(r['state'] for r in rows)),read_at=utc())


def allocate(rows,ranked,budget):
    """Offline only. Preserve every retrieved, oriented triage slot in the backlog."""
    keys={(r['a'],r['b']):i for i,r in enumerate(rows)
          if r['state'] in ('nested_time_only','history_needed','read_terms')}
    hits=list(dict.fromkeys(keys[p['a'],p['b']] for p in ranked if (p['a'],p['b']) in keys))
    first={}
    for i in hits:
        first.setdefault(rows[i]['event'],i)
    ids=set(first.values())
    queue=list(first.values())+[i for i in hits if i not in ids]
    return dict(retrieved=len(hits),ordinary=hits[:budget],event_first=queue[:budget],waiting=queue[budget:])
