"""Small private evidence for a single follow-up cost. No trade or portfolio data."""
import json
import re

from .logic import deterministic_review
from .markets import RULE_FIELDS, CLOB, rule_hash
from .observation_window import (TIMING, audit, cost_fields, decision_markets, paired_books,
                                 replay_cost, require, rule_receipt, validate_stream_refs)
from .pricing import quote
from .stream import URL
from .util import Blocked, dec, digest, dumps, utc

SCHEMA = 'orbit-follow-cost-v1'
MAX_BYTES = 512 * 1024
POLICY = ('max_book_age_seconds','max_book_skew_seconds','max_request_latency_seconds',
          'quantity_step','buffer_per_pair','fixed_cost','budget_per_trade','catalog_ttl_seconds','max_shares')
TERMS = RULE_FIELDS + (
    'active','closed','acceptingOrders','tradingEligible','feesEnabled','orderMinSize',
    'groupItemTitle','sportsMarketType','line','gameStartTime','missingDataPolicy','voidPolicy',
    'cancellationPolicy','_fetched_at','_clarification_check','_clarifications_checked_at',
    '_clarification_batch')
BAD_INPUT=(KeyError,IndexError,AttributeError,TypeError,ValueError,ArithmeticError,OSError,RecursionError)


def subset(obj,keys):
    return {k:obj[k] for k in keys if k in obj}


def terms(m):
    item=subset(m,TERMS)
    if 'feeSchedule' in m and m['feeSchedule'] is not None:
        item['feeSchedule']=subset(m['feeSchedule'],('rate','exponent','takerOnly'))
    item['events']=[subset(e,('id','title')) for e in m.get('events') or []]
    require(rule_hash(item)==rule_hash(m),'incomplete_saved_terms')
    return item


def public_book(record):
    # Preserve exact source digests. Do not copy unknown envelope fields to a file.
    raw=record['raw']
    require(isinstance(record.get('raw'),dict) and set(record)<={'source','method','origin','raw','sent_at','received_at','connection_session',
                          'constraints_source_snapshot','request_latency_measured','tape_ref'}
            and set(raw)<={'asks','bids','hash','asset_id','market','last_trade_price','min_order_size',
                           'tick_size','neg_risk','timestamp','version','epoch','event_type','seq'}
            and all(set(v)=={'price','size'} for side in ('asks','bids') for v in raw.get(side,[])),
            'unsupported_receipt_book')
    if 'tape_ref' in record:
        ref=record['tape_ref']
        require(record['source']==URL and record['method']=='persistent WebSocket depth push; RTT unknown'
                and set(ref)=={'file','seq','tape_session'}
                and re.fullmatch(r'[a-zA-Z0-9_.-]{1,160}',ref['file']), 'invalid_depth_source')
    else:
        require(record['source']==CLOB and record['method'] in ('GET /book','POST /books'),'invalid_rest_source')
    return record


def capture(store,rid,cid,pin):
    """Use one query-only snapshot and bind the click to the originally displayed price."""
    from .pipeline import latest
    try:
        with store.snapshot() as view:
            summary=view.get('scout_round',rid)
            run=latest(view,run_id=rid)
            require(summary and run,'saved_price_evicted')
            if 'attempt' in run:
                final=view.get('round_transition',run['attempt']+'/completed')
                require(run.get('publication')=='final' and final and final.get('sha256')==digest(run),
                        'saved_price_changed')
            ticks=[view.get('discovery_tick',f'{rid}/{i}') for i in range(1,31)]
            report=audit(summary,run,ticks)
            require(report['state']=='recorded','saved_price_trace_incomplete')
            entry,=[e for e in report['entries'] if e['id']==cid]
            require(entry['initial'] in TIMING and entry['priced_ticks'],'missing_saved_upgrade')
            c,=[candidate for candidate in run['candidates'] if candidate['id']==cid]
            markets=view.get('run_markets',rid,{})
            result=replay_cost(view,run,c,markets,ticks)
            require(result['state']=='cost_matched' and result['receipt_pin']==pin,'saved_price_changed')
            n=c['stream_tick']
            tick=ticks[n-1]
            row,=[r for r in tick['rows'] if r['id']==cid]
            a,b,source=decision_markets(view,run,c,markets,tick['at'])
            proof=None
            if result['certificate']=='bound' and result['clarifications']=='checked_empty':
                proof=dict(id=c['review']['certificate_id'],at=c['review']['certificate']['as_of'])
            body=dict(schema=SCHEMA,run=rid,metadata_source=source,
                      candidate=subset(c,('id','a','b','book_ids','constraint_ids','stream_tick','stream_checked_at')),
                      terms_hashes=[rule_hash(a),rule_hash(b)],markets=[terms(a),terms(b)],proof=proof,
                      policy={k:run['config'][k] for k in POLICY},
                      cost=cost_fields(c['curve']['best']),
                      books=[public_book(view.get('book',k)) for k in c['book_ids']+c['constraint_ids']],
                      tick=dict(session=tick['session'],at=tick['at'],number=n,refs=row['refs'],
                          constraints=row['constraints'],id=row['id'],synchronized=row['synchronized'],
                          stream=subset(tick['stream'],('state','connection_healthy','connection_session','updated_at'))))
        data={'body':body,'digest':digest(body)}
        require(len(dumps(data).encode())<=MAX_BYTES,'receipt_too_large')
        verify(data)
        return data
    except Blocked:
        raise
    except BAD_INPUT as exc:
        raise Blocked('invalid_saved_price') from exc


