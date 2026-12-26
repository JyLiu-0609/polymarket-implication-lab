"""Read-only discovery of possible prerequisites. A lead cannot authorize a quote."""
from collections import Counter, defaultdict
from datetime import date
import json
import re

from .audit import retrieve
from .coverage import events
from .logic import deterministic_review
from .market_catalog import market_body
from .markets import eligibility, rule_hash
from .util import Blocked, digest, epoch, utc

NAME = r"([A-Za-z0-9][A-Za-z0-9 &.'-]{0,62})"
DATE = r"([A-Z][a-z]+ [0-9]{1,2},? 20[0-9]{2})"
MONTHS = "January February March April May June July August September October November December".split()
TITLES = {
    'fdv': re.compile(NAME + r' FDV above \$[0-9]+(?:\.[0-9]+)?[MB] one day after launch\?'),
    'launch': re.compile('Will ' + NAME + ' launch a token by ' + DATE + r'\?'),
    'valued': re.compile(NAME + r' \$[0-9]+(?:\.[0-9]+)?[tTbB]\+ IPO before (20[0-9]{2})\?'),
    'ipo': re.compile('Will ' + NAME + ' IPO by ' + DATE + r'\?'),
    'round': re.compile('Will ' + NAME + r' advance to the ((?:Eastern|Western) Conference (?:Finals|Semifinals)|Second Round) (?:in|of) the (20[0-9]{2}) (NBA|Stanley Cup) Playoffs\?')
}
LABELS = {'token':'代币估值 → 正式发行','ipo':'上市估值 → 完成上市','playoffs':'晋级决赛 → 进入前一轮'}
CHECKS = {
    'token':'检验代币身份、公开交易和排除品种。若只有不符合 B 条件的代币达到估值，A 是、B 否时每对支付为 0。',
    'ipo':'核查定价日与首次公开交易日。若 A 接受截止后挂牌而 B 不接受，A 是、B 否时每对支付为 0。',
    'playoffs':'核查比赛是否按原赛制进行、轮空或改制能否跳过前一轮，以及各轮宣布和取消期限。跳过 B 但进入 A 时每对支付为 0。'
}


def calendar(value):
    month,day,year=value.replace(',','').split()
    return date(int(year),MONTHS.index(month)+1,int(day))


def anchor(m):
    """Require named subject and affirmative outcome clause, not a title match alone."""
    if (m.get('clarifications') or m.get('additionalContext') or len(events(m))!=1
            or m.get('negRisk') is not False or m.get('resolutionMechanism')!='oracle'):
        return None
    q=m.get('question')
    text=m.get('description')
    if not isinstance(q,str) or not isinstance(text,str) or len(text)>65536:
        return None
    body=' '.join(text.translate(str.maketrans('“”’','""\'')).split())
    for kind,pattern in TITLES.items():
        match=pattern.fullmatch(q)
        if not match:
            continue
        name=match[1]
        if kind=='round':
            stage,year,league=match.group(2,3,4)
            if (m.get('groupItemTitle')!=name or
                    not body.startswith(f'This market will resolve "Yes" if the listed team reaches the {stage} of the {year} {league} Playoffs.')):
                return None
            if league=='NBA' and m.get('resolutionSource')=='https://www.nba.com/' and stage!='Second Round':
                return ('playoffs',name,year,league,stage.split()[0]),stage.endswith(' Finals'),None
            if league=='Stanley Cup' and m.get('resolutionSource')=='https://www.nhl.com/' and 'Semifinals' not in stage:
                return ('playoffs',name,year,league),stage!='Second Round',None
            return None
        prefix='This market will resolve to "Yes" if '
        if kind=='fdv':
            if not body.startswith(tuple(prefix+f"the Fully Diluted Valuation of {name}'s {token} is greater than the value specified in the title 1 day after launch."
                                         for token in ('governance token','token'))):
                return None
            deadlines=re.findall(r"If "+re.escape(name)+r" \([^)]{1,150}\) doesn't launch a token by "+DATE+r", 11:59 PM ET, this market will resolve to \"No\"",body)
            if len(deadlines)==1 and 'tradable to be considered a launch' in body:
                return ('token',name),True,calendar(deadlines[0])
        elif kind=='valued':
            if not body.startswith(prefix+name+' completes an initial public offering (IPO) valued at $'):
                return None
            close=date(int(match[2])-1,12,31)
            if f'at the time of the IPO by December 31, {close.year}, 11:59 PM ET.' in body:
                return ('ipo',name),True,close
        else:
            if calendar(m.get('groupItemTitle',''))!=calendar(match[2]):
                return None
            if kind=='launch' and body.startswith(prefix+name+' officially launches a token by ') and (
                    f'Only an official token launched by {name} after the creation of this market will qualify.' in body):
                return ('token',name),False,calendar(match[2])
            if kind=='ipo' and body.startswith(prefix+name+' completes an Initial Public Offering (IPO) by the listed date,'):
                return ('ipo',name),False,calendar(match[2])
    return None


