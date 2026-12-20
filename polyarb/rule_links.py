"""Read-only post-study retrieval. Does not reserve model calls or publish trade proofs."""
from collections import Counter, defaultdict
import re

from .breadth import frozen, study_for, vocabulary
from .bridge_index import outcomes
from .scopes import CASES, review


def tokens(m):
    text=re.sub(r'https?://\S+', ' ', outcomes(m))
    return re.findall(r'[a-z0-9]+',text.casefold())


def phrases(words):
    return {tuple(words[j:j+5]) for j in range(len(words)-4)}


def links(items):
    """Each title must occur in the opposite rule via at least one uncommon term."""
    titles=[vocabulary(m['question']) for m in items]
    docs=[tokens(m) for m in items]
    bodies=defaultdict(list)
    for i,doc in enumerate(docs):
        for word in set(doc):
            if len(word)>=4 and word.isalpha() and len(bodies[word])<=12:
                bodies[word].append(i)  # Stop indexing a term after the 13th document.
    arrows=defaultdict(set)
    for i,title in enumerate(titles):
        for word in title:
            target=bodies.get(word,())
            if len(target)<=12:
                for j in target:
                    if i!=j and title.isdisjoint(titles[j]):
                        arrows[i,j].add(word)
    candidates=[(i,j) for i,j in sorted(arrows) if i<j and (j,i) in arrows]
    if not candidates:
        return []
    # Count overlapping phrases once per document. Repeated boilerplate is weak evidence.
    needed={i for pair in candidates for i in pair}
    spans={i:phrases(docs[i]) for i in needed}
    common={pair:spans[pair[0]] & spans[pair[1]] for pair in candidates}
    relevant=set().union(*common.values())
    freq=Counter()
    for doc in docs:
        freq.update(phrases(doc) & relevant)
    results=[]
    for (i,j),shared in common.items():
        score=sum(freq[w]<=8 for w in shared)
        if score>=20:
            results.append(dict(i=i,j=j,shared_phrases=score,
                                left_in_right=sorted(arrows[i,j]),right_in_left=sorted(arrows[j,i])))
    return sorted(results,key=lambda v:(-v['shared_phrases'],v['i'],v['j']))


def report(store,key=None,*,include_rules=False):
    study=study_for(store,key)
    if not study:
        return {}
    items=frozen(store,study)
    pos={i:k for k,group in enumerate(study['groups']) for i in group}
    old={tuple(sorted((a,b))) for a,b,_ in study['baseline']}
    entries=[]
    def summary(i,j):
        a,b=items[i],items[j]
        return dict(a=a['id'],b=b['id'],question_a=a['question'],question_b=b['question'],
                    different_batches=pos[i]!=pos[j],in_baseline=tuple(sorted((a['id'],b['id']))) in old)
    for hit in links(items):
        entries.append({**summary(hit['i'],hit['j']),**hit})
    # Keep separately audited, shared-title relations distinct from the word-disjoint test.
    scopes=[]
    indices={m['id']:i for i,m in enumerate(items)}
    for case in CASES:
        if all(mid in indices for mid in case.ids):
            i,j=[indices[mid] for mid in case.ids]
            result=review(items[i],items[j])
            scopes.append({**summary(i,j),'review':result})
    extra={}
    if include_rules:
        ids={r[k] for r in scopes+entries for k in 'ab'}
        extra['rules']={mid:items[indices[mid]] for mid in ids}
    return dict(**extra,id=study['id'],events=len(items),scope='Frozen rule audit only. No inference or pricing.',
                disjoint_leads=len(entries),cross_batch=sum(r['different_batches'] for r in entries),
                outside_baseline=sum(not r['in_baseline'] for r in entries),
                entries=entries,reviewed_scopes=scopes)