class _Books:
    def __init__(self,records):
        self.books={digest(r):public_book(r) for r in records}

    def get(self,kind,key):
        require(kind=='book','wrong_input_type')
        return self.books.get(key)


def size_limits(a,b,ba,bb,at,cfg,anchor):
    """Find the feasible grid around a known fill. Both boundaries use the original gates."""
    step=dec(cfg['quantity_step'])
    limit=dec(cfg['max_shares'])
    require(0<step<=limit and 0<anchor<=limit and limit/step<=10**15,'invalid_size_bounds')

    def gate(units):
        quantity=units*step
        if units<1:
            return 'below_minimum_shares'
        if quantity>limit:
            return 'above_share_limit'
        try:
            quote(a,b,ba,bb,quantity,at,cfg)
        except Blocked as exc:
            if str(exc) not in ('below_minimum_shares','below_minimum_cash','insufficient_ask_depth','over_budget'):
                raise
            return str(exc)
        return None

    # Under fixed asks, quantities and cash only increase. Costs including
    # per-level fee ceilings are nondecreasing, so each side has one transition.
    center=int(anchor/step)
    require(center*step==anchor and gate(center) is None,'invalid_size_anchor')
    left,right=1,center
    while left<right:
        mid=(left+right)//2
        if gate(mid) is None:
            right=mid
        else:
            left=mid+1
    first=left
    left,right=center,int(limit//step)
    while left<right:
        mid=(left+right+1)//2
        if gate(mid) is None:
            left=mid
        else:
            right=mid-1
    last=left
    return dict(first=first*step,last=last*step,step=step,
                lower=gate(first-1),upper=gate(last+1))


def verify(data,quantity=None):
    """Always replay the recorded size first. A different size is a separate offline scenario."""
    try:
        x=data['body']
        require(x['schema']==SCHEMA and digest(x)==data['digest'],'invalid_receipt')
        c,tick,saved,cfg=x['candidate'],x['tick'],x['cost'],x['policy']
        require(set(cfg)==set(POLICY) and all(dec(v)>=0 for v in cfg.values())
                and dec(cfg['quantity_step'])>0, 'invalid_saved_policy')
        a,b=x['markets']
        require(x['metadata_source'] in ('decision','legacy_round') and c['a']!=c['b']
                and [c['a'],c['b']]==[a['id'],b['id']]
                and x['terms_hashes']==[rule_hash(a),rule_hash(b)],'changed_rules')
        at=tick['at']
        require(x['run']==tick['session'] and c['id']==tick['id'] and utc(at)==c['stream_checked_at']
                and type(tick['number']) is int and 1<=tick['number']<=30
                and tick['number']==c['stream_tick'],'wrong_upgrade_tick')
        require(len(x['books'])==4 and [digest(r) for r in x['books']]==c['book_ids']+c['constraint_ids'],
                'missing_saved_books')
        # Reuse session/constraint checks. No profit or order status is asserted here.
        require(tick['synchronized'] is True,'unsynchronized_books')
        validate_stream_refs(tick,c,tick)
        books=paired_books(_Books(x['books']),c,a,b,tick,tick,cfg)
        original=quote(a,b,*books,saved['quantity'],at,cfg)
        expected=cost_fields(original)
        if 'conditions' not in saved:
            expected.pop('conditions')
        require(digest(saved)==digest(expected),'recomputed_cost_mismatch')
        proof=x['proof']
        if proof is not None:
            review=deterministic_review(a,b,proof['at'])
            require(review['certificate_id']==proof['id']
                    and rule_receipt(review,a,b,at,cfg,x['metadata_source'])==('bound','checked_empty'),
                    'unverified_saved_rule')
        def amount(q):
            return dict(quantity=q['quantity'],spend=q['spend'],buffer=q['buffer'],capital=q['capital'],
                        fees_a=q['a']['fees'],fees_b=q['b']['fees'])
        result=dict(amount(original),state='cost_matched',run=x['run'],tick=tick['number'],
                    a=c['a'],b=c['b'],at=utc(at),metadata_source=x['metadata_source'],
                    rule_reproduced=proof is not None,conditions_recorded='conditions' in saved,execution_ready=False)
        result['limits']=size_limits(a,b,*books,at,cfg,original['quantity'])
        if quantity is not None:
            require(re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,8})?',quantity) and dec(quantity)>0,
                    'invalid_receipt_quantity')
            try:
                require(dec(quantity)<=dec(cfg['max_shares']),'above_share_limit')
                result['alternative']=amount(quote(a,b,*books,quantity,at,cfg))
            except Blocked as exc:
                result['alternative']=dict(reason=str(exc))
        return result
    except Blocked:
        raise
    except BAD_INPUT as exc:
        raise Blocked('invalid_receipt') from exc


def decode(data):
    def unique(items):
        require(len(items)==len(dict(items)),'duplicate_key')
        return dict(items)
    require(len(data)<=MAX_BYTES,'receipt_too_large')
    try:
        value=json.loads(data.decode('utf-8'),object_pairs_hook=unique)
        require(isinstance(value,dict) and set(value)=={'digest','body'},'invalid_receipt')
        return value
    except BAD_INPUT as exc:
        raise Blocked('invalid_receipt') from exc
