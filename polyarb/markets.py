from __future__ import annotations
import json
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from .util import Blocked, dec, digest, epoch, utc

GAMMA = 'https://gamma-api.polymarket.com'
CLOB = 'https://clob.polymarket.com'
EXCEPTION_FIELDS = ('missingDataPolicy', 'voidPolicy', 'cancellationPolicy')
RULE_FIELDS = ('id','question','description','resolutionSource','endDate','startDate','createdAt','conditionId',
               'clobTokenIds','positionIds','outcomes','negRisk','fallbackResolutionType','resolutionMechanism',
               'version','additionalContext','clarifications','umaResolutionStatuses','questionID','requestId') + EXCEPTION_FIELDS


def catalog_rows(rows, errors):
    # Rows without an identity cannot be deduplicated or stored as markets.
    if not isinstance(rows, list):
        raise Blocked('invalid_catalog_envelope')
    valid = [m for m in rows if isinstance(m, dict) and type(m.get('id')) in (int, str)
             and str(m['id']).strip()]
    if len(valid) != len(rows):
        errors.append('invalid_market_id:' + str(len(rows) - len(valid)))
    return valid


def event_identity(m):
    events = m.get('events', [])
    if not isinstance(events, list) or any(
            not isinstance(e, dict) or type(e.get('id')) not in (str, int)
            or not str(e['id']).strip() or not isinstance(e.get('title', ''), str)
            for e in events):
        raise Blocked('invalid_market_events')
    return [[e.get('id'), e.get('title')] for e in events]


def rule_hash(m):
    # Preserve existing pins when there is no additional exception policy.
    fields={k:m.get(k) for k in RULE_FIELDS if k not in EXCEPTION_FIELDS or m.get(k) is not None}
    if str(m.get('question', '')).endswith(' NBA Playoffs?'):
        fields.update({k:m[k] for k in ('teamName','teamId','slug') if k in m})
    if m.get('sportsMarketType')=='totals':
        fields.update({k:m.get(k) for k in ('sportsMarketType','gameStartTime','line','groupItemTitle')})
        try:
            fields['event_identity']=event_identity(m)
        except Blocked:
            # The sweep indexes raw rows before eligibility. Keep the bad row
            # distinct and count it as excluded in tradable(), not as a proof.
            fields['invalid_events']=m.get('events')
    return digest(fields)

def array(x):
    if isinstance(x, str):
        try:
            x = json.loads(x)
        except ValueError as e:
            raise Blocked('invalid_outcome_array') from e
    if not isinstance(x, list):
        raise Blocked('expected_array')
    return x

def token(m, side):
    version = m.get('version', 'v1')
    if version not in ('v1','v2'):
        raise Blocked('unsupported_protocol_version')
    outcomes = m.get('outcomes')
    if isinstance(outcomes, dict):
        field = 'positionId' if version == 'v2' else 'tokenId'
        try:
            ids = {k.lower():str(v[field]) for k,v in outcomes.items()}
        except (TypeError, KeyError) as e:
            raise Blocked('missing_outcome_id') from e
    else:
        labels = array(outcomes)
        values = array(m.get('positionIds') if version == 'v2' else m.get('clobTokenIds'))
        if len(labels) != 2 or len(values) != 2:
            raise Blocked('not_binary_market')
        ids = {str(k).lower():str(v) for k,v in zip(labels,values)}
    if set(ids)=={'over','under'}:
        # Only verified full-game totals. Position IDs follow outcome order.
        from .expanded import sports
        if sports(m) and len(set(ids.values()))==2:
            ids={'yes':ids['over'],'no':ids['under']}
    if set(ids) != {'yes','no'} or len(set(ids.values())) != 2 or any(v in ('None','') for v in ids.values()):
        raise Blocked('not_yes_no_market')
    return ids[side.lower()]

def tradable(m, now):
    event_identity(m)
    if (not isinstance(m.get('description'),str) or not m.get('description')
            or not isinstance(m.get('question'),str) or not m.get('conditionId')):
        raise Blocked('missing_complete_rules_or_condition_id')
    token(m, 'yes'); token(m, 'no')
    if m.get('active') is not True or m.get('closed') is not False or m.get('acceptingOrders') is not True:
        raise Blocked('not_accepting_orders')
    if m.get('tradingEligible') is False:
        raise Blocked('not_trading_eligible')
    if m.get('negRisk') is not False:
        raise Blocked('negative_risk_or_unknown_unsupported')
    if m.get('endDate') is None or epoch(m['endDate']) <= now:
        raise Blocked('market_expired_or_unknown_end')

