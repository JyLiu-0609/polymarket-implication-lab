"""Retrieve bounded cross-event leads without treating a shared phrase as proof."""
from collections import defaultdict
from itertools import combinations
import re

from .coverage import events
from .logic import norm
from .util import epoch


YES = re.compile(r'\b(?:this|the) market (?:will )?resolv(?:e|es)\s*(?:to\s+|as\s+)?["“\']yes["”\']\s+if\s+',re.I)
END = re.compile(r'\botherwise\b|\n\s*\n',re.I)
WORDS = re.compile(r'[^\W\d_]+',re.UNICODE)
STOP = set(('who what when where why how will would could does did has have been being were '
            'this that these those their they them there any only all both other another with '
            'about after before above below not than then more less least most and from just '
            'also such what which same only between until into over under again market markets '
            'resolve resolves resolved price value make yes no any time june july april march '
            'january february august september october november december end beginning year '
            'date specified calendar listed valid eligibility eligible such result results').split())


def title_terms(market):
    return {w for w in WORDS.findall(market['question'].casefold()) if len(w)>=3 and w not in STOP}


def outcome_clause(description):
    start=YES.search(description[:6000])
    if not start:
        return ''
    tail=description[start.end():start.end()+520]
    return norm(END.split(tail,maxsplit=1)[0]).strip(' .,;')


def phrases(clause):
    words=WORDS.findall(clause.casefold())
    for width in (2,3):
        for pos in range(len(words)-width+1):
            group=words[pos:pos+width]
            if all(len(w)>=3 and w not in STOP for w in (group[0],group[-1])):
                yield ' '.join(group)


def event_ids(markets):
    return {mid:next(iter(groups)) for mid,market in markets.items() if len(groups:=events(market))==1}


def select_events(rows, markets, limit):
    """Spend at most one review slot on an event within this comparison arm."""
    members=event_ids(markets)
    covered=set()
    cutoff={mid:epoch(m['endDate']) for mid,m in markets.items()}
    selected=[]
    for row in rows:
        a,b=(members.get(row[leg]) for leg in ('a','b'))
        if not a or not b or a==b or {a,b}&covered or abs(cutoff[row['a']]-cutoff[row['b']])>370*86400:
            continue
        selected.append(row)
        covered.update((a,b))
        if len(selected)>=limit:
            break
    return selected


def clause_candidates(markets):
    groups=event_ids(markets)
    titles={mid:title_terms(m) for mid,m in markets.items()}
    cutoffs={mid:epoch(m['endDate']) for mid,m in markets.items()}
    bodies={mid:norm(m['description']) for mid,m in markets.items()}
    postings=defaultdict(list)
    for mid,m in markets.items():
        for phrase in sorted(set(phrases(outcome_clause(m['description'])))):
            postings[phrase].append(mid)
    matches=defaultdict(list)
    for phrase,mids in postings.items():
        if not 2<=len(mids)<=32:
            continue
        weight=(4096//len(mids))*(2 if phrase.count(' ')==2 else 1)
        for a,b in combinations(sorted(mids),2):
            if (a not in groups or b not in groups or groups[a]==groups[b] or titles[a]&titles[b]
                    or bodies[a]==bodies[b] or abs(cutoffs[a]-cutoffs[b])>370*86400):
                continue
            matches[a,b].append((weight,phrase))
    rows=[]
    for (a,b),features in matches.items():
        if len(features)<2 and features[0][1].count(' ')==1:
            continue
        ranked=sorted(features,key=lambda value:(-value[0],value[1]))[:5]
        rows.append(dict(a=a,b=b,score=sum(w for w,_ in ranked),shared_phrases=[p for _,p in ranked],
                         title_overlap=[],retrieval='outcome_clause_bridge',family='events:'+','.join(sorted((groups[a],groups[b])))))
    return sorted(rows,key=lambda r:(-r['score'],r['a'],r['b']))
