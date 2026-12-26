"""Compare two existing rule observations. Never fetch data or grant admission."""
import json
import re

from .certificates import leg, require_checked
from .markets import RULE_FIELDS, rule_hash
from .util import Blocked, digest, epoch
from .workbench import verify_history_row


def fields(market):
    # Rule hashes omit several title substitutions and exception policies.
    card = leg(market)
    return {**{name:market.get(name) for name in RULE_FIELDS}, **card['context'],
            'events':card['events'], 'inline_context':card['inline'],
            'sportsMarketType':market.get('sportsMarketType'), 'line':market.get('line')}


def changes(frozen, current, at, cfg):
    old, new = fields(frozen), fields(current)
    differing = sorted(k for k in old if digest(old[k])!=digest(new[k]))
    try:
        require_checked(current,at,cfg)
        clarification = 'empty_verified_at_read'
    except Blocked as exc:
        clarification = str(exc)
    notices = current.get('clarifications')
    earlier = None
    if isinstance(notices,list):
        try:
            earlier = sum(epoch(e['createdAt'])<=epoch(frozen['_fetched_at']) for e in notices)
        except (TypeError,ValueError,KeyError):
            pass
    prior = frozen.get('_clarification_check')
    return dict(market=current['id'], prior_check=bool(prior), earlier_notices=earlier,
                frozen_hash=rule_hash(frozen), current_hash=rule_hash(current),
                changed=differing, before={k:old[k] for k in differing}, after={k:new[k] for k in differing},
                frozen_at=frozen['_fetched_at'], current_at=current['_fetched_at'],
                clarification=clarification, label=current.get('groupItemTitle'),
                created=current.get('createdAt'), end=current.get('endDate'),
                fallback=current.get('fallbackResolutionType'))


def compare(db, study, nomination=None):
    """Use only ordered, unambiguous historical inputs. No best-match selection."""
    if study.get('rules_only') is not True:
        raise Blocked('comparison_requires_rule_study')
    verify_history_row(study)
    a,b = study['a'],study['b']
    report = dict(study=study['id'], pair=[a,b], checked_at=study['finished_at'])
    if 'deadline_context' in study:
        if nomination is not None:
            raise Blocked('deadline_reference_mismatch')
        from .deadline_windows import saved_reference
        report['deadline']=saved_reference(study)
        if study['metadata_errors']:
            return dict(report,state='missing_current')
        pair=study['deadline_context']['markets']
        observed=max((m['_fetched_at'] for m in pair),key=epoch)
        return compare_fields(report,study,pair,observed,None,{},None)
    if study['metadata_errors']:
        return dict(report,state='missing_current')
    if nomination is not None:
        if not isinstance(nomination,str) or not re.fullmatch('[a-f0-9]{64}',nomination):
            raise Blocked('invalid_nomination_reference')
        hits = db.execute('SELECT key,body FROM nominations WHERE key=?',(nomination,)).fetchall()
    else:
        hits = db.execute("""SELECT key,body FROM nominations
            WHERE json_extract(body,'$.candidate.a')=? AND json_extract(body,'$.candidate.b')=?
            LIMIT 2""",(a,b)).fetchall()
    if not hits:
        from .components import archived_pair
        fallback=archived_pair(db,a,b) if nomination is None else None
        if not fallback:
            return dict(report,state='no_match')
        pair,reference=fallback
        times=[m.get('_fetched_at') for m in pair]+[reference['received_file_mtime']]
        if not all(times):
            return dict(report,state='incomplete_frozen')
        observed=max(times,key=epoch)
        if epoch(observed)>epoch(study['started_at']):
            return dict(report,state='later_component')
        return compare_fields(dict(report,component=reference),study,pair,observed,None,{},None)
    if len(hits)>1:
        return dict(report,state='ambiguous')
    key,body = hits[0]
    archive = json.loads(body)
    candidate = archive['candidate']
    pair = archive['markets']
    if ([candidate['a'],candidate['b']]!=[a,b] or [m['id'] for m in pair]!=[a,b]):
        raise Blocked('wrong_nomination_direction')
    observed = archive.get('as_of')
    if not observed or any(not m.get('_fetched_at') or not m.get('description') for m in pair):
        return dict(report,state='incomplete_frozen')
    if epoch(observed)>epoch(study['started_at']) or any(epoch(m['_fetched_at'])>epoch(observed) for m in pair):
        return dict(report,state='later_nomination')
    # A stored developer note cannot describe different rule versions.
    triage = archive.get('review',{}).get('developer_triage')
    if triage:
        evidence = triage['evidence']
        if len(evidence)!=2 or {e['market_id']:e['rule_hash'] for e in evidence}!={m['id']:rule_hash(m) for m in pair}:
            raise Blocked('nomination_evidence_mismatch')
    return compare_fields(report,study,pair,observed,key,candidate,triage)


def compare_fields(report,study,pair,observed,key,candidate,triage):
    a,b=report['pair']
    at = study['review']['certificate']['as_of']
    live = [study['markets'][mid] for mid in (a,b)]
    if any(not m.get('_fetched_at') or not m.get('description') for m in live):
        return dict(report,state='missing_current')
    if any(not epoch(observed)<=epoch(m['_fetched_at'])<=epoch(study['finished_at']) for m in live):
        return dict(report,state='unverified_time')
    legs = [changes(m,n,at,study['config']) for m,n in zip(pair,live)]
    state='matched'
    if any(x['changed'] or x['frozen_hash']!=x['current_hash'] for x in legs):
        state='changed'
        # A catalog-only snapshot may have never queried the separate feed.
        # Additional evidence does not establish a change after nomination.
        deltas = [x for x in legs if x['changed']]
        if deltas and all(x['changed']==['clarifications'] and not x['prior_check']
                          and not x['before']['clarifications'] and x['after']['clarifications']
                          for x in deltas):
            state='clarification_gap'
    elif any(x['clarification']!='empty_verified_at_read' for x in legs):
        state='unverified_clarifications'
    return dict(report, state=state, nomination=key, frozen=observed, legs=legs,
                shared_body=live[0]['description']==live[1]['description'],
                fallback_differs=live[0].get('fallbackResolutionType')!=live[1].get('fallbackResolutionType'),
                challenge=candidate.get('challenge') if state=='matched' else None,
                unresolved=triage.get('open_question') if state=='matched' and triage else None)