class MarketClient:
    def __init__(self, http, store, cfg):
        self.http, self.store, self.cfg = http, store, cfg

    def catalog(self, run, force=False):
        if self.cfg.get('catalog_mode')=='sweep':
            from .discovery import catalog
            return catalog(self,run)
        cfg = self.cfg
        params = {'closed':'false','limit':cfg['page_size'],'order':'liquidityNum','ascending':'false','version':cfg['versions']}
        key = digest([params,cfg['max_markets'],cfg.get('seed_market_ids',[])])
        old = self.store.get('catalog','latest')
        if not force and old and old['filter_key'] == key and time.time()-old['finished_at_epoch'] < cfg['catalog_ttl_seconds']:
            return old
        state = self.store.get('checkpoint',key,{})
        if state.get('complete') or time.time()-state.get('started_at',0) > 3600:
            state = {}
        markets = {str(m['id']):m for m in state.get('markets',[])}
        cursor = state.get('cursor')
        pages = state.get('pages',[])
        started = state.get('started_at',time.time())
        errors = []
        complete = False
        while len(markets) < cfg['max_markets']:
            p = dict(params)
            if cursor:
                p['after_cursor'] = cursor
            try:
                response = self.http.get(GAMMA + '/markets/keyset', p)
            except Blocked as e:
                errors.append(str(e)); break
            fetched = time.time()
            if not isinstance(response, dict) or not isinstance(response.get('markets'), list):
                errors.append('invalid_catalog_envelope')
                break
            rows = response['markets']
            for m in catalog_rows(rows, errors):
                markets[str(m['id'])] = {**m, '_fetched_at':utc(fetched), '_source':GAMMA+'/markets/keyset'}
            next_cursor = response.get('next_cursor')
            pages.append({'count':len(rows),'at':utc(fetched),'cursor':cursor,'next_cursor':next_cursor})
            self.store.event(run,'catalog_page',{'page':len(pages),'markets':len(markets)})
            if not next_cursor or not rows:
                complete=True
            if next_cursor and next_cursor == cursor:
                errors.append('cursor_did_not_advance'); break
            cursor = next_cursor
            self.store.put('checkpoint',key,{'started_at':started,'markets':list(markets.values()),'cursor':cursor,'pages':pages,'complete':complete})
            if complete:
                break
        # Explicitly refresh historical review pairs, irrespective of liquidity rank.
        seeds = cfg.get('seed_market_ids',[])
        if seeds:
            try:
                response = self.http.get(GAMMA + '/markets/keyset', {'id':seeds,'closed':'any','limit':100,'version':cfg['versions']})
                for m in catalog_rows(response.get('markets') if isinstance(response,dict) else None, errors):
                    markets[str(m['id'])] = {**m,'_fetched_at':utc(),'_source':GAMMA+'/markets/keyset?id='+str(m['id'])}
            except Blocked as e:
                errors.append('seed_refresh:'+str(e))
        result = {'markets':list(markets.values()),'pages':pages,'filter_key':key,'started_at':utc(started),
                  'finished_at':utc(),'finished_at_epoch':time.time(),'errors':errors,'whole_market_coverage':complete and not errors,
                  'scope':'bounded liquidity-ranked public catalog plus explicit seed IDs', 'requested_max':cfg['max_markets']}
        if not markets:
            raise Blocked('catalog_unavailable:'+str(errors))
        self.store.put('catalog','latest',result)
        # Mark bounded scans complete too; interruptions preserve partial cursor state.
        if not errors or complete or len(markets)>=cfg['max_markets']:
            self.store.put('checkpoint',key,{'complete':True})
        return result

    def refresh(self, market_id):
        r = self.http.get(GAMMA+'/markets/keyset',{'id':market_id,'closed':'any','limit':1,'version':self.cfg['versions']})
        if (not isinstance(r,dict) or not isinstance(r.get('markets'),list)
                or len(r['markets']) != 1 or not isinstance(r['markets'][0],dict)
                or str(r['markets'][0].get('id')) != str(market_id)):
            raise Blocked('market_refresh_missing')
        m = r['markets'][0]
        return {**m,'_fetched_at':utc(),'_source':GAMMA+'/markets/keyset?id='+str(market_id)}

    def books(self, tokens):
        tokens = list(dict.fromkeys(tokens))
        start = time.time()
        result, errors = {}, {}
        # Public POST is read-only and returns a much tighter sampling interval.
        try:
            response = self.http.request(CLOB+'/books',[{'token_id':t} for t in tokens])
            received = time.time()
            if not isinstance(response,list):
                raise Blocked('invalid_books_envelope')
            for b in response:
                if not isinstance(b, dict):
                    raise Blocked('invalid_book_record')
                tid = str(b.get('asset_id',''))
                if tid in tokens:
                    result[tid] = self._book_record(b,start,received,'POST /books')
        except Blocked as e:
            errors['batch'] = str(e)
        missing = [t for t in tokens if t not in result]
        def one(t):
            sent = time.time()
            raw = self.http.get(CLOB+'/book',{'token_id':t})
            return t,self._book_record(raw,sent,time.time(),'GET /book')
        with ThreadPoolExecutor(max_workers=self.cfg['workers']) as pool:
            futures = {pool.submit(one,t):t for t in missing}
            for f in as_completed(futures):
                t = futures[f]
                try:
                    tid, book = f.result(); result[tid] = book
                except Exception as e:
                    errors[t] = str(e)[:250]
        for t in missing:
            if t not in result:
                errors.setdefault(t,'book_missing')
        if self.cfg.get('book_transport','auto')!='rest':
            from .stream import available,snapshots
            if available():
                try:
                    result.update(snapshots(tokens,result,self.cfg,self.store))
                except Blocked as e:
                    errors['stream']=str(e)
            elif self.cfg.get('book_transport')=='websocket':
                errors['stream']='optional_stream_dependency_not_installed; using REST evidence'
        if result:
            self.store.put('connection','last_book_success',{'at':utc(),'tokens':len(result),
                'latest_exchange_at':max((b['raw'].get('timestamp','') for b in result.values()),key=str)})
        return result,errors

    def _book_record(self,raw,sent,received,method):
        if not isinstance(raw, dict):
            raise Blocked('invalid_book_record')
        record={'raw':raw,'sent_at':sent,'received_at':received,'origin':'live','method':method,'source':CLOB}
        record['snapshot_id'] = self.store.evidence('book',record)
        return record
