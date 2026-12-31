"""Triage deadline pairs in a stored catalog. No admission, pricing or history inference."""
from collections import defaultdict,Counter
from datetime import datetime
from itertools import combinations
import json
from zoneinfo import ZoneInfo

from .market_catalog import unpack,market_body
from .rule_comparison import fields
from .util import Blocked,RESOURCES,digest,epoch,utc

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


def nomination_dates(a, b):
    """Keep frozen A/B order. Catalog timestamps alone never identify the logical premise."""
    from .review_window import deadline_detail

    detail = deadline_detail(a, b)
    dates = detail['dates'] if detail else [None, None]
    title_order = ('earlier' if dates[0] < dates[1] else 'later') if detail else None
    instants, legs = [], []
    for market, date in zip((a, b), dates):
        try:
            raw = market.get('endDate')
            if not isinstance(raw, str) or 'T' not in raw:
                raise ValueError('missing clock')
            instant = datetime.fromisoformat(raw)
            if instant.tzinfo is None:
                raise ValueError('missing timezone')
            local = instant.astimezone(EASTERN).isoformat()
            instant = instant.timestamp()
        except (TypeError, ValueError, OverflowError, OSError):
            instant = local = None
        instants.append(instant)
        legs.append(dict(id=market['id'], title_date=date, group=market.get('groupItemTitle'),
                         catalog_et=local))
    order = None
    if None not in instants:
        order = ('equal' if instants[0] == instants[1] else
                 'earlier' if instants[0] < instants[1] else 'later')
    check = screen(a,b)
    state = check['state']
    if title_order and order in ('earlier','later') and title_order != order:
        state = 'order_conflict'
    elif order is None or order == 'equal' or title_order is None:
        state = 'insufficient_dates'
    elif title_order == 'later':
        state = 'reverse_order'
    # screen() sorts the operands internally. Never attribute the opposite gap to A.
    gap = check['gap'] if state=='history_needed' and check['a']==a['id'] else None
    return dict(state=state, title_order=title_order, catalog_order=order, legs=legs,
                gap=gap, admission=False, rule_screen=check['state'])


def archived_dates(item):
    if item['candidate'].get('retrieval') in ('deadline_review_frontier','cross_event_deadline_review_frontier'):
        return nomination_dates(*item['markets'])


# Developer questions apply only to the selected versions, never to future
# rules on the same IDs. A scenario is not a statement about actual events.
OFFICE=json.loads((RESOURCES/'office_reviews.json').read_text())


def office(pair):
    exception=OFFICE.get(digest(pair))
    if exception is None:
        return None
    a,b=pair
    early,late=epoch(a['endDate']),epoch(b['endDate'])
    if not early<late:
        return None
    return dict(exception=exception,after_a=utc(early+(late-early)/2),
                reverse_payout=(1-1)+0,source='archived_rules_only')


def snapshot(m):
    # Keep the exact rule inputs even if the mutable catalog rotates. Never use
    # these archived fields to replace either current Gamma response.
    keys=('voidPolicy','missingDataPolicy','cancellationPolicy','_event_target',
          '_inline_context','_clarification_check','_clarifications_checked_at','_clarification_batch')
    return {**market_body(m),**{k:m[k] for k in keys if k in m}}


def _check(frozen,a,b,at):
    pair=frozen['markets']
    if (not isinstance(pair,list) or len(pair)!=2 or a==b or [m['id'] for m in pair]!=[a,b] or
            not pair[0].get('conditionId') or not pair[1].get('conditionId') or
            pair[0]['conditionId']==pair[1]['conditionId'] or
            any(not m.get('_source') or epoch(m['_fetched_at'])>at for m in pair) or
            frozen!={'pin':digest(pair),'markets':pair}):
        raise Blocked('deadline_reference_mismatch')
    row=screen(*pair)
    if (row['a'],row['b'])!=(a,b) or row['reverse_counterexample_payout'] is None:
        raise Blocked('deadline_reference_mismatch')
    return row


def freeze(db,a,b,pin,at):
    """Bind the requested version before any outbound request. Never accept client rule text."""
    pair=[]
    for mid in (a,b):
        row=db.execute("SELECT title,body FROM markets WHERE id=? AND status='eligible'",(mid,)).fetchone()
        if not row:
            raise Blocked('deadline_reference_mismatch')
        m=unpack(row)
        if m.get('question')!=row['title']:
            raise Blocked('deadline_reference_mismatch')
        pair.append(snapshot(m))
    ref=dict(markets=pair,pin=pin)
    _check(ref,a,b,at)
    return ref


def saved_reference(study):
    """Recompute the archived context. Review and price gates remain independent."""
    from .workbench import _saved_scope
    from .certificates import require_checked
    try:
        ref=study['deadline_context']
        start=epoch(study['started_at'])
        row=_check(ref,study['a'],study['b'],start)
        if study.get('rules_only') is not True:
            raise Blocked('deadline_reference_mismatch')
        scope='incomplete'
        if not study['metadata_errors']:
            a,b=[study['markets'][mid] for mid in (row['a'],row['b'])]
            at=study['review']['certificate']['as_of']
            if (not study.get('metadata_reads') or
                    any(not start<=epoch(x['started_at'])<=epoch(utc(at)) for x in study['metadata_reads']) or
                    any(not start<=epoch(m['_fetched_at'])<=epoch(utc(at)) for m in (a,b))):
                raise Blocked('deadline_reference_mismatch')
            try:
                for m in a,b:
                    require_checked(m,at,study['config'])
            except Blocked:
                # Preserve real nonempty notices and stale reads as unresolved.
                scope='needs_review'
            else:
                scope=_saved_scope(study,a,b)
        return dict(row,pin=ref['pin'],scope=scope,office=office(ref['markets']))
    except (TypeError,KeyError,AttributeError,ValueError,IndexError,OverflowError,Blocked) as error:
        raise Blocked('deadline_reference_mismatch') from error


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
        text=m.get('description') if isinstance(m,dict) else None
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
            for m in (a,b):
                markets[m['id']]=snapshot(m)
            if r['reverse_counterexample_payout'] is not None:
                pair=[markets[r['a']],markets[r['b']]]
                r.update(pin=digest(pair),office=office(pair))
            rows.append(r)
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