def links(markets):
    groups=defaultdict(lambda: ([],[]))
    for m in markets:
        try:
            entry=anchor(m)
            if entry:
                subject,high,end=entry
                groups[subject][int(high)].append((m,end,epoch(m.get('createdAt'))))
        except (ValueError,TypeError,OverflowError,AttributeError):
            continue
    result=[]
    for subject,(targets,sources) in sorted(groups.items()):
        kind=subject[0]
        for a,da,sa in sources[:24]:
            for b,db,sb in targets[:24]:
                if a['id']==b['id'] or events(a)&events(b):
                    continue
                flags=[]
                if da and db<da:
                    flags.append('earlier_end')
                if kind=='token' and sb>sa:
                    flags.append('later_start')
                if kind=='ipo' and '30 calendar days' in a['description']:
                    flags.append('grace_period')
                if any(a.get(k)!=b.get(k) for k in ('fallbackResolutionType','cancellationPolicy','voidPolicy','missingDataPolicy')):
                    flags.append('policy_difference')
                result.append(dict(a=a['id'],b=b['id'],kind=kind,subject=digest(subject),flags=flags,
                                   end_a=da.isoformat() if da else None,end_b=db.isoformat() if db else None))
    return sorted(result,key=lambda x:(x['end_a']!=x['end_b'],x['subject'],x['a'],x['b']))


def experiment(sample, *, visited=(), reserved=(), quota=12):
    if type(quota)!=int or not 0<=quota<=12:
        raise Blocked('invalid_review_budget')
    markets=sample['eligible']
    by={m['id']:m for m in markets}
    if len(by)!=len(markets):
        raise Blocked('duplicate_market')
    versions={i:rule_hash(m) for i,m in by.items()}
    seen={i for label in sample['prior'] if label.startswith('events:') for i in label[7:].split(',')}
    past={tuple(sorted(k)) for k in sample['past']}
    queue=set(sample['queue'])
    baseline,_=retrieve(markets,sample['config'],templates=True)
    matches=links(markets)
    known={(r['a'],r['b']) for r in baseline}
    extra={(r['a'],r['b']):r for r in matches}
    def select(rows,prior):
        selected=[]
        used=seen|set(prior)
        subjects=set(reserved)
        for r in rows:
            if len(selected)>=quota:
                break
            x,y=r['a'],r['b']
            a,b=by[x],by[y]
            ids=events(a)|events(b)
            key=digest([x,y,versions[x],versions[y]])
            if (key in queue or not events(a) or not events(b) or ids&used
                    or tuple(sorted((x,y))) in past):
                continue
            clue=extra.get((x,y))
            if clue and clue['subject'] in subjects:
                continue
            if clue:
                subjects.add(clue['subject'])
            used.update(ids)
            verdict=deterministic_review(a,b,sample['now'])
            selected.append(dict(a=x,b=y,key=key,members=sorted(ids),outside_retrieval=(x,y) not in known,
                                 status=verdict['status'],reason=verdict['reason'],**{
                                     k:v for k,v in (clue or {}).items() if k not in ('a','b')}))
        return selected
    control=select(baseline,visited)
    proposed=select(matches+baseline,visited)
    return dict(control=control,proposed=proposed,leads=[r for r in proposed if r.get('kind')],
                raw=len(known),matches=len(matches),extra=len(set(extra)-known))


def collect(db, cfg, now):
    """One collector read transaction, with its own as-of time. Do not infer a past scan."""
    if cfg.get('background') is not True or not 0<cfg['catalog_ttl_seconds']<=86400:
        raise Blocked('missing_rolling_config')
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {'discovery_pool','discovery_seen','discovery_queue','quoted_groups','quoted_pairs'}<=tables:
        raise Blocked('missing_rolling_input')
    total=db.execute('SELECT count(*) FROM discovery_pool').fetchone()[0]
    if total>40000:
        raise Blocked('pool_too_large')
    eligible=[]
    reasons=Counter()
    for row in db.execute("""SELECT p.id,p.body,p.seen,s.rule_hash FROM discovery_pool p
                             LEFT JOIN discovery_seen s ON p.id=s.id WHERE p.seen>=? ORDER BY p.id""",
                          (now-cfg['catalog_ttl_seconds'],)):
        try:
            raw=json.loads(row['body'])
            if (not isinstance(raw,dict) or not isinstance(raw.get('id'),str)
                    or not re.fullmatch('[1-9][0-9]{0,15}',raw['id']) or raw['id']!=row['id']
                    or rule_hash(raw)!=row['rule_hash']):
                raise Blocked('changed')
            if row['seen']>now or epoch(raw['_fetched_at'])>now:
                raise Blocked('future')
            if now-epoch(raw['_fetched_at'])>cfg['catalog_ttl_seconds']:
                raise Blocked('stale')
            eligibility(raw,now,cfg)
            item=market_body(raw)
            for k in ('missingDataPolicy','voidPolicy','cancellationPolicy','_event_target'):
                if k in raw:
                    item[k]=raw[k]
            if rule_hash(item)!=row['rule_hash']:
                raise Blocked('changed')
            eligible.append(item)
        except Blocked as exc:
            reasons[str(exc)]+=1
        except (ValueError,KeyError,TypeError,OverflowError,AttributeError):
            reasons['invalid']+=1
    return dict(now=now,total=total,eligible=eligible,reasons=dict(reasons),
                config={k:cfg[k] for k in ('topics','min_liquidity','min_volume_24h','catalog_ttl_seconds','background')},
                queue=[r[0] for r in db.execute('SELECT key FROM discovery_queue ORDER BY key')],
                prior=[r[0] for r in db.execute('SELECT family FROM quoted_groups ORDER BY family')],
                past=[list(r) for r in db.execute('SELECT lo,hi FROM quoted_pairs ORDER BY lo,hi')])


def archive(db,sample):
    """Append pending leads to the separate research index only. Never write a proof."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='discovery_pool'").fetchone():
        raise Blocked('collector_cannot_be_destination')
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    before,subjects,visited,existing=set(),set(),set(),set()
    for r in db.execute('SELECT key,body FROM nominations'):
        item=json.loads(r[1])
        existing.add(r[0])
        ids=set().union(*(events(m) for m in item['markets']))
        before.update(ids)
        if item['candidate'].get('retrieval')=='prerequisite':
            subjects.add(item['candidate']['subject'])
            visited.update(ids)
    at=utc(sample['now'])
    selected=experiment(sample,visited=visited,reserved=subjects)
    index={m['id']:m for m in sample['eligible']}
    counts=Counter()
    keys=[]
    for row in selected['leads']:
        key=row['key']
        if key in existing:
            counts['existing']+=1
            continue
        if len(existing)+len(keys)>=1200:
            counts['capacity']+=1
            continue
        if row['status']!='needs_review':
            counts['other_verdict']+=1
            continue
        markets=[index[row[k]] for k in 'ab']
        if any(epoch(m['_fetched_at'])>sample['now'] for m in markets):
            raise Blocked('future_market')
        kind=row['kind']
        candidate=dict(a=row['a'],b=row['b'],family='events:'+','.join(row['members']),
                       retrieval='prerequisite',subject=row['subject'],topic_source='prerequisite_rules',
                       condition=dict(kind=kind,label=LABELS[kind],flags=row['flags'],check=CHECKS[kind],
                                      end_a=row['end_a'],end_b=row['end_b'],
                                      outside_retrieval=row['outside_retrieval'],
                                      member_overlap=sorted(before.intersection(row['members']))))
        review=dict(status='needs_review',reason=row['reason'],direction='A=>B',
                    rule_hash_a=rule_hash(markets[0]),rule_hash_b=rule_hash(markets[1]))
        item=dict(as_of=at,candidate=candidate,markets=markets,review=review)
        category={'ipo':'business','token':'crypto','playoffs':'sports'}[kind]
        db.execute('INSERT INTO nominations VALUES(?,?,?,?,?)',
                   (key,category,'needs_review',sample['now'],json.dumps(item,ensure_ascii=False)))
        keys.append(key)
    return dict(at=at,inserted=len(keys),keys=keys,omitted=dict(counts),retained=sample['total'],
                eligible=len(index),excluded=sample['reasons'],lead_checks=len(selected['leads']),
                pricing=None,model_calls=0,book_requests=0)
