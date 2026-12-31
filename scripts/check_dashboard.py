"""Isolated headless-Chrome project test; never opens a user's browser profile.
Optional: --url http://127.0.0.1:8765 --screenshots local/ui-check
Without --url, starts an empty local lab and checks live/teaching modes offline.
"""
import argparse
import base64
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

root=Path(__file__).resolve().parent.parent
p=argparse.ArgumentParser();p.add_argument('--url');p.add_argument('--screenshots')
p.add_argument('--chrome-pipe',action='store_true',help='use the isolated POSIX Chrome debugging pipe')
p.add_argument('--deadline-frontier',action='store_true',help='open a real pending deadline candidate')
p.add_argument('--cross-event-frontier',action='store_true',help='open a real pending pair across event IDs')
p.add_argument('--portfolio-frontier',metavar='ARCHIVE_KEY',help='verify theme provenance for a saved deadline candidate')
p.add_argument('--pending-frontier',action='store_true',help='expect a pending, unverified threshold nomination')
p.add_argument('--latest-listing',metavar='MARKET_ID',help='browse a live market from the saved newest-ID sample')
p.add_argument('--workspace-archive',metavar='PRICED_STUDY',help='verify a combined workspace and reopen a priced record by ID')
p.add_argument('--queue-challenges',action='store_true',help='exercise the sealed queue contrast on the combined observer')
p.add_argument('--clause-bridge-case',nargs=3,metavar=('RECORD','A','B'),help='verify an actual cross-event rule lead and its counterexamples')
p.add_argument('--admission-view',action='store_true',help='open the queue from the integrated coverage ledger')
p.add_argument('--pending-cohort',action='store_true',help='check unquoted candidate breakdown against retained queue')
p.add_argument('--slow-response',action='store_true',help='check a retained slow REST attempt against the detail API')
p.add_argument('--observer-features',choices=['current','limited'],help='check the actual observer capabilities and read-only refresh')
p.add_argument('--portable-cost',action='store_true',help='download one local cost receipt and replay it offline')
p.add_argument('--retained-examples',action='store_true',help='open a later retained pair from price paths on an observer')
p.add_argument('--archive-evidence',action='store_true',help='check Dec 25–26 archived clock decisions in a populated read-only observer')
deadline=p.add_mutually_exclusive_group()
deadline.add_argument('--read-deadline-rules',nargs=2,metavar=('A','B'),help='explicit live public rule read, no pricing')
deadline.add_argument('--reopen-deadline',help='read an existing deadline comparison without contacting Gamma')
p.add_argument('--deadline-windows',action='store_true',help='inspect the retained deadline pairs on the fixed observer')
p.add_argument('--wait-history',choices=['mixed','fixture'],help='inspect saved public timeout cases or the separate offline socket fixture')
p.add_argument('--requested-sizes',action='store_true',help='check requested vs feasible size on saved public Workbench studies')
p.add_argument('--heldout-history',action='store_true',help='verify the fixed W1/W2-only Workbench including blocked sizes')
p.add_argument('--repeat-books',action='store_true',help='inspect archived W1 and W2 on combined observer')
p.add_argument('--domain-outcomes',action='store_true',help='inspect fixed domain outcomes with the corresponding catalog')
p.add_argument('--components',action='store_true',help='inspect archived compound conditions on the frozen observer')
p.add_argument('--interval-at',help='with --follow-replay, require a specific retained round and a clock difference')
p.add_argument('--admission-cases',action='store_true',help='verify both pinned Dec 26 saturation snapshots')
p.add_argument('--prerequisite-cases',action='store_true',help='inspect archived prerequisite families on a populated observer')
p.add_argument('--pool-thresholds',action='store_true',help='read retained meteor and Fed rules in both catalogs without requesting new quotes')
p.add_argument('--event-reach',action='store_true',help='verify event-ID coverage and missing model slots on a populated local observer')
p.add_argument('--leg-date',help='trace a retained Taipei date with later first-pair prices into the read-only Workbench')
p.add_argument('--price-paths',action='store_true',help='cross-check populated one-day and four-day event histories on a local observer')
p.add_argument('--review-window',action='store_true',help='check version history on the rolling read-only observer')
p.add_argument('--follow-replay',action='store_true',help='verify archived tick outcomes with the running observer')
p.add_argument('--blocked-clock', action='store_true', help='verify a real blocked quote through the case drawer')
p.add_argument('--request-day',metavar='YYYY-MM-DD',help='check first/revisit cohorts and offline ordering against the archived receipt')
p.add_argument('--quote-timestamps',action='store_true',help='verify real observer book receipts and market timestamps')
p.add_argument('--decision-delay-study',action='store_true',help='compare the historical price timing panel with its JSON receipt')
p.add_argument('--periods',action='store_true',help='verify the fixed daily and weekly equity comparisons')
p.add_argument('--equity',action='store_true',help='inspect retained US equity leads without submitting a study')
p.add_argument('--nomination-pool',nargs=2,metavar=('A','B'),help='inspect two saved legs without submitting a study')
p.add_argument('--frontier-archive',action='store_true',help='verify the actual saved frontier through the coverage and candidate explorers')
p.add_argument('--workbench-deadline',choices=('shared-start','unresolved-start','creation-start','reverse'),
               help='verify a saved Workbench temporal-rule decision')
p.add_argument('--workbench-benchmark',choices=('any','next','reverse'),help='verify the model-selection rule evidence')
p.add_argument('--workbench-rules-only',action='store_true',help='click the rules-only action and assert no pricing evidence')
p.add_argument('--workbench-treasury',choices=('forward','reverse'),help='verify the Treasury observation and witness')
p.add_argument('--workbench-fed',choices=('forward','reverse'),help='verify the Fed rule evidence without pricing')
p.add_argument('--workbench-document',action='store_true',help='verify a saved attachment review without pricing')
p.add_argument('--workbench-clarification-batch',action='store_true',help='verify a shared read and both saved clarification records')
p.add_argument('--workbench-metadata',action='store_true',help='verify recorded Gamma rule reads in the Workbench')
p.add_argument('--workbench-push-study',action='store_true',help='compare captured push evidence and REST in Workbench')
p.add_argument('--workbench-depth',action='store_true',help='verify per-leg live push observations and their history')
p.add_argument('--workbench-sync',action='store_true',help='enable bounded public synchronized retake')
p.add_argument('--workbench-catalog',action='store_true',help='select both supplied markets through the index')
p.add_argument('--market-search',nargs=2,metavar=('A_QUERY','B_QUERY'),help='catalog search terms instead of IDs')
saved=p.add_mutually_exclusive_group()
saved.add_argument('--workbench-saved-clarification',metavar='STUDY',help='reopen current clarification evidence without another quote request')
saved.add_argument('--workbench-saved-creation',metavar='STUDY',help='verify the saved creation boundary is displayed in Eastern time')
saved.add_argument('--workbench-saved-rule-outcome',nargs=2,metavar=('STUDY','OUTCOME'),
                   help='check an archived rule-only result, including blocked rule or clarification reads')
saved.add_argument('--workbench-saved-price',metavar='STUDY',help='verify the saved pricing table without requesting new books')
p.add_argument('--check-saved-comparison',choices=('matched','clarification_gap','component'),help='verify the saved rules-only study without a new market request')
p.add_argument('--check-reprice',nargs=3,metavar=('QUANTITY','SPEND','NET'),help='verify an archived quantity without external reads')
p.add_argument('--workbench-pair',nargs=2,metavar=('A','B'),help='exercise a live local observer with two public market IDs')
args=p.parse_args()
if args.portfolio_frontier and not args.deadline_frontier:
    p.error('--portfolio-frontier requires --deadline-frontier')
if (args.deadline_frontier or args.cross_event_frontier) and not args.frontier_archive:
    p.error('--deadline-frontier requires --frontier-archive')
if args.pending_frontier and not args.frontier_archive:
    p.error('--pending-frontier requires --frontier-archive')
if args.market_search and not args.workbench_catalog:
    p.error('--market-search requires --workbench-catalog')
if args.workbench_benchmark and not args.workbench_pair:
    p.error('--workbench-benchmark requires --workbench-pair')
if (args.workbench_rules_only or args.workbench_treasury) and not args.workbench_pair:
    p.error('the rules-only and Treasury checks require --workbench-pair')
if args.workbench_fed and not args.workbench_pair:
    p.error('--workbench-fed requires --workbench-pair')
if args.workbench_deadline and not args.workbench_pair:
    p.error('--workbench-deadline requires --workbench-pair')
if args.workbench_document and not args.workbench_pair:
    p.error('--workbench-document requires --workbench-pair')
if args.workbench_clarification_batch and not (args.workbench_metadata and args.workbench_rules_only):
    p.error('--workbench-clarification-batch requires --workbench-metadata and --workbench-rules-only')
if args.workbench_metadata and not args.workbench_pair:
    p.error('--workbench-metadata requires --workbench-pair')
if args.workbench_push_study and not args.workbench_pair:
    p.error('--workbench-push-study requires --workbench-pair')
if args.workbench_depth and not args.workbench_sync:
    p.error('--workbench-depth requires --workbench-sync')
if args.check_saved_comparison and not args.workbench_saved_rule_outcome:
    p.error('--check-saved-comparison needs --workbench-saved-rule-outcome')
if args.check_reprice and not args.workbench_saved_price:
    p.error('--check-reprice requires --workbench-saved-price')
if args.workbench_sync and not args.workbench_pair:
    p.error('--workbench-sync requires --workbench-pair')
if args.workbench_catalog and not args.workbench_pair:
    p.error('--workbench-catalog requires --workbench-pair')
if args.nomination_pool and not all(re.fullmatch(r'[1-9][0-9]{0,15}',mid) for mid in args.nomination_pool):
    p.error('two market IDs required')
if args.read_deadline_rules and not all(re.fullmatch(r'[1-9][0-9]{0,15}',mid) for mid in args.read_deadline_rules):
    p.error('two market IDs required')
if args.reopen_deadline and not re.fullmatch(r'[a-f0-9]{32}',args.reopen_deadline):
    p.error('invalid stored study ID')
if (args.periods or args.wait_history or args.requested_sizes or args.equity or args.nomination_pool or args.admission_cases or args.read_deadline_rules or args.reopen_deadline or args.deadline_windows or args.repeat_books or args.heldout_history or args.domain_outcomes or args.components or args.follow_replay or args.queue_challenges or args.admission_view or args.pending_cohort or args.workbench_pair or args.workspace_archive or args.clause_bridge_case or args.decision_delay_study or args.frontier_archive or args.workbench_saved_price or args.workbench_saved_clarification or args.workbench_saved_creation or args.workbench_saved_rule_outcome or args.latest_listing) and not args.url:
    p.error('the live checks require a running --url')
chrome=shutil.which('google-chrome') or shutil.which('chromium') or '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
if not Path(chrome).is_file():
    raise SystemExit('Install Chrome for this optional isolated frontend check.')
import websocket
# Chrome's crash reporter may briefly retain the disposable profile after exit.
with tempfile.TemporaryDirectory(prefix='polyarb-ui-',ignore_cleanup_errors=True) as temporary:
    tmp=Path(temporary);server=None;browser=None;ws=None;errors=[];seq=0
    try:
        url=args.url
        if not url:
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            server=subprocess.Popen([sys.executable,'-m','polyarb','--data-dir',str(tmp/'data'),'serve','--port',str(port)],cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            url=f'http://127.0.0.1:{port}'
        chrome_log=tmp/'chrome-stderr.log'
        if args.chrome_pipe:
            from chrome_pipe import launch
            with chrome_log.open('wb') as output:
                browser,ws=launch(chrome,tmp/'chrome',url,output)
        else:
            with chrome_log.open('wb') as output:
                browser=subprocess.Popen([chrome,'--headless=new','--no-first-run','--no-default-browser-check','--no-proxy-server',
                    '--remote-debugging-port=0','--remote-debugging-address=127.0.0.1','--user-data-dir='+str(tmp/'chrome'),url],stdout=subprocess.DEVNULL,stderr=output)
            active=tmp/'chrome'/'DevToolsActivePort';deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                if active.exists():
                    lines=active.read_text().splitlines()
                    if len(lines)>=2 and lines[0].isdigit():
                        dev_port=lines[0];break
                if browser.poll() is not None:
                    raise RuntimeError('isolated Chrome exited: '+chrome_log.read_text(errors='replace')[-2000:])
                time.sleep(.1)
            else:
                raise RuntimeError('isolated Chrome startup timed out: '+chrome_log.read_text(errors='replace')[-2000:])
            # The port file can appear before Chrome serves the first page.
            local=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            while time.monotonic()<deadline:
                try:
                    with local.open(f'http://127.0.0.1:{dev_port}/json/list',timeout=2) as response:
                        tabs=json.load(response)
                    target=next((t for t in tabs if t['type']=='page' and t.get('webSocketDebuggerUrl')),None)
                    if target:
                        break
                except (OSError,ValueError):
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError('Chrome did not expose a page before the startup deadline')
            ws=websocket.create_connection(target['webSocketDebuggerUrl'],timeout=10,suppress_origin=True,
                                           http_no_proxy=['127.0.0.1','localhost'])
        requests=[]
        def command(method,params=None):
            global seq
            seq+=1;identifier=seq;ws.send(json.dumps({'id':identifier,'method':method,'params':params or {}}))
            while True:
                r=json.loads(ws.recv())
                if r.get('method')=='Runtime.exceptionThrown':errors.append(r['params'])
                if (args.periods or args.wait_history or args.requested_sizes or args.equity or args.nomination_pool or args.admission_cases or args.read_deadline_rules or args.reopen_deadline or args.deadline_windows or args.repeat_books or args.heldout_history or args.domain_outcomes or args.components or args.pool_thresholds or args.prerequisite_cases or args.observer_features or args.portable_cost or args.retained_examples or args.archive_evidence or args.leg_date) and r.get('method')=='Network.requestWillBeSent':
                    requests.append(r['params']['request'])
                if r.get('id')==identifier:
                    if r.get('error'):raise RuntimeError(r['error'])
                    return r.get('result',{})
        def evaluate(code):
            r=command('Runtime.evaluate',{'expression':code,'returnByValue':True,'awaitPromise':True})
            if r.get('exceptionDetails'):raise AssertionError(r['exceptionDetails'])
            return r.get('result',{}).get('value')
        def until(code,checks=100):
            for _ in range(checks):
                if evaluate(code):return
                time.sleep(.1)
            raise AssertionError('UI wait failed: '+code+' '+str(errors)[:600]+
                str(evaluate('({url:location.href, text:document.body?.innerText?.slice(0,240)})')))
        def screenshot(name,full=True):
            if args.screenshots:
                out=Path(args.screenshots);out.mkdir(parents=True,exist_ok=True)
                data=command('Page.captureScreenshot',{'format':'png','captureBeyondViewport':full})['data']
                (out/(name+'.png')).write_bytes(base64.b64decode(data))
        command('Runtime.enable');command('Page.enable')
        command('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1080,'deviceScaleFactor':1,'mobile':False})
        if args.periods or args.wait_history or args.requested_sizes or args.equity or args.nomination_pool or args.observer_features or args.portable_cost or args.retained_examples or args.archive_evidence or args.leg_date:command('Network.enable')
        command('Page.navigate',{'url':url})
        until("typeof state !== 'undefined' && state !== null && !!document.querySelector('#decision :is(h1,h2)')")
        assert evaluate('mode')=='live'
        assert '演示' not in evaluate("document.querySelector('#notice').textContent")
        assert evaluate('tab')=='discovery'
        if args.periods:
            assert evaluate("state.deployment.observer && state.actions.workbench && !state.actions.scan")
            route=args.url.rstrip('/')+'/api/research/candidates?mode=live&source=equity_periods'
            def get_period(suffix=''):
                with urllib.request.urlopen(route+suffix,timeout=15) as response:
                    return json.load(response)
            sample=get_period()
            assert sample['study']['view']=='periods' and sample['total']==len(sample['rows'])==3
            assert sample['study']['periods']['equal']==1 and sample['study']['periods']['overlap']==3
            until("!!document.querySelector('#coverageLedger')",checks=250)
            evaluate("document.querySelector('#coverageLedger').click()")
            until("!!document.querySelector('#equityView')")
            evaluate("document.querySelector('#equityView').click()")
            until("!!document.querySelector('#switchPeriods')")
            evaluate("document.querySelector('#switchPeriods').click()")
            until("document.querySelector('#researchResults [data-kind=day_week]')!==null")
            assert evaluate("Array.from(document.querySelectorAll('#researchResults [data-record]'),el=>el.dataset.record)")==[r['id'] for r in sample['rows']]
            screenshot('periods',False)
            for ticker in ('META','NVDA','MSFT'):
                key=next(r['id'] for r in sample['rows'] if r['ticker']==ticker)
                detail=get_period('&id='+key)
                ids=[detail[k]['id'] for k in 'ab']
                assert detail['analysis']['trading_day_verified'] is None and not detail['analysis']['admission']
                evaluate(f"""document.querySelector('#researchFilters input').value='{ticker}';
                             document.querySelector('#researchFilters').requestSubmit()""")
                until(f"document.querySelector('#researchResults [data-record]')?.dataset.record==='{key}'")
                assert evaluate("document.querySelectorAll('#researchResults [data-record]').length")==1
                evaluate("document.querySelector('#researchResults [data-record]').click()")
                until("!!document.querySelector('#periodEvidence')")
                assert evaluate("Array.from(document.querySelectorAll('#researchResults pre.rule'),e=>e.textContent)")==[detail[k]['description'] for k in 'ab']
                content=evaluate("document.querySelector('#closePair').innerText")
                assert '正向支付 $0' in content and '定价未知' in content and '最后交易日' in content
                assert '非交易日平分' in content and '提前收市' in content
                assert '约 4 天' in content and '仅影响一边的公司行动' in content
                assert ('反向组合支付 $0' in content)==(ticker!='MSFT'),content
                assert ('两个方向均支付 $1' in content)==(ticker=='MSFT')
                assert all(event in content for event in detail['analysis']['events'])
                evaluate("document.querySelector('#periodEvidence').scrollIntoView({block:'center'})")
                screenshot('period-'+ticker,False)
                if ticker!='MSFT':
                    evaluate("document.querySelector('#researchBack').click()")
                    until("!!document.querySelector('#switchPeriods')")
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            evaluate("document.querySelector('#periodEvidence').scrollIntoView({block:'center'})")
            assert evaluate("['#sheet','#periodEvidence','#closePair'].every(s=>{const e=document.querySelector(s);return e.scrollWidth<=e.clientWidth+1})")
            screenshot('period-mobile',False)
            evaluate("document.querySelector('#benchCandidate').click()")
            until("!!document.querySelector('#equityOrigin')")
            assert evaluate("['A','B'].map(k=>document.querySelector('#bench'+k).value)")==ids
            assert requests and not errors and all(r['method']=='GET' for r in requests),errors
            print('PASS three saved cross-event leads, six full rules, equal threshold, counterfactual, mobile, GET-only handoff',ids)
            raise SystemExit(0)
        if args.equity:
            assert evaluate("state.deployment.observer && state.actions.workbench && !state.actions.scan && !state.actions.watch")
            route=args.url.rstrip('/')+'/api/research/candidates?mode=live&source=equity'
            with urllib.request.urlopen(route,timeout=15) as resp:
                sample=json.load(resp)
            study=sample['study']
            assert sample['scope']=='equity' and study['representatives']==sample['total']>0
            until("!!document.querySelector('#coverageLedger')",checks=250)
            evaluate("document.querySelector('#coverageLedger').click()")
            until("!!document.querySelector('#equityView')")
            evaluate("document.querySelector('#equityView').click()")
            until("!!document.querySelector('#equitySummary')")
            assert evaluate("Array.from(document.querySelectorAll('#researchResults [data-record]'),el=>el.dataset.record)")==[r['id'] for r in sample['rows']]
            assert evaluate("Array.from(document.querySelectorAll('.close-counts b'),b=>Number(b.textContent.replaceAll(',','')))")==[study[x] for x in ['markets','eligible','representatives','symbols']]
            evaluate("document.querySelector('#equitySummary summary').click()")
            screenshot('equity-list',False)
            def search(term):
                evaluate("document.querySelector('#researchFilters input').value="+json.dumps(term)+
                         "; document.querySelector('#researchFilters').requestSubmit()")
                until("!!document.querySelector('#equitySummary')")
            search('no-symbol-113905')
            assert evaluate("!document.querySelector('#researchResults [data-record]') && document.querySelector('#researchResults').innerText.includes('没有匹配')")
            row=next((r for r in sample['rows'] if not r['event_seen'] and not r['past']),sample['rows'][0])
            key=row['id']
            with urllib.request.urlopen(route+'&id='+key,timeout=15) as resp:
                item=json.load(resp)
            ids=[item[k]['id'] for k in 'ab']
            assert item['id']==key and item['analysis']['admission'] is False and item['analysis']['priceable'] is None
            search(ids[0])
            assert evaluate("document.querySelector('#researchResults [data-record]').dataset.record")==key
            evaluate("document.querySelector('#researchResults [data-record]').click()")
            until("!!document.querySelector('#closePair')")
            assert evaluate("Array.from(document.querySelectorAll('#researchResults pre.rule'),v=>v.textContent)")==[item[k]['description'] for k in 'ab']
            assert evaluate("Array.from(document.querySelectorAll('#closePair tbody tr'),tr=>Array.from(tr.cells,c=>c.innerText).slice(1))")==[['$1','$1'],['$2','$0']]
            assert evaluate("document.querySelector('#closePair').textContent.includes('定价未知')")
            evaluate("document.querySelector('#closePair summary').click()")
            screenshot('equity-detail',False)
            evaluate("document.querySelector('#researchBack').click()")
            until("!!document.querySelector('#equitySummary')")
            assert evaluate("document.querySelector('#researchFilters input').value")==ids[0]
            evaluate("document.querySelector('#researchResults [data-record]').click()")
            until("!!document.querySelector('#closePair')")
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            evaluate("document.querySelector('#closePair').scrollIntoView({block:'start'})")
            assert evaluate("['#sheet','#closePair','#closePair .pool-grid'].every(sel=>{const el=document.querySelector(sel);return el.scrollWidth<=el.clientWidth+1})")
            screenshot('equity-mobile',False)
            assert evaluate("[...document.querySelectorAll('#closePair .tablewrap,#closePair th,#closePair td')].every(e=>e.scrollWidth<=e.clientWidth+1)"), 'Payment columns require horizontal scrolling'
            assert evaluate("document.querySelector('#closePair tr th:last-child').getBoundingClientRect().right<=document.documentElement.clientWidth")
            evaluate("document.querySelector('#benchCandidate').click()")
            until("!!document.querySelector('#equityOrigin')")
            assert evaluate("['A','B'].map(k=>document.querySelector('#bench'+k).value)")==ids
            assert evaluate("!!document.querySelector('#benchRulesOnly') && !document.querySelector('#benchCompareInfo')?.textContent.includes('已带入冻结提名')")
            screenshot('equity-workbench',False)
            sent=[r for r in requests if '/api/' in r['url']]
            assert len([r for r in sent if '&id='+key in r['url']])==2
            assert all(r['method']=='GET' for r in sent) and not errors,errors
            print('PASS: equity coverage, drilldown, reverse zero, both rules, mobile width, workbench IDs, no writes',
                  study['representatives'],row['ticker'],ids,len(sent))
            raise SystemExit(0)
        if args.nomination_pool:
            assert evaluate("state.deployment.observer && state.actions.workbench && !state.actions.scan && !state.actions.watch")
            first,second=args.nomination_pool
            route=args.url.rstrip('/')+'/api/research/candidates?mode=live&source=frontier'
            with urllib.request.urlopen(route,timeout=15) as response:
                batch=json.load(response)
            assert batch['frontier']['size']==batch['total'] and batch['total']>0
            until("!!document.querySelector('#coverageLedger')",checks=250)
            evaluate("document.querySelector('#coverageLedger').click()")
            until("!!document.querySelector('#frontierPoolView')")
            evaluate("document.querySelector('#frontierPoolView').click()")
            until("!!document.querySelector('#nominationSummary [data-count]')")
            keys=evaluate("Array.from(document.querySelectorAll('#researchResults [data-record]'),b=>b.dataset.record)")
            assert keys==[r['id'] for r in batch['rows']]
            assert evaluate("document.querySelectorAll('#researchResults [data-pool-state]').length")==len(keys)
            summary=evaluate("document.querySelector('#nominationSummary').innerText")
            screenshot('nomination-list',False)
            chips=evaluate("Array.from(document.querySelectorAll('#nominationSummary button[data-count]'),b=>b.dataset.count)")
            assert chips
            for state_code in chips:
                assert re.fullmatch('[a-z]+',state_code)
                button="document.querySelector('#nominationSummary button[data-count="+state_code+"]')"
                evaluate(button+'.click()')
                visible=evaluate("Array.from(document.querySelectorAll('#researchResults tr:not([hidden]) [data-pool-state]'),x=>x.dataset.poolState)")
                assert visible and set(visible)=={state_code}
                assert evaluate(button+".getAttribute('aria-pressed')")=='true'
                assert len(visible)==int(evaluate(button+".querySelector('b').textContent"))
                evaluate(button+'.click()')
                assert evaluate("document.querySelectorAll('#researchResults tr:not([hidden]) [data-pool-state]').length")==len(keys)
            def search(term):
                evaluate("document.querySelector('#researchFilters input').value="+json.dumps(term)+
                         ";document.querySelector('#researchFilters').requestSubmit()")
                until("!!document.querySelector('#researchNext')")
            search('unlikely-no-match-113905')
            assert '没有匹配的记录' in evaluate("document.querySelector('#researchResults').innerText")
            search(first)
            with urllib.request.urlopen(route+'&q='+first,timeout=15) as response:
                filtered=json.load(response)
            match=next(r for r in filtered['rows'] if [l['id'] for l in r['tracking']['legs']]==[first,second])
            key=match['id']
            note=match.get('deadline')
            assert re.fullmatch('[a-f0-9]{64}',key)
            selector=json.dumps(f'[data-record="{key}"]')
            if note:
                assert evaluate(f"document.querySelector({selector}).closest('tr').querySelector('[data-date-note]').dataset.dateNote")==note['state']
            evaluate(f"document.querySelector({selector}).click()")
            until("!!document.querySelector('#poolReload')")
            for reload in (False,True):
                if reload:
                    evaluate("document.querySelector('#poolReload').click()")
                    until("!!document.querySelector('#poolReload')")
                ids=evaluate("Array.from(document.querySelectorAll('#nominationPool [data-leg]'),e=>e.dataset.mid)")
                assert ids==[first,second]
                assert evaluate("document.querySelectorAll('#researchResults details[open] summary').length")==2
                assert '离线探索未请求盘口' in evaluate("document.querySelector('#researchResults').textContent")
                assert '距提名' in evaluate("document.querySelector('#nominationPool').textContent")
                assert '不含研究台和其他实验' in evaluate("document.querySelector('#nominationPool').textContent")
            if note:
                assert evaluate("document.querySelector('#archivedClock').dataset.clockState")==note['state']
                content=evaluate("document.querySelector('#archivedClock').innerText")
                for leg in note['legs']:
                    assert leg['id'] in content
                    for field in ('title_date','catalog_et','group'):
                        if leg[field]:
                            assert leg[field] in content
                if note['state']=='order_conflict':
                    assert '标题与目录的截止顺序相反' in content
                    assert '不得按目录顺序推断蕴含方向' in content
                evaluate("document.querySelector('#archivedClock').scrollIntoView({block:'center'})")
                screenshot('archived-clock',False)
            else:
                assert evaluate("!document.querySelector('#archivedClock')")
            evaluate("document.querySelector('#nominationPool').scrollIntoView({block:'center'})")
            screenshot('nomination-detail',False)
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            evaluate("document.querySelector('#nominationPool').scrollIntoView({block:'start'})")
            assert evaluate("['#sheet','#nominationPool','.pool-grid'].every(sel=>{const n=document.querySelector(sel);return n.scrollWidth<=n.clientWidth+1;})")
            screenshot('nomination-mobile',False)
            if note:
                assert evaluate("document.querySelector('#archivedClock').scrollWidth<=document.querySelector('#archivedClock').clientWidth+1")
                evaluate("document.querySelector('#archivedClock').scrollIntoView({block:'start'})")
                screenshot('archived-clock-mobile',False)
            evaluate("document.querySelector('#benchCandidate').click()")
            until("!!document.querySelector('#benchRulesOnly')")
            assert evaluate("['A','B'].map(s=>document.querySelector('#bench'+s).value)")==ids
            assert '已带入冻结提名' in evaluate("document.querySelector('#benchCompareInfo').textContent")
            assert evaluate("!!document.querySelector('#benchOrderWarning')")==bool(note and note['state']=='order_conflict')
            sent=[r for r in requests if '/api/' in r['url']]
            pinned=[r for r in sent if '&id='+key in r['url'] and '&batch='+batch['frontier']['version'] in r['url']]
            assert len(pinned)>=2 and all(r['method']=='GET' for r in sent)
            assert not errors,errors
            print('PASS: frozen membership, empty result, search, ordered receipts, reload, mobile, Workbench, GET only',ids,len(sent),len(pinned),summary)
            raise SystemExit(0)
        if args.archive_evidence:
            assert args.url and evaluate("state.deployment?.archive_replay===true && state.deployment?.read_only===true")
            evaluate("document.querySelector('#openWorkbench').click()")
            until("!!document.querySelector('#benchHistoryQuery')")
            for mid,other,kind,expected in [
                    ('7298990','7298986','timing_failure',['在请求发出前已过期','43.720','46.463','42.727','0.000']),
                    ('7715957','7715956','price',['28.092','0.426']),
                    ('8029977','8029977','price',['26.436','0.000'])]:
                data=evaluate(f"api('/api/research/workbench?mode=live&archive=1&q={mid}')")
                study,=[row for row in data['rows'] if row['a']==mid and row['b']==other and
                        (row['reason']=='stale_book' if kind=='timing_failure' else row['status']=='no_positive_size')]
                selector=json.dumps(f'[data-study="{study["id"]}"]')
                evaluate(f"""window.beforeLookup=document.querySelector('#benchHistoryQuery');
                    beforeLookup.value='{mid}';document.querySelector('#benchHistorySearch').requestSubmit()""")
                until(f"!beforeLookup.isConnected && !!document.querySelector({selector})")
                evaluate(f"document.querySelector({selector}).click()")
                until(f"""document.querySelector('#benchReceipt')?.dataset.replay==='{kind}' &&
                    document.querySelector('#benchReceipt').textContent.includes('{expected[1]}')""")
                evaluate("document.querySelector('#benchReceipt details').open=true")
                receipt=evaluate("document.querySelector('#benchReceipt').innerText")
                for label in expected+['逐市场','30.000','2.000']:
                    assert label in receipt,(mid,label,receipt)
                assert evaluate("!!document.querySelector('#savedCalculator')")==(kind=='price')
                if mid=='7715957':
                    evaluate("""document.querySelector('#savedQuantity').value='1';
                        document.querySelector('#savedCalculator form').requestSubmit()""")
                    until("document.querySelector('#savedCalculator output').textContent.includes('未满足最低份额')")
                evaluate("document.querySelector('#benchReceipt').scrollIntoView({block:'center'})")
                screenshot('archive-'+mid,False)
                print('Replayed',mid,other,kind,flush=True)
            assert not errors,errors
            assert requests and all(req['method']=='GET' for req in requests)
            print('PASS: archived REST clocks, two price decisions and below-minimum reprice, GET only.',flush=True)
            raise SystemExit(0)
        if args.observer_features:
            assert args.url and evaluate("state.deployment?.observer===true && state.deployment?.read_only===true")
            def check_features():
                found=evaluate("['prerequisites','follow_selection'].map(k=>state.deployment[k]===true)")
                text=evaluate("document.querySelector('#observerCompatibility')?.textContent||''")
                print('Observer flags:',found,'compatibility note:',bool(text),flush=True)
                assert all(found)==(args.observer_features=='current')
                assert bool(text)==(not all(found)),'missing or misleading observer capabilities warning'
                for flag,label in zip(found,['跨事件前置条件','补价选样']):
                    assert (label in text)==(not flag)
                assert evaluate("!document.querySelector('#watch,#scan') && !!document.querySelector('#refreshSource')")
            check_features()
            before=evaluate("state.clientReadAt")
            evaluate("document.querySelector('#refreshSource').click()")
            until(f"!!state.manualReceipt && state.clientReadAt!=={json.dumps(before)}")
            until("!dailyRead && !!state.daily && !state.dailyError",checks=220)
            assert '汇总读取中' not in evaluate("document.querySelector('#sourceReadStatus').textContent")
            check_features()
            screenshot('observer-'+args.observer_features,False)
            evaluate("document.querySelector('#candidateExplorer').click()")
            until("!!document.querySelector('#researchFilters')")
            assert evaluate("!!document.querySelector('option[value=prerequisites]')===(state.deployment.prerequisites===true)")
            assert not errors and requests and all(q['method']=='GET' for q in requests)
            print('PASS: read-only refresh, capabilities, actual candidate source selector, GETs',len(requests))
            raise SystemExit(0)
        if args.portable_cost:
            assert args.url and evaluate("state.deployment.cost_receipts && state.deployment.read_only")
            evaluate("document.querySelector('#followReplay').click()")
            until("!!document.querySelector('#followRound')")
            rounds=evaluate("api('/api/research/follow?mode=live')")['rounds']
            for r in rounds:
                entry=next((e for e in r.get('entries',[]) if e.get('cost',{}).get('receipt_pin')),None)
                if entry:
                    break
            assert entry,'no retained priced upgrade in the current eight rounds'
            index=evaluate(f"""[...document.querySelectorAll('#followRound option')].findIndex(o=>
              o.textContent.startsWith(stamp({json.dumps(r['at'])})))""")
            assert index>=0
            for selector,number in [('#followRound',index),('#followPick',r['entries'].index(entry))]:
                evaluate(f"""document.querySelector('{selector}').value='{number}';
                    document.querySelector('{selector}').dispatchEvent(new Event('change'))""")
            until("!!document.querySelector('#followShares')")
            assert evaluate("document.querySelector('#followWindow').dataset.run")==r['id']
            cost=entry['cost']
            def measure(q):
                evaluate(f"""document.querySelector('#followShares').value={json.dumps(q)};
                    document.querySelector('#followSize').requestSubmit()""")
                until("!document.querySelector('#followShares').disabled")
                return evaluate("document.querySelector('#followAnswer').textContent")
            response=measure(cost['quantity'])
            assert '含费支出 $'+cost['spend'] in response,response
            assert '最低份额' in measure('0.01')
            assert evaluate("!document.querySelector('#followLimits').hidden")
            endpoints={}
            for edge in ('first','last'):
                evaluate(f"document.querySelector('#followLimits [data-bound={edge}]').click()")
                until("!document.querySelector('#followShares').disabled")
                assert '含费支出' in evaluate("document.querySelector('#followAnswer').textContent")
                endpoints[edge]=evaluate("document.querySelector('#followShares').value")
            bounds=evaluate("document.querySelector('#followLimits').innerText")
            assert '少一档' in bounds and '多一档' in bounds
            trial=measure('12')
            assert '12 组' in trial,trial
            evaluate("document.querySelector('#followSize').scrollIntoView({block:'center'})")
            screenshot('cost-study',False)
            with tempfile.TemporaryDirectory() as path:
                command('Page.setDownloadBehavior',{'behavior':'allow','downloadPath':path})
                evaluate("document.querySelector('#saveFollow').click()")
                until("!document.querySelector('#saveFollow').disabled")
                assert evaluate("document.querySelector('#followAnswer').textContent")==trial
                answer=evaluate("document.querySelector('#followDownload').textContent")
                assert '已请求下载' in answer,answer
                expected=Path(path)/f"orbit-cost-{r['id']}-{entry['id']}.json"
                for _ in range(100):
                    if expected.is_file():break
                    time.sleep(.05)
                assert expected.is_file()
                argv=[sys.executable,str(root/'scripts/replay_saved_quote.py'),str(expected),'--shares','12']
                v=json.loads(subprocess.check_output(argv,cwd=path))
                assert v['run']==r['id'] and (v['a'],v['b'])==(entry['a'],entry['b'])
                assert v['spend']==cost['spend'] and v['tick']==cost['tick'] and not v['execution_ready']
                assert all(v['limits'][k]==q and q in bounds for k,q in endpoints.items())
                print('Verified both historical bounds',endpoints,flush=True)
                alt=v['alternative']
                if 'spend' in alt:
                    assert '含费支出 $'+alt['spend'] in trial
                else:
                    assert '含费支出' not in trial and alt['reason'] in ('below_minimum_cash','insufficient_ask_depth','below_minimum_shares','over_budget')
                print('Compared original',v['quantity'],v['spend'],'and 12 shares',alt,'bytes',expected.stat().st_size,flush=True)
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            evaluate("document.querySelector('#followSize').scrollIntoView({block:'center'})")
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
            screenshot('cost-receipt-mobile',False)
            assert not errors and requests and all(req['method']=='GET' for req in requests)
            print('PASS: archived price, minimum, quantity, actual browser download and offline CLI, GET only.')
            raise SystemExit(0)
        if args.retained_examples:
            assert args.url and evaluate("state.deployment.observer && !state.actions.scan")
            until("!!document.querySelector('#priceAttribution')")
            evaluate("document.querySelector('#priceAttribution').click()")
            until("!!document.querySelector('#pathInspect')",checks=240)
            evaluate("document.querySelector('#pathRetention').scrollIntoView({block:'center'})")
            print(evaluate("document.querySelector('#pathRetention').innerText"),flush=True)
            screenshot('retained-overview',False)
            evaluate("document.querySelector('#pathInspect').click()")
            until("!!document.querySelector('[data-inspect]')")
            evaluate("document.querySelector('.pathRow summary').click()")
            pin=evaluate("({...document.querySelector('[data-inspect]').dataset})")
            content=evaluate("document.querySelector('.pathRow').innerText")
            assert f"NO({pin['a']}) + YES({pin['b']})" in content
            evaluate("document.querySelector('.pathRow').scrollIntoView({block:'center'})")
            screenshot('retained-example',False)
            evaluate("document.querySelector('[data-inspect]').click()")
            until("!!document.querySelector('#followOrigin')")
            assert evaluate("document.querySelector('#followWindow').dataset.run")==pin['round']
            assert evaluate("document.querySelector('#followPick').selectedOptions[0].textContent").startswith(
                pin['a']+' → '+pin['b']+' · ')
            assert evaluate("document.querySelectorAll('.follow-strip button').length")==30
            assert evaluate("!!document.querySelector('.follow-cost')")
            assert ('仅同组' in content)==evaluate("document.querySelector('#followOrigin').textContent.includes('仅同组')")
            screenshot('retained-open',False)
            # Negative test, absent reference only. No fake server payload.
            evaluate("openFollow({link:{run:'unavailable'},date:'2026-12-26'})")
            until("!!document.querySelector('#followMissing')")
            assert not evaluate("!!document.querySelector('#followPick')")
            assert not errors and requests and all(req['method']=='GET' for req in requests)
            print('PASS: group → ordered archived pair → matched observation and spend',pin,
                  'absent reference refused, GET only',flush=True)
            raise SystemExit(0)
        if args.leg_date:
            assert args.url and evaluate("state.actions.workbench && !state.actions.scan && !state.actions.watch")
            until("!!document.querySelector('#priceAttribution')")
            evaluate("document.querySelector('#priceAttribution').click()")
            def choose_date(text):
                evaluate(f"document.querySelector('#pathDate').value={json.dumps(text)};"
                         "document.querySelector('#pathDate').dispatchEvent(new Event('change'))")
            choose_date('')
            assert evaluate("document.querySelector('#pathReport').textContent.includes('请选择日期')")
            choose_date(args.leg_date)
            until("!!document.querySelector('#legReview')",checks=180)
            url_path=evaluate("performance.getEntriesByType('resource').filter(x=>x.name.includes('/api/research/price-paths?')).at(-1).name")
            assert url_path.startswith(args.url.rstrip('/')+'/api/research/price-paths?')
            with urllib.request.urlopen(url_path,timeout=18) as response:
                raw=json.load(response)
            leg=raw['leg_history']
            assert leg['state']=='recorded' and leg['through']==args.leg_date
            counts=evaluate("Object.fromEntries(Array.from(document.querySelectorAll('[data-arrival]'),x=>[x.dataset.arrival,Number(x.querySelector('strong').textContent.replaceAll(',',''))]))")
            assert counts==leg['arrival'] and sum(counts.values())==leg['new_groups']
            evaluate("document.querySelector('#legComparison summary').click()")
            table=evaluate("Array.from(document.querySelectorAll('#legComparison tbody tr'),r=>Array.from(r.cells).slice(1).map(x=>Number(x.innerText.replaceAll(',',''))))")
            fields=('requests','priced','day_priced_pairs','day_priced_groups','other_classified_priced')
            assert table==[[leg['comparison'][a][k] for k in fields] for a in ('recorded','recent','explore')],table
            screenshot('leg-replay',False)
            assert counts['later_pair']>0, 'choose a date with later-pair evidence'
            for kind,n in sorted(counts.items(),key=lambda kv:kv[0]=='later_pair'):
                select=json.dumps('[data-arrival="'+kind+'"]')
                if not n:
                    assert evaluate(f"document.querySelector({select}).disabled")
                    continue
                evaluate(f"document.querySelector({select}).click()")
                assert evaluate("document.querySelector('#pathCount').textContent").startswith(f'{n:,} ')
                evaluate("document.querySelector('.pathRow summary').click()")
                first=next(x for x in raw['items'] if leg['arrival_groups'].get(x['group'])==kind)
                w=first['witness']
                visible=evaluate("document.querySelector('.pathRow').innerText")
                assert w['run'] in visible and f"NO({w['a']}) + YES({w['b']})" in visible
            screenshot('leg-example',False)
            evaluate("document.querySelector('[data-path]').click()")
            until("!!document.querySelector('#benchA')")
            assert evaluate("[document.querySelector('#benchA').value,document.querySelector('#benchB').value]")==[w['a'],w['b']]
            assert requests and all(x['method']=='GET' for x in requests)
            assert not errors,errors
            print('PASS: date, all arrival counts, three policies, samples and ordered Workbench handoff, GET only',args.leg_date,counts,table)
            raise SystemExit(0)
        if args.price_paths:
            until("!!document.querySelector('#priceAttribution')")
            evaluate("document.querySelector('#priceAttribution').click()")
            until("!!document.querySelector('#pathCount')",checks=300)
            def filter_path(key,value):
                evaluate(f"document.querySelector('#{key}').value={json.dumps(value)};document.querySelector('#{key}').dispatchEvent(new Event('change'))")
            def check_path(days):
                url_path=evaluate("performance.getEntriesByType('resource').filter(x=>x.name.includes('/api/research/price-paths?')).at(-1).name")
                assert url_path.startswith(args.url.rstrip('/')+'/api/research/price-paths?')
                assert 'days='+str(days) in url_path
                rr=json.loads(urllib.request.urlopen(url_path,timeout=15).read())
                g=rr['groups'];extra=g['only_follow']
                actual=evaluate("Array.from(document.querySelectorAll('#pathTotals strong'),x=>Number(x.innerText.replaceAll(',','')))")
                assert actual==[g['snapshot']+g['earlier'],sum(g.values())-g['never'],extra],(actual,g)
                assert evaluate("document.querySelector('#pathCount').textContent").startswith(str(extra)+' ')
                print('Matched',days,'days',rr['rounds'],g,rr['new'])
                return rr
            rr=check_path(4)
            screenshot('price-paths',False)
            evaluate("document.querySelector('#pathSubjects summary').click()")
            projection=rr['subjects']
            classified=projection['classified']
            days=evaluate("Array.from(document.querySelectorAll('#pathSubjects tbody tr'),r=>Array.from(r.cells).slice(1).map(x=>Number(x.innerText.replaceAll(',',''))))")
            assert sum(r[0] for r in days)==projection['groups']==sum(rr['new'].values())
            assert sum(r[2] for r in days)==len(projection['buckets'])
            assert sum(r[3] for r in days)==projection['groups']-classified
            evaluate("document.querySelector('#pathSubjects').scrollIntoView({block:'start'})")
            screenshot('subject-reach',False)
            print('Subject reach',days,flush=True)
            if any(len(b['groups'])>1 for b in projection['buckets']):
                target=projection['buckets'][0]
                evaluate("document.querySelector('#pathSubjects [data-subject]').click()")
                assert evaluate("document.querySelector('#pathCount').innerText").startswith(str(len(target['groups']))+' ')
                titles=evaluate("Array.from(document.querySelectorAll('.pathRow summary'),x=>x.innerText)")
                assert len(titles)==min(6,len(target['groups']))
                example=next(x for x in rr['items'] if x['group']==target['groups'][0])
                assert example['title'] in titles[0]
                evaluate("document.querySelector('.pathRow summary').click()")
                assert example['witness']['run'] in evaluate("document.querySelector('.pathRow').innerText")
                screenshot('subject-filter',False)
                filter_path('pathSubject','')
                filter_path('pathKind','only_follow' if rr['groups']['only_follow'] else '')
            evaluate("document.querySelector('#pathSubjects summary').click()")
            evaluate("document.querySelector('#pathSectors summary').click()")
            totals=evaluate("Array.from(document.querySelectorAll('#pathSectors tbody tr'),r=>Array.from(r.cells).slice(1).map(x=>Number(x.innerText.replaceAll(',',''))))")
            assert list(map(sum,zip(*totals)))==[rr['requests']-rr['unclassified'],sum(rr['groups'].values()),
                sum(rr['new'].values()),sum(rr['new'].values())-rr['new']['never'],rr['new']['only_follow']]
            evaluate("document.querySelector('#pathSectors').scrollIntoView({block:'start'})")
            screenshot('price-domains',False)
            evaluate("document.querySelector('#pathSectors summary').click()")
            filter_path('pathNew','1')
            assert evaluate("document.querySelector('#pathCount').textContent").startswith(str(rr['new']['only_follow'])+' ')
            if rr['new']['only_follow']>6:
                evaluate("document.querySelector('#pathNext').click()")
                assert '第 2 页' in evaluate("document.querySelector('#pathCount').innerText")
            filter_path('pathNew','')
            filter_path('pathKind','earlier')
            evaluate("document.querySelector('.pathRow summary').click()")
            assert '其后首次有价快照' in evaluate("document.querySelector('.pathRow').innerText")
            evaluate("document.querySelector('.pathRow').scrollIntoView({block:'center'})")
            screenshot('price-earlier',False)
            filter_path('pathDays','1')
            filter_path('pathDays','4')
            filter_path('pathDays','1')
            until("!!document.querySelector('#pathCount')",checks=300)
            day=check_path(1)
            topic=next(x['topic'] for x in day['items'] if x['kind']=='only_follow')
            filter_path('pathTopic',topic)
            match=[x for x in day['items'] if x['kind']=='only_follow' and x['topic']==topic]
            assert evaluate("document.querySelector('#pathCount').textContent").startswith(str(len(match))+' ')
            evaluate("document.querySelector('.pathRow summary').click()")
            w=match[0]['witness']
            assert w['run'] in evaluate("document.querySelector('.pathRow').innerText")
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            evaluate("document.querySelector('#pathScope summary').click()")
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
            evaluate("document.querySelector('#pathTotals').scrollIntoView({block:'center'})")
            screenshot('price-mobile',False)
            evaluate("document.querySelector('[data-path]').click()")
            until("!!document.querySelector('#benchForm')")
            assert evaluate("[document.querySelector('#benchA').value,document.querySelector('#benchB').value]")==[w['a'],w['b']]
            assert not errors,errors
            print('PASS: archived price contribution, timing, filters, rapid window changes, source and ordered transfer')
            raise SystemExit(0)
        if args.slow_response:
            until("!!document.querySelector('#reviewLedger')")
            evaluate("document.querySelector('#reviewLedger').click()")
            until("!!document.querySelector('#reviewFilter')",checks=300)
            evaluate("var f=document.querySelector('#reviewFilter');f.value='delayed';f.dispatchEvent(new Event('change'))")
            assert evaluate("f.value")=='delayed'
            reviews=json.loads(urllib.request.urlopen(args.url.rstrip('/')+'/api/research/reviews?mode=live',timeout=18).read())
            delayed=[row for row in reviews['versions'] if any(t['delay_block'] for t in row['visits'])]
            print('Historical delayed direction versions',len(delayed))
            assert delayed and int(evaluate("document.querySelector('#reviewTotal').textContent.split(' ')[0]"))==len(delayed)
            evaluate("document.querySelector('#reviewList .review-row').click()")
            until("!!document.querySelector('#reviewProof #latencyTrace')")
            path=evaluate("performance.getEntriesByType('resource').filter(x=>x.name.includes('/api/detail?')).at(-1).name")
            assert path.startswith(args.url.rstrip('/')+'/api/detail?') and '&review_key=' in path
            detail=json.loads(urllib.request.urlopen(path,timeout=10).read())
            clocks=detail['timing']
            actual=evaluate("document.querySelector('#quoteOrigin').innerText")
            assert detail['candidate']['quote_error']=='request_latency_exceeded'
            assert clocks['slow_legs'] and '请求耗时超限' in actual
            for k in ('request','latency_limit','exchange','arrival'):
                assert f"{clocks[k]:.3f} 秒" in actual
            assert bool(clocks['stale_before_send'])==('发出前已超龄' in actual)
            evaluate("document.querySelector('#quoteOrigin').scrollIntoView()")
            screenshot('slow-response',False)
            assert not errors,errors
            print('PASS: delayed filter, bound REST clocks and independent stale/skew checks',clocks)
            raise SystemExit(0)
        if args.read_deadline_rules or args.reopen_deadline:
            command('Network.enable')
            if args.read_deadline_rules:
                pair=args.read_deadline_rules
                evaluate("document.querySelector('#candidateExplorer').click()")
                until("!!document.querySelector('#openDeadlines')")
                evaluate("document.querySelector('#openDeadlines').click()")
                until("!!document.querySelector('#deadlineSearch')")
                evaluate(f"var q=document.querySelector('#deadlineSearch');q.value='{pair[0]}';q.oninput()")
                evaluate(f"""document.querySelector('[data-dates="{'-'.join(pair)}"]').click()""")
                assert evaluate("document.querySelectorAll('#deadlineDetail pre.rule').length")==2
                evaluate("document.querySelector('#deadlineBench').click()")
                until("!!document.querySelector('#deadlineBinding')")
                assert evaluate("['A','B'].map(k=>document.querySelector('#bench'+k).value)")==pair
                assert '已带入' in evaluate("document.querySelector('#deadlineBinding').textContent")
                evaluate("document.querySelector('#benchRulesOnly').click()")
                until("!!document.querySelector('#benchOutcome')||!!document.querySelector('#benchStatus')?.dataset.failure",290)
                if evaluate("!!document.querySelector('#benchStatus').dataset.failure"):
                    raise AssertionError(evaluate("document.querySelector('#benchStatus').textContent"))
            else:
                evaluate("document.querySelector('#openWorkbench').click()")
                until("!!document.querySelector('#benchHistoryQuery')")
                evaluate(f"document.querySelector('#benchHistoryQuery').value={json.dumps(args.reopen_deadline)};"
                         "document.querySelector('#benchHistorySearch').requestSubmit()")
                selector=json.dumps(f'[data-study="{args.reopen_deadline}"]')
                until(f"!!document.querySelector({selector}) && document.querySelectorAll('[data-study]').length===1")
                evaluate(f"document.querySelector({selector}).click()")
                until("document.querySelector('#benchResult h3')?.textContent==='历史研究记录'")
                pair=evaluate("['A','B'].map(k=>document.querySelector('#bench'+k).value)")
            until("!!document.querySelector('#benchComparison')?.dataset.state")
            assert evaluate("document.querySelectorAll('#deadlineOriginal pre.rule').length")==2
            assert '本次未请求盘口' in evaluate("document.querySelector('#benchRuleOnlyScope').textContent")
            assert not evaluate("!!document.querySelector('#benchReceipt,#savedCalculator')")
            stage=evaluate("document.querySelector('#benchComparison').dataset.state")
            assert stage in ('matched','missing_current','changed','clarification_gap','unverified_clarifications','unverified_time')
            pin=evaluate("document.querySelector('#benchDeadline').dataset.pin")
            posts=[r for r in requests if r['method']!='GET']
            if args.read_deadline_rules:
                assert len(posts)==1 and posts[0]['url'].endswith('/api/research/workbench')
                data=json.loads(posts[0]['postData'])
                assert data['rules_only'] and not data['synchronize'] and data['deadline_pin']==pin
            else:
                assert requests and not posts
                command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            evaluate("document.querySelector('#deadlineOriginal').open=true;"
                     "document.querySelector('#benchComparison').scrollIntoView({block:'start'})")
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
            assert not errors,errors
            assert evaluate("""document.querySelector('#benchComparison').getBoundingClientRect().top
                        >=document.querySelector('#closeSheet').getBoundingClientRect().bottom"""),'comparison covered by close control'
            if evaluate("!!document.querySelector('.officeQuestions')"):
                assert '不能证明' in evaluate("document.querySelector('#benchDeadline').textContent")
            screenshot(('deadline-read-' if posts else 'deadline-reopen-')+pair[0],False)
            print('PASS: bound deadline comparison',pair,stage,'POST count',len(posts))
            raise SystemExit(0)
        if args.deadline_windows:
            command('Network.enable')
            evaluate("document.querySelector('#candidateExplorer').click()")
            until("!!document.querySelector('#openDeadlines')")
            evaluate("document.querySelector('#openDeadlines').click()")
            until("!!document.querySelector('#deadlineGate')")
            def count():
                return evaluate("document.querySelector('#deadlineCount').innerText")
            def enter(field,value):
                evaluate(f"var f=document.querySelector('#deadline{field}');f.value='{value}';f.dispatchEvent(new Event('input'))")
            def inspect(pair):
                evaluate(f"""document.querySelector('[data-dates="{pair}"]').click()""")
                assert evaluate("document.querySelectorAll('#deadlineDetail pre.rule').length")==2
                return evaluate("document.querySelector('#deadlineDetail').innerText")
            assert '283 对' in count() and '12 个事件编号' in count(),count()
            evaluate("document.querySelector('#eventPriority').click()")
            assert '7 个事件编号' in count(),count()
            evaluate("document.querySelector('#deadlineNext').click()")
            assert evaluate("document.querySelector('#deadlinePage').innerText")=='2 / 24'
            evaluate("document.querySelector('#deadlinePrev').click()")
            evaluate("document.querySelector('#deadlineFresh').click()")
            assert '272 对' in count()
            enter('Search','7560696')
            assert '0 对' in count()
            evaluate("document.querySelector('#deadlineFresh').click()")
            text=inspect('7560696-7560697')
            assert '00.87258Z' in text and '01.515432Z' in text and '支付为 0' in text,text[:330]
            screenshot('deadline-gap',False)
            enter('Search','NDAA')
            enter('Gate','policy_mismatch')
            assert '3 对' in count() and 'fallbackResolutionType' in inspect('7592464-8013995')
            assert not evaluate("!!document.querySelector('#deadlineBench')")
            enter('Gate','screen')
            evaluate("document.querySelector('#deadlineSearch').scrollIntoView({block:'center'})")
            screenshot('deadline-search',False)
            assert '反向假设检验' in inspect('8013996-8013995')
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            evaluate("document.querySelector('#deadlineDetail').scrollIntoView({block:'start'})")
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
            screenshot('deadline-mobile',False)
            evaluate("document.querySelector('#deadlineBench').click()")
            until("!!document.querySelector('#benchRulesOnly')")
            assert evaluate("['A','B'].map(k=>document.querySelector('#bench'+k).value)")==['8013996','8013995']
            assert requests and all(r['method']=='GET' for r in requests) and not errors,errors
            assert '已带入' in evaluate("document.querySelector('#deadlineBinding').textContent")
            evaluate("var a=document.querySelector('#benchA');a.value='9';a.oninput()")
            assert '已变更' in evaluate("document.querySelector('#deadlineBinding').textContent")
            print('PASS: 7 vs 12 IDs, paging, archived-ID filter, gap, differing fallback, mobile, NDAA review handoff. GET only.')
            raise SystemExit(0)
        if args.wait_history:
            assert evaluate("state.deployment.observer && state.actions.workbench && !state.actions.scan")
            evaluate("document.querySelector('#openWorkbench').click()")
            until("!!document.querySelector('#benchHistoryQuery')")
            if args.wait_history=='mixed':
                evaluate("""window.oldSearch=document.querySelector('#benchHistoryQuery');
                         oldSearch.value='7298990';document.querySelector('#benchHistorySearch').requestSubmit()""")
                until("document.querySelector('#benchHistoryQuery')!==oldSearch && document.querySelectorAll('[data-study]').length===3")
                checks=[('summary_only',['仅有逐腿汇总','3 帧','收到时已过旧 1 次','与首取时间戳相同','收到时年龄 49.215 秒','比首取晚 9.597 秒','收到时年龄 0.352 秒']),
                        ('unknown',['逐腿情况未知','1 帧','未保留逐帧证据'])]
            else:
                until("document.querySelectorAll('[data-study]').length===1")
                checks=[('replayed',['按留存帧复算','心跳 1 帧','深度更新 2 帧','收到时已过旧 1 次'])]
            evaluate("document.querySelector('#benchRepeats summary').click()")
            until("!!document.querySelector('#waitFilter')")
            expected=(14,13,1,0,1,12) if args.wait_history=='mixed' else (1,1,0,1,0,0)
            coverage=evaluate("document.querySelector('#waitHistory').textContent")
            breakdown=evaluate("document.querySelector('#waitBreakdown').innerText")
            assert breakdown==f'可逐帧复算 {expected[3]} 次 · 仅有逐腿汇总 {expected[4]} 次 · 逐腿未知 {expected[5]} 次'
            for label,count in zip(['时效拒绝 ','等待超时 ','其他或未记录 ','可逐帧复算 · ','仅有逐腿汇总 · ','逐腿未知 · '],expected,strict=True):
                assert label+str(count) in coverage,coverage
            if args.wait_history=='mixed':
                evaluate("document.querySelector('#waitHistory').scrollIntoView({block:'center'})")
                screenshot('wait-coverage',False)
            for i,(kind,phrases) in enumerate(checks):
                if i==0:
                    evaluate(f"var sel=document.querySelector('#waitFilter');sel.value='{kind}';sel.onchange()")
                    assert evaluate("document.querySelectorAll('#waitStudy option').length")==1
                    evaluate("document.querySelector('#openWait').click()")
                else:
                    evaluate(f"document.querySelectorAll('[data-study]')[{i}].click()")
                until("document.querySelector('#benchReceipt')?.dataset.replay==='timing_failure'")
                until(f"document.querySelector('#benchWait')?.dataset.state==='{kind}'")
                panel=evaluate("document.querySelector('#benchWait').innerText")
                assert all(s in panel for s in phrases),panel
                assert '无法判断交易所是否有更新' in panel and '8 秒内' not in panel
                assert not evaluate("!!document.querySelector('#savedCalculator')")
                assert evaluate("document.querySelectorAll('#benchWait dt').length")== (0 if kind=='unknown' else 2)
                if kind!='replayed':
                    assert '订阅后时长未知' in panel and '深度更新 0 帧' not in panel
                if kind=='summary_only':
                    evaluate("document.querySelectorAll('#benchWait details')[1].open=true")
                    assert '时间前进 2 次' in evaluate("document.querySelector('#benchWait').innerText")
                    evaluate("document.querySelectorAll('#benchWait details')[1].open=false")
                if kind=='replayed':
                    assert '合成测试' in panel
                evaluate("document.querySelector('#benchWait').scrollIntoView({block:'center'})")
                screenshot('wait-'+kind,False)
                command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
                evaluate("document.querySelector('#benchWait').scrollIntoView({block:'center'})")
                assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
                screenshot('wait-mobile-'+kind,False)
                command('Emulation.clearDeviceMetricsOverride')
            assert requests and all(r['method']=='GET' for r in requests) and not errors,errors
            assert sum('repeats=1&revision=' in r['url'] for r in requests)==1
            print('PASS: bound selection, GET only, mobile, no calculator, verified REST rejection, wait evidence',args.wait_history)
            raise SystemExit(0)
        if args.requested_sizes:
            assert evaluate("state.deployment.observer && state.actions.workbench && !state.actions.scan")
            evaluate("document.querySelector('#openWorkbench').click()")
            until("!!document.querySelector('#benchHistoryQuery')")
            evaluate("document.querySelector('#pricedOnly').click()")
            until("document.querySelector('#pricedOnly')?.getAttribute('aria-pressed')==='true'")
            for mid,leg,missing,amount,below,spend,net in [
                    ('7715957','B','2.36','22.73','22.72','24.3211','-1.72475'),
                    ('8029977','A','1.44','15.64','15.63','18.1425','-2.60070')]:
                evaluate(f"""window.previousQuery=document.querySelector('#benchHistoryQuery');
                         previousQuery.value='{mid}';document.querySelector('#benchHistorySearch').requestSubmit()""")
                until("document.querySelector('#benchHistoryQuery')!==window.previousQuery && document.querySelectorAll('[data-study]').length===1")
                listed=evaluate("document.querySelector('#benchHistory').innerText")
                assert '12 份未通过' in listed and '仅其他规模' in listed,listed
                evaluate("document.querySelector('[data-study]').click()")
                until("!!document.querySelector('#savedCalculator')")
                assert evaluate("document.querySelector('#benchA').value")==mid
                assert evaluate("document.querySelector('#savedQuantity').value")=='12'
                summary=evaluate("document.querySelector('#requestSummary').innerText")
                assert '12 份未通过' in summary and leg in summary and missing in summary and amount in summary,summary
                assert evaluate("document.querySelector('#requestSummary').dataset.size")=='other_only'
                evaluate("document.querySelector('#requestSummary').scrollIntoView({block:'center'})")
                screenshot('requested-'+mid,False)
                evaluate(f"document.querySelector('#savedQuantity').value='{below}';document.querySelector('#savedCalculator form').requestSubmit()")
                until("!document.querySelector('#savedQuantity').disabled")
                low=evaluate("document.querySelector('#savedCalculator output').innerText")
                assert '未满足最低订单金额' in low and '还差' in low and '净下界' not in low,low
                evaluate("document.querySelector('#minimumTrial').click()")
                until("!document.querySelector('#savedQuantity').disabled")
                result=evaluate("document.querySelector('#savedCalculator output').innerText")
                assert '条件净下界 '+net in result and '含费成本 '+spend in result,result
                assert evaluate("document.querySelector('#benchQuantity').value")=='12'
                evaluate("document.querySelector('#savedCalculator details summary').click()")
                evaluate("document.querySelector('#savedCalculator').scrollIntoView({block:'center'})")
                screenshot('boundary-'+mid,False)
                command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
                evaluate("document.querySelector('#requestSummary').scrollIntoView({block:'start'})")
                screenshot('request-mobile-'+mid,False)
                assert evaluate("""(()=>{const date=document.querySelector('#benchResult .sectionhead small').getBoundingClientRect();
                    const close=document.querySelector('#closeSheet').getBoundingClientRect();
                    return date.right<=close.left-3 || date.bottom<=close.top || date.top>=close.bottom})()"""),'timestamp behind close button'
                assert evaluate(f"document.querySelector('#requestSummary').innerText.includes('{mid}')")
                assert evaluate("document.querySelector('#requestSummary').innerText.includes('同合约基准')")==(mid=='8029977')
                assert evaluate("['#sheet','#requestSummary','#savedCalculator'].every(s=>{let el=document.querySelector(s);return el.scrollWidth<=el.clientWidth+1})")
                command('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1080,'deviceScaleFactor':1,'mobile':False})
                evaluate("document.querySelector('#originalTrial').click()")
                until("!document.querySelector('#savedQuantity').disabled")
                reset=evaluate("document.querySelector('#savedCalculator output').innerText")
                assert missing in reset and '净下界' not in reset,reset
            assert not errors and requests and all(r['method']=='GET' for r in requests)
            assert sum('reprice=' in r['url'] for r in requests)==6
            print('PASS: two original 12-share failures, both legs, minimum on each side, exact fees, return to original, mobile, GET only')
            raise SystemExit(0)
        if args.repeat_books or args.heldout_history:
            command('Network.enable')
            evaluate("document.querySelector('#openWorkbench').click()")
            until("!!document.querySelector('#benchHistoryQuery')")
            if args.heldout_history:
                assert evaluate("document.querySelector('#benchHistoryCount').textContent")=='15 条记录', 'Expected 15 archived records'
                for src,count in [('w1',9),('w2',6)]:
                    assert evaluate(f"[...document.querySelectorAll('#benchHistory p')].filter(e=>e.innerText.includes('归档 {src}')).length")==count
                evaluate("document.querySelector('#benchHistoryCount').scrollIntoView({block:'start'})")
                screenshot('heldout-list',False)
                evaluate("document.querySelector('#pricedOnly').click()")
                until("document.querySelector('#benchHistoryCount').textContent==='3 条记录'")
                assert evaluate("document.querySelectorAll('[data-study]').length")==3
            evaluate("document.querySelector('#benchRepeats summary').click()")
            until("!!document.querySelector('#repeatKind')")
            assert evaluate("document.querySelectorAll('#repeatPair option').length")==9
            summary=evaluate("document.querySelector('#repeatMovement').innerText")
            assert '18 次' in summary and '13 次' in summary and '5 次' in summary,summary
            if args.heldout_history:
                assert evaluate("!document.querySelector('#repeatOmitted')")
            else:
                assert '缺可复算盘口 1' in evaluate("document.querySelector('#repeatOmitted').innerText")
            def select_repeat(kind,count,pair):
                evaluate(f"var k=document.querySelector('#repeatKind');k.value='{kind}';k.onchange()")
                assert evaluate("document.querySelectorAll('#repeatPair option').length")==count
                evaluate(f"""var p=document.querySelector('#repeatPair');
                        p.value=p.querySelector('[data-pair="{pair}"]').value;p.onchange()""")
                return evaluate("document.querySelector('#repeatDetail').innerText")
            gain=select_repeat('gain',2,'7590471-7590470')
            assert '仅其他规模可定价' in gain and '未达到单腿最低金额' in gain
            detail=select_repeat('neither',5,'7298990-7298986')
            assert 'A 否 较早' in detail and 'B 是 较早' in detail and detail.count('卖盘未变')==2,detail
            evaluate("document.querySelector('#benchRepeats').scrollIntoView({block:'start'})")
            screenshot('repeat-books',False)
            def original(which,state,a,b):
                evaluate(f"""document.querySelector('[data-visit="{which}"]').click()""")
                until(f"document.querySelector('#benchReceipt')?.dataset.replay==='{state}'")
                assert evaluate("['A','B'].map(k=>document.querySelector('#bench'+k).value)")==[a,b]
            def trial(q,expected):
                evaluate(f"document.querySelector('#savedQuantity').value='{q}';document.querySelector('#savedCalculator form').requestSubmit()")
                until("!document.querySelector('#savedQuantity').disabled")
                actual=evaluate("document.querySelector('#savedCalculator output').innerText")
                assert expected in actual,(q,actual)
                return actual
            if args.heldout_history:
                select_repeat('gain',2,'7590471-7590470')
                original('after','price','7590471','7590470')
                for size in ('12','15.62'):
                    trial(size,'未满足最低订单金额')
                assert '条件净下界 -2.91155' in trial('15.63','含费成本 18.4434')
                evaluate("document.querySelector('#savedCalculator details summary').click()")
                evaluate("document.querySelector('#savedCalculator').scrollIntoView({block:'center'})")
                screenshot('heldout-minimum',False)
                select_repeat('neither',5,'7298990-7298986')
            original('before','timing_failure','7298990','7298986')
            gain=select_repeat('gain',2,'7401646-7401645')
            assert '指定份额可定价' in gain and '净下界' in gain and '6.20' in gain,gain
            original('after','price','7401646','7401645')
            assert evaluate("!!document.querySelector('#savedCalculator')")
            if args.heldout_history:
                assert '条件净下界 -6.2000' in trial('12','含费成本 18.1200')
                evaluate("document.querySelector('#savedCalculator').scrollIntoView({block:'center'})")
                screenshot('heldout-original',False)
            screenshot('repeat-priced',False)
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            evaluate("document.querySelector('#repeatDetail').scrollIntoView({block:'start'})")
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
            assert evaluate("document.querySelector('#repeatKind').getBoundingClientRect().top>"
                            "document.querySelector('#closeSheet').getBoundingClientRect().bottom")
            screenshot('repeat-mobile',False)
            assert requests and all(r['method']=='GET' for r in requests) and not errors,errors
            assert len([r for r in requests if 'repeats=1&revision=' in r['url']])==(3 if args.heldout_history else 2)
            if args.heldout_history:
                assert len([r for r in requests if 'reprice=' in r['url']])==4
            print('PASS: adjacent comparisons, size constraints, lag switch, mobile, GET only',
                  'original receipts',3 if args.heldout_history else 2,summary)
            raise SystemExit(0)
        if args.domain_outcomes:
            command('Network.enable')
            evaluate("document.querySelector('#openDomainStudy').click()")
            until("!!document.querySelector('#domainArm')")
            summary=evaluate("document.querySelector('#domainStudy').innerText")
            assert '535' in summary and '466' in summary and '可定价数量未知' in summary
            assert evaluate("document.querySelectorAll('[data-domain]').length")==18
            evaluate("document.querySelector('#domainTags summary').click()")
            assert evaluate("document.querySelectorAll('#domainTags tbody tr').length")==6
            assert '157' in evaluate("document.querySelector('#domainTags').innerText")
            screenshot('domain-sample',False)
            def filter_domain(arm,topic,count):
                for key,value in [('Arm',arm),('Topic',topic)]:
                    evaluate(f"var selector=document.querySelector('#domain{key}');"
                             f"selector.value='{value}';selector.dispatchEvent(new Event('change'))")
                assert evaluate("document.querySelectorAll('[data-domain]').length")==count
                assert not evaluate("!!document.querySelector('#domainBench')")
            filter_domain('both','',6)
            filter_domain('lost','economy',4)
            evaluate("document.querySelector('[data-domain]').click()")
            assert '命中此前已见的国债曲线' in evaluate("document.querySelector('#domainDetail').innerText")
            filter_domain('new','economy',0)
            assert '没有对应方向' in evaluate("document.querySelector('#domainList').innerText")
            filter_domain('new','',6)
            filter_domain('new','politics',1)
            evaluate("document.querySelector('[data-domain=\"8013996\"]').click()")
            assert evaluate("document.querySelectorAll('#domainDetail pre.rule').length")==2
            assert '8013995' in evaluate("document.querySelector('#domainDetail').innerText")
            assert evaluate("document.querySelector('[data-domain]').innerText.includes('B · FY2027')")
            screenshot('domain-laws',False)
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            evaluate("document.querySelector('#domainDetail').scrollIntoView({block:'start'})")
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
            screenshot('domain-mobile',False)
            evaluate("document.querySelector('#domainBench').click()")
            until("!!document.querySelector('#benchRulesOnly')")
            assert evaluate("['A','B'].map(k=>document.querySelector('#bench'+k).value)")==['8013996','8013995']
            assert requests and all(r['method']=='GET' for r in requests) and not errors,errors
            print('PASS: frozen six-tag losses, 18 ordered rule pairs, 6/6/6 overlaps, filtering and NDAA handoff, GET only.')
            raise SystemExit(0)
        if args.components:
            command('Network.enable')
            evaluate("document.querySelector('#marketExplorer').click()")
            until("!!document.querySelector('#researchFilters')")
            evaluate("var cf=document.querySelector('#researchFilters');cf.elements.feed.value='components';"
                     "cf.elements.feed.dispatchEvent(new Event('change'))")
            def select_parent(mid):
                until("!!document.querySelector('#componentsScope')",checks=200)
                assert evaluate("document.querySelectorAll('#researchResults [data-record]').length")==3
                evaluate(f"""document.querySelector('[data-record="{mid}"]').click()""")
                until("!!document.querySelector('#componentStudy')",checks=200)
            def select_clause(idx):
                evaluate(f"var cc=document.querySelector('#componentClause');cc.value='{idx}';cc.dispatchEvent(new Event('change'))")
            def check_risk(warning):
                note=evaluate("document.querySelector('#componentFinding').innerText")
                assert warning in note,note
                assert '$0' in evaluate("document.querySelector('#componentFinding .componentRisk td:last-child').innerText")
                assert not evaluate("!!document.querySelector('#componentTransfer')")
            def capture(name):
                evaluate("document.querySelector('#componentStudy').scrollIntoView({block:'start'})")
                assert evaluate("document.documentElement.scrollWidth<=window.innerWidth")
                screenshot(name,False)
            select_parent('1346522')
            assert '未找到' in evaluate("document.querySelector('#componentStudy').innerText")
            evaluate("document.querySelector('#researchBack').click()")
            select_parent('1060714')
            select_clause(10)
            check_risk('USGS')
            assert 'NO(A) + NO(B)' in evaluate("document.querySelector('#componentFinding').innerText")
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            capture('component-veto')
            command('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1080,'deviceScaleFactor':1,'mobile':False})
            select_clause(9)
            evaluate("var cp=document.querySelector('#componentPeer');"
                     "cp.value=Array.from(cp.options).find(o=>o.textContent.includes('8014135')).value;"
                     "cp.dispatchEvent(new Event('change'))")
            check_risk('有反例')
            evaluate("document.querySelector('#researchBack').click()")
            select_parent('694027')
            check_risk('十个日历日')
            evaluate("document.querySelector('#componentSources summary').click()")
            assert evaluate("document.querySelector('#componentSources code').innerText")=='eb24b5a59331a33a39f6205793385e9a3673e2565950f378e71b8f50c6304956'
            evaluate("document.querySelector('#componentSources summary').click()")
            assert evaluate("document.querySelector('#componentSources a').href").endswith('Peace+Parlay.pdf')
            capture('component-ceasefire')
            for index,mid in [(2,'665224'),(1,'665353')]:
                select_clause(index)
                assert mid in evaluate("document.querySelector('#componentPeer option:checked').textContent")
                evaluate("document.querySelector('#componentCompare summary').click()")
                assert evaluate("document.querySelectorAll('#componentCompare pre.rule').length")==2
                evaluate("document.querySelector('#componentCompare summary').click()")
            evaluate("document.querySelector('#researchBack').click()")
            until("!!document.querySelector('#componentsScope')",checks=200)
            evaluate("cf.elements.q.value='665353';cf.requestSubmit()")
            until("document.querySelectorAll('#researchResults [data-record]').length===1",checks=200)
            evaluate("document.querySelector('#researchResults [data-record]').click()")
            until("!!document.querySelector('#componentTransfer')",checks=200)
            assert evaluate("document.querySelector('#componentClause').value")=='1'
            capture('component-pledge')
            evaluate("document.querySelector('#componentTransfer').click()")
            until("!!document.querySelector('#benchRulesOnly')")
            assert not evaluate("!!document.querySelector('#benchCompareInfo')")
            assert evaluate("['A','B'].map(k=>document.querySelector('#bench'+k).value)")==['694027','665353']
            assert evaluate("['A','B'].every(k=>!!document.querySelector('#benchName'+k).textContent)")
            assert requests and all(r['method']=='GET' for r in requests)
            assert not errors,errors
            print('PASS: archived all/veto, unmatched parent, both zero worlds, document, deadlines, Workbench handoff;',len(requests),'GETs.')
            # Two synthetic failures in the disposable tab. No live submission.
            evaluate("""window.originalFetch=window.fetch;window.stubCalls=0;
              window.fetch=(p,o)=>o?.method==='POST'
                ? Promise.resolve(new Response(JSON.stringify({error:++window.stubCalls===1
                    ? 'workbench_request_cooldown':'workbench_request_in_progress'}),
                    {status:window.stubCalls===1?429:409}))
                : window.originalFetch(p,o)""")
            for status,warning in [('429','间隔至少 5 秒'),('409','仍在执行')]:
                evaluate("document.querySelector('#benchRulesOnly').click()")
                until(f"document.querySelector('#benchStatus').dataset.failure==='{status}'")
                msg=evaluate("document.querySelector('#benchStatus').innerText")
                assert warning in msg and 'HTTP '+status in msg and '已保存' not in msg
                assert evaluate("!document.querySelector('#benchRulesOnly').disabled && !document.querySelector('#benchOutcome')")
            evaluate("window.fetch=window.originalFetch;true")
            assert evaluate('window.stubCalls')==2 and all(r['method']=='GET' for r in requests)
            assert not errors,errors
            print('PASS: synthetic 429 and 409 remain distinct, controls recover, no automatic retries.')
            raise SystemExit(0)
        if args.admission_cases:
            command('Network.enable')
            evaluate("document.querySelector('#candidateExplorer').click()")
            until("!!document.querySelector('#researchFilters')")
            evaluate("var f=document.querySelector('#researchFilters'), rs=document.querySelector('#researchResults');"
                     "f.elements.source.value='admission';f.elements.source.dispatchEvent(new Event('change'))")
            until("!!rs.querySelector('#admissionScope')")
            assert evaluate("rs.innerText.replace(/,/g,'').includes('10291') && rs.querySelectorAll('[data-case]').length===4")
            evaluate("rs.querySelector('[data-audit=fresh]').click()")
            until("rs.querySelectorAll('[data-record]').length===3")
            assert evaluate("Array.from(rs.querySelectorAll('[data-record]')).every(el=>el.innerText.includes('Anthropic'))")
            assert evaluate("rs.querySelector('#admissionEarlier').innerText.includes('3 条涉及早期实验')")
            evaluate("rs.querySelector('[data-record]').click()")
            until("!!rs.querySelector('#admissionNote')")
            assert evaluate("rs.querySelector('#admissionNote').innerText.includes('H4')")
            evaluate("rs.querySelector('#researchBack').click()")
            until("!!rs.querySelector('#admissionEarlier')")
            evaluate("rs.querySelector('[data-audit=focus]').click()")
            until("rs.querySelectorAll('[data-record]').length===20")
            evaluate("rs.querySelector('#researchNext').click()")
            until("rs.querySelectorAll('[data-record]').length===7")
            evaluate("f.elements.q.value='7928698';f.requestSubmit()")
            until("rs.querySelectorAll('[data-record]').length===1")
            evaluate("rs.querySelector('#auditCases').open=true;f.scrollIntoView({block:'start'})")
            screenshot('admission-search',False)
            evaluate("rs.querySelector('[data-record]').click()")
            until("!!rs.querySelector('#admissionNote')")
            for label in ('航运','地震','立法','外汇'):
                if label!='航运':
                    evaluate("rs.querySelector('#researchBack').click()")
                    until("!!rs.querySelector('#auditCases')")
                    evaluate("rs.querySelector('#auditCases').open=true;Array.from(rs.querySelectorAll('[data-case]'))"
                             ".find(x=>x.innerText.includes("+json.dumps(label)+")).click()")
                    until("!!rs.querySelector('#admissionNote')")
                assert evaluate("rs.querySelectorAll('pre.rule').length===4 && rs.querySelectorAll('#admissionNote pre.rule').length===1 && "
                                "Array.from(rs.querySelectorAll('details[open] pre.rule')).filter(x=>x.textContent.length>800).length===2")
                assert evaluate("rs.querySelector('#clauseTriage').innerText.split('支付 0 美元').length===3")
                evaluate("rs.querySelector('#admissionNote').scrollIntoView({block:'start'})")
                if label=='航运':
                    screenshot('admission-shipping',False)
                    command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
                    until("rs.scrollWidth<=rs.clientWidth+1")
                    screenshot('admission-mobile',False)
                    command('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1080,'deviceScaleFactor':1,'mobile':False})
            evaluate("rs.querySelector('#benchCandidate').click()")
            until("!!document.querySelector('#benchA')")
            assert evaluate("['A','B'].map(k=>document.querySelector('#bench'+k).value)")==['1343087','7994996']
            assert requests and all(r['method']=='GET' for r in requests)
            assert not errors,errors
            print('PASS: two actual saturated snapshots, pagination, search, four pinned readings, mobile, ordered handoff;',len(requests),'GETs.')
            raise SystemExit(0)
        if args.prerequisite_cases:
            command('Network.enable')
            evaluate("document.querySelector('#candidateExplorer').click()")
            until("!!document.querySelector('#researchFilters')")
            evaluate("var f=document.querySelector('#researchFilters');f.elements.source.value='prerequisites';"
                     "f.elements.source.dispatchEvent(new Event('change'))")
            until("!!document.querySelector('#prerequisiteScope')")
            assert evaluate("document.querySelectorAll('#researchResults [data-record]').length")>=5
            for a,b,warning in [('656313','656312','30 个日历日'),('4175460','4175430','赛制'),('1278991','6428204','创建后的发行')]:
                evaluate("f.elements.q.value="+json.dumps(a)+";f.requestSubmit()")
                until("document.querySelectorAll('#researchResults [data-record]').length===1")
                evaluate("document.querySelector('#researchResults [data-record]').click()")
                until("!!document.querySelector('#prerequisiteNote')")
                note=evaluate("document.querySelector('#prerequisiteNote').innerText")
                assert warning in note and '未请求行情' in note
                assert evaluate("document.querySelectorAll('#researchResults pre.rule').length===3")
                evaluate("document.querySelector('#prerequisiteNote').scrollIntoView({block:'center'})")
                screenshot('prerequisite-'+a,False)
                if a=='1278991':
                    assert '同批常规检索未返回' in note
                    evaluate("document.querySelector('#benchCandidate').click()")
                    until("!!document.querySelector('#benchCompareInfo')")
                    assert evaluate("['A','B'].map(k=>document.querySelector('#bench'+k).value)")==[a,b]
                else:
                    evaluate("document.querySelector('#researchBack').click()")
                    until("!!document.querySelector('#prerequisiteScope')")
            assert requests and all(r['method']=='GET' for r in requests)
            assert not errors,errors
            print('PASS: real archived IPO, playoffs and token leads, caveats, originals, ordered Workbench handoff;',len(requests),'GETs.')
            raise SystemExit(0)
        if args.pool_thresholds:
            command('Network.enable')
            def search(term):
                evaluate("document.querySelector('#marketExplorer').click()")
                until("!!document.querySelector('#researchFilters')")
                evaluate("var mf=document.querySelector('#researchFilters');mf.elements.q.value="+json.dumps(term)+";mf.requestSubmit()")
                until("!!document.querySelector('#searchPool')")
            search('meteor strike')
            count="document.querySelectorAll('#researchResults [data-record]').length"
            print('Independent index meteor matches', evaluate(count))
            evaluate("document.querySelector('#searchPool').click()")
            until("!!document.querySelector('#poolRead')",checks=200)
            assert evaluate("mf.elements.category.disabled && mf.elements.status.disabled")
            assert evaluate(count)>=4
            print('Rolling pool meteor matches', evaluate(count))
            screenshot('pool-search',False)
            evaluate("document.querySelector('[data-record=\"1073747\"]').click()")
            until("!!document.querySelector('#comparePeer')",checks=200)
            assert evaluate("!!performance.getEntriesByType('resource').find(x=>x.name.includes('feed=pool')&&x.name.includes('&id=1073747&version='))")
            def choose(prefix):
                evaluate("var cmp=document.querySelector('#comparePeer');"
                         "cmp.selectedIndex=Array.from(cmp.options).findIndex(o=>o.textContent.startsWith("+json.dumps(prefix)+"));"
                         "cmp.dispatchEvent(new Event('change'))")
                assert evaluate("document.querySelector('#boundaryCase tbody tr:nth-child(2) td:last-child').innerText")=='$0'
            choose('1 megaton')
            assert evaluate("document.querySelector('#boundaryCase b').innerText.includes('1000 kt → 低门槛 B 5 kt')")
            evaluate("document.querySelector('#ruleBoundaries').scrollIntoView()")
            assert evaluate("document.querySelector('#versionTrace').innerText.includes('正向 · ')")
            screenshot('meteor-witness',False)
            evaluate("document.querySelector('#boundaryCase summary').click()")
            assert evaluate("document.querySelector('#boundaryCase pre').innerText.includes('1 megaton (1000 kilotons)')")
            evaluate("document.querySelector('#inspectBoundary').click()")
            assert evaluate("[document.querySelector('#benchA').value,document.querySelector('#benchB').value]")==['1088912','1073747']
            until("!!document.querySelector('#benchHistory').textContent")
            screenshot('meteor-workbench',False)
            evaluate("document.querySelector('#sheet').close()")
            search('7773988')
            evaluate("document.querySelector('[data-record=\"7773988\"]').click()")
            until("!!document.querySelector('#comparePeer')")
            choose("Will the Fed's upper bound reach 5.25%")
            assert evaluate("document.querySelector('#boundaryCase b').innerText.includes('5.5% → 低门槛 B 5.25%')")
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            evaluate("document.querySelector('#ruleBoundaries').scrollIntoView()")
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth+1")
            assert evaluate("document.querySelector('#boundaryCase .tablewrap').scrollWidth<=document.querySelector('#boundaryCase .tablewrap').clientWidth+1")
            assert evaluate("document.querySelector('#versionTrace').innerText.split('当轮缺名额').length===3")
            screenshot('fed-mobile',False)
            evaluate("document.querySelector('#inspectBoundary').click()")
            assert evaluate("[document.querySelector('#benchA').value,document.querySelector('#benchB').value]")==['7773988','7773989']
            assert requests and all(r['method']=='GET' for r in requests)
            assert not errors,errors
            print('PASS: rolling source, version binding, 2 conditional witnesses, raw rules, mobile and ordered handoff;',len(requests),'GETs')
            raise SystemExit(0)
        if args.event_reach:
            until("!!document.querySelector('#dailyReport')&&state.daily?.rounds>0",checks=300)
            assert evaluate("state.daily.codex_daily_cap===null")
            evaluate("document.querySelector('#dailyReport').click()")
            daily_text=evaluate("document.querySelector('#sheet').innerText")
            print('Daily cap is null. Incorrectly labelled disabled:', '后台自动审核未启用' in daily_text)
            screenshot('observer-cap',False)
            assert '每日审核额度未知' in daily_text and '后台自动审核未启用' not in daily_text
            evaluate("document.querySelector('#sheet').close()")
            until("!!document.querySelector('#reviewLedger')")
            evaluate("document.querySelector('#reviewLedger').click()")
            until("!!document.querySelector('#eventReach')",checks=300)
            evaluate("document.querySelector('#eventReach summary').click()")
            with urllib.request.urlopen(args.url.rstrip('/')+'/api/research/reviews?mode=live',timeout=18) as response:
                ledger=json.load(response)
            assert float(evaluate("document.querySelector('#reviewWindow').dataset.through"))==ledger['through'],'rolling window changed'
            assert sum(ledger['scan_calls'].values())==ledger['rounds']
            scope=evaluate("document.querySelector('#scanCallScope').innerText")
            assert str(ledger['scan_calls'].get('zero',0))+' 轮上限为 0' in scope and '另行调度' in scope
            print('In-scan model limits, daily allowance unknown',ledger['scan_calls'])
            reach=ledger['reach']
            matrix=evaluate("Array.from(document.querySelectorAll('#eventReach tbody tr'),r=>Array.from(r.cells).slice(1).map(x=>Number(x.innerText.replaceAll(',',''))))")
            for before,row in zip(['unseen','attempted','priced'],matrix,strict=True):
                expected=[sum(b==before and s==stage for b,s in reach['by_id'].values())
                          for stage in ('no_slot','other','unquoted','blocked','priced')]
                assert row==[sum(expected),*expected],(before,row,expected)
            print('Matched event ID outcomes',reach['rounds'],matrix)
            supply=ledger['supply']
            assert evaluate("!!document.querySelector('#wideSupply')")
            if supply['state']=='recorded':
                evaluate("document.querySelector('#eventReach summary').click();document.querySelector('#wideSupply summary').click()")
                message=evaluate("document.querySelector('#wideSupply').innerText")
                assert f"初选 {supply['available']:,} 个代表，最低 {supply['minimum']:,} 个" in message
                if supply['outcome']=='short':
                    assert '这次未进入规则刷新' in message and f"还差 {supply['shortfall']:,} 个" in message
                print('Wide discovery supply',supply)
                screenshot('discovery-supply',False)
                evaluate("document.querySelector('#wideSupply summary').click();document.querySelector('#eventReach summary').click()")
            else:
                assert '未知' in evaluate("document.querySelector('#wideSupply').innerText")
            screenshot('review-events',False)
            evaluate("document.querySelector('#findAwaiting').click()")
            pending={k for k,v in reach['by_id'].items() if v==['unseen','no_slot']}
            expected=sum(any(pending.intersection(t['events']) for t in v['visits']) for v in ledger['versions'])
            assert evaluate("document.querySelector('#reviewTotal').innerText").startswith(f'{expected:,} ')
            print('Directions involving an event without prior requests and no review slot',expected)
            if expected:
                evaluate("document.querySelector('.review-row').click()")
                until("!!document.querySelector('#transferReview')")
                assert '先前未见请求 · 本窗口最佳记录为全缺审核名额' in evaluate("document.querySelector('#eventTrajectory').innerText")
                assert '本轮无可用模型审核名额' in evaluate("document.querySelector('#reviewProof').textContent")
                evaluate("document.querySelector('#eventTrajectory').scrollIntoView({block:'center'})")
                screenshot('review-event-detail',False)
                evaluate("document.querySelector('#reviewBack').click()")
            for option,before in [('absent','unseen'),('noPriorPrice','attempted'),('already','priced')]:
                evaluate(f"document.querySelector('#reviewFilter').value='{option}';document.querySelector('#reviewFilter').dispatchEvent(new Event('change'))")
                ids={k for k,v in reach['by_id'].items() if v[0]==before}
                n=sum(any(ids.intersection(t['events']) for t in v['visits']) for v in ledger['versions'])
                assert evaluate("document.querySelector('#reviewTotal').innerText").startswith(f'{n:,} ')
            assert not errors,errors
            print('PASS event-level reach, slot filter, detail when available and evidence scope')
            raise SystemExit(0)
        if args.review_window:
            until("!!document.querySelector('#reviewLedger')")
            evaluate("document.querySelector('#reviewLedger').click()")
            until("!!document.querySelector('#reviewTotal')",checks=300)
            assert evaluate("reasonText('not_sampled_in_this_round')[0]")=='本轮未取价'
            stats=evaluate("Array.from(document.querySelectorAll('#reviewCounts strong'),x=>Number(x.textContent.replaceAll(',','')))")
            assert stats[0]==stats[1]+stats[2] and stats[2]>0,stats
            assert evaluate("document.querySelector('#reviewTotal').textContent").startswith(f'{stats[1]:,} ')
            evaluate("document.querySelector('#reviewContrast summary').click()")
            assert evaluate("document.querySelectorAll('#reviewContrast tbody tr').length")==2
            screenshot('review-overview',False)
            if evaluate("!!document.querySelector('#pairSupply')"):
                evaluate("document.querySelector('#pairSupply summary').click()")
                evaluate("document.querySelector('#pairSupply').scrollIntoView({block:'center'})")
                screenshot('pair-supply',False)
                keys=evaluate("Array.from(document.querySelectorAll('[data-pair-stage]'),n=>[n.dataset.pairStage,Number(n.dataset.versions)])")
                assert len(keys)==5
                for key,count in keys:
                    selector=json.dumps('[data-pair-stage="'+key+'"]')
                    evaluate(f"document.querySelector({selector}).click()")
                    assert evaluate("document.querySelector('#reviewFilter').value")==key
                    assert evaluate("document.querySelector('#reviewTotal').textContent").startswith(f'{count:,} ')
                    if count and key in ('pending_gap','proof_seen','proof_gap'):
                        evaluate("document.querySelector('.review-row').click()")
                        until("!!document.querySelector('#transferReview')")
                        label=evaluate(f"document.querySelector({selector}+' span').textContent")
                        assert label in evaluate("document.querySelector('#eventTrajectory').textContent")
                        if key=='proof_gap':
                            print('First look',evaluate("document.querySelector('#eventTrajectory').textContent")[:140])
                        assert evaluate("document.querySelectorAll('#reviewProof pre').length")>=2
                        evaluate("document.querySelector('#eventTrajectory').scrollIntoView({block:'center'})")
                        screenshot('pair-'+key,False)
                        evaluate("document.querySelector('#reviewBack').click()")
                evaluate("document.querySelector('#pairSupply summary').click()")
                evaluate("document.querySelector('#reviewFilter').value='all';document.querySelector('#reviewFilter').dispatchEvent(new Event('change'))")
                print('Earlier pair requests: filters checked',keys)

            evaluate("document.querySelector('#reviewPending summary').click()")
            assert '未审不代表不成立' in evaluate("document.querySelector('#reviewPending').innerText")
            evaluate("document.querySelector('#reviewFilter').value='pending';document.querySelector('#reviewFilter').dispatchEvent(new Event('change'))")
            if evaluate("!!document.querySelector('.review-row')"):
                evaluate("document.querySelector('.review-row').click()")
                until("!!document.querySelector('#transferReview')")
                assert '本轮无可用模型审核名额' in evaluate("document.querySelector('#reviewProof').textContent")
                evaluate("document.querySelector('#reviewProof summary').click()")
                assert 'model_budget_exhausted' in evaluate("document.querySelector('#reviewProof').innerText")
                evaluate("document.querySelector('#reviewProof').scrollIntoView()")
                screenshot('review-pending',False)
                print('Matched pending direction',evaluate("document.querySelector('#reviewTotal').textContent"))
                evaluate("document.querySelector('#reviewBack').click()")
            else:
                assert '0 组' in evaluate("document.querySelector('#reviewPending summary').innerText")
            evaluate("document.querySelector('#reviewPending summary').click()")
            evaluate("document.querySelector('#reviewFilter').value='date';document.querySelector('#reviewFilter').dispatchEvent(new Event('change'))")
            if evaluate("!!document.querySelector('.review-row')"):
                evaluate("document.querySelector('.review-row').click()")
                until("!!document.querySelector('#reviewDates')")
                note=evaluate("document.querySelector('#reviewDates').textContent")
                assert '不提供定价许可' in note and '标题所列日期' in note
                assert '本轮无可用模型审核名额' in evaluate("document.querySelector('#reviewProof').textContent")
                evaluate("document.querySelector('#reviewDates').scrollIntoView({block:'center'})")
                screenshot('review-date',False)
                print('Recorded deadline hint', evaluate("document.querySelector('#reviewTotal').textContent"),note[:270])
                evaluate("document.querySelector('#reviewBack').click()")
            else:
                assert '0 个方向版本' in evaluate("document.querySelector('#reviewTotal').textContent")
            evaluate("document.querySelector('#reviewQuery').value='7398143';document.querySelector('#reviewQuery').dispatchEvent(new Event('input'))")
            if evaluate("Array.from(document.querySelectorAll('.review-row small')).some(x=>x.textContent.startsWith('7398143 → 7398142 ·'))"):
                evaluate("Array.from(document.querySelectorAll('.review-row small')).find(x=>x.textContent.startsWith('7398143 → 7398142 ·')).closest('button').click()")
                until("!!document.querySelector('#reviewDates')")
                # A later rule change must never be tested against a stale explanation.
                if evaluate("Array.from(document.querySelectorAll('#reviewProof pre')).every(p=>p.textContent.includes('may remain open for three calendar days (ET) after the specified date'))") and evaluate("document.querySelector('#reviewDates').textContent.includes('时间范围在 B 内')"):
                    assert '另有确认期限' in evaluate("document.querySelector('#reviewDates').textContent")
                    evaluate("document.querySelector('#reviewDates').scrollIntoView({block:'center'})")
                    screenshot('confirmation-window',False)
                    print('Observed actual Taiz timing and separate confirmation notice')
                evaluate("document.querySelector('#reviewBack').click()")
            evaluate("document.querySelector('#reviewQuery').value='';document.querySelector('#reviewQuery').dispatchEvent(new Event('input'))")
            evaluate("document.querySelector('#reviewFilter').value='requested';document.querySelector('#reviewFilter').dispatchEvent(new Event('change'))")
            if evaluate("!!document.querySelector('.review-row')"):
                evaluate("document.querySelector('.review-row').click()")
                until("!!document.querySelector('#restCapacity')")
                assert '未取价' not in evaluate("document.querySelector('#reviewVisits [aria-pressed=true]').textContent")
                capacity=evaluate("document.querySelector('#restCapacity').innerText")
                assert '规模未知' in capacity or ('NO(A)' in capacity and 'YES(B)' in capacity and '仅核对份额' in capacity)
                evaluate("document.querySelector('#restCapacity').scrollIntoView({block:'center'})")
                if '规模未知' not in capacity:
                    money=evaluate("document.querySelector('#restMoney').innerText")
                    assert '最低金额' in money and '共同深度' in money,money
                    url_view=evaluate("performance.getEntriesByType('resource').filter(x=>x.name.includes('/api/detail?')&&x.name.includes('review_key=')).at(-1).name")
                    assert url_view.startswith(args.url.rstrip('/')+'/api/detail?')
                    proof=json.loads(urllib.request.urlopen(url_view,timeout=10).read())['rest_capacity']['cash']
                    assert proof['common']+' 组' in money
                    assert all('$'+l['available']+' / 最低 $'+l['minimum'] in money for l in proof['legs'])
                    if proof['first'] is not None:
                        assert proof['first']+' 组' in money
                        if proof['budget_fit'] is not None:
                            assert '$'+proof['minimum_capital'] in money
                        else:
                            assert '资金占用未知' in money
                    assert '不确认有效报价' in capacity
                print('Original share constraints',capacity)
                screenshot('review-size',False)
                evaluate("document.querySelector('#reviewBack').click()")
            for scope in ['gain','lost']:
                evaluate(f"document.querySelector('#reviewFilter').value='{scope}';document.querySelector('#reviewFilter').dispatchEvent(new Event('change'))")
                if evaluate("!!document.querySelector('.review-row')"):
                    evaluate("document.querySelector('.review-row').click()")
                    until("!!document.querySelector('#transferReview')")
                    visit=evaluate("document.querySelector('#reviewVisits [aria-pressed=true]').textContent")
                    assert ('分散多覆盖' if scope=='gain' else '分散漏掉') in visit
                    screenshot('review-'+scope,False)
                    print('Matched group witness',scope,visit)
                    evaluate("document.querySelector('#reviewBack').click()")
            evaluate("document.querySelector('#reviewFilter').value='all';document.querySelector('#reviewFilter').dispatchEvent(new Event('change'))")
            evaluate("document.querySelector('#reviewNext').click()")
            assert '第 2 页' in evaluate("document.querySelector('#reviewTotal').textContent")
            evaluate("document.querySelector('#reviewPrev').click()")
            def set_review_filter(q):
                evaluate(f"document.querySelector('#reviewQuery').value={json.dumps(q)};document.querySelector('#reviewQuery').dispatchEvent(new Event('input'))")
            set_review_filter('no such input _unmatched_')
            assert evaluate("document.querySelectorAll('.review-row').length")==0
            set_review_filter('')
            evaluate("document.querySelector('#reviewFilter').value='repeat';document.querySelector('#reviewFilter').dispatchEvent(new Event('change'))")
            ids=evaluate("document.querySelector('.review-row small').textContent.split(' · ')[0].split(' → ')")
            assert len(ids)==2,ids
            set_review_filter(ids[0])
            evaluate("document.querySelector('.review-row').click()")
            until("!!document.querySelector('#transferReview')")
            assert evaluate("document.querySelectorAll('#reviewVisits button').length")>=2
            evaluate("document.querySelector('#reviewVisits button').click()")
            until("!!document.querySelector('#transferReview')")
            assert evaluate("document.querySelector('#reviewVisits button').getAttribute('aria-pressed')")=='true'
            assert evaluate("document.querySelectorAll('#reviewProof pre').length")==2
            evaluate("document.querySelectorAll('#reviewProof summary')[1].click()")
            assert evaluate("document.querySelector('#reviewProof pre').textContent.length")>40
            screenshot('review-version',False)
            evaluate("document.querySelectorAll('#reviewProof summary')[1].click()")
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
            evaluate("document.querySelector('#reviewVisits').scrollIntoView({block:'center'})")
            screenshot('review-mobile',False)
            evaluate("document.querySelector('#transferReview').click()")
            until("!!document.querySelector('#benchForm')")
            assert evaluate("[document.querySelector('#benchA').value,document.querySelector('#benchB').value]")==ids
            assert not errors,errors
            print('PASS: retained reviews, versions, repeats, matched arms, pagination, empty result, historical rules, mobile and ordered transfer',stats,ids)
            raise SystemExit(0)
        if args.follow_replay:
            assert evaluate("state.deployment.observer && !state.actions.watch && !state.actions.scan")
            until("!!document.querySelector('#followReplay')")
            stage=evaluate("state.source.quote_stage")
            assert stage in ('initial_only','follow_complete','follow_partial','unconfirmed')
            assert evaluate("!!document.querySelector('#quoteStage')")
            if stage=='initial_only':
                assert evaluate("document.querySelector('#quoteStage').textContent.includes('待确认')")
            screenshot('round-stage',False)
            evaluate("document.querySelector('#followReplay').click()")
            until("!!document.querySelector('#followRound')")
            results=evaluate("api('/api/research/follow?mode=live')")
            assert len(results['rounds'])>=2
            def pick(selector,index):
                evaluate(f"document.querySelector('{selector}').value='{index}';document.querySelector('{selector}').dispatchEvent(new Event('change'))")
            visited=[]
            priced_index=next((i for i,r in enumerate(results['rounds']) if any(
                e.get('cost',{}).get('state')=='cost_matched' for e in r.get('entries',[]))),None)
            assert priced_index is not None,'no retained stream cost to verify'
            checked_gates=set()
            for i,r in enumerate(results['rounds']):
                if r['state']!='recorded':
                    continue
                observed=[e for e in r['entries'] if e['initial'] in ('stale_book','asynchronous_books') and e['observations']]
                if not observed:
                    continue
                # Force the displayed round by ID. The live source may rotate during this check.
                pick('#followRound',i)
                shown=evaluate("document.querySelector('#followWindow').dataset.run")
                r=next((x for x in results['rounds'] if x['id']==shown),None)
                if not r or r['state']!='recorded':
                    continue
                for key in ['no_sync','synchronized_unpriced']:
                    matches=[e for e in r['entries'] if (e.get('diagnosis') or {}).get('stage')==key]
                    selector=json.dumps(f'[data-blocked-stage="{key}"]')
                    assert evaluate(f"document.querySelector({selector}).textContent").endswith('· '+str(len(matches)))
                    if not matches:
                        assert evaluate(f"document.querySelector({selector}).disabled")
                        continue
                    evaluate(f"document.querySelector({selector}).click()")
                    selected=r['entries'][int(evaluate("document.querySelector('#followPick').value"))]
                    assert selected in matches
                    detail=selected['diagnosis']
                    assert evaluate("document.querySelector('#followBarrier').dataset.stage")==key
                    if detail['changes']:
                        assert '盘口引用变化' in evaluate("document.querySelector('#followBarrier').textContent")
                    tick=(detail['synchronized_ticks'] or [1])[0]
                    assert f'第 {tick} 次' in evaluate("document.querySelector('#followSample').textContent")
                    if key not in checked_gates:
                        screenshot('follow-'+key,False)
                    checked_gates.add(key)
                if len(checked_gates)==2:
                    break
            print('Retained failure groups opened:',sorted(checked_gates))
            if args.interval_at:
                wanted=next(i for i,r in enumerate(results['rounds']) if r['at']==args.interval_at)
                pick('#followRound',wanted)
                assert evaluate("document.querySelector('#followWindow').dataset.run")==results['rounds'][wanted]['id']
                assert evaluate("!!document.querySelector('#readFollowClock')")
            if evaluate("!!document.querySelector('#readFollowClock')"):
                evaluate("document.querySelector('#readFollowClock').click()")
                until("['matched','unknown','error'].includes(document.querySelector('#followClock')?.dataset.state)")
                status=evaluate("document.querySelector('#followClock').dataset.state")
                assert status!='error'
                if args.interval_at:
                    assert status=='matched' and evaluate("!!document.querySelector('[data-interval-pair]')")
                print('Clock replay:',status)
                if status=='matched':
                    text=evaluate("document.querySelector('#followClock').textContent")
                    assert '收到时' in text and '超龄' in text and '仅本机' in text
                    assert '单腿记录去重' in text or '没有可核对的双腿引用' in text
                    evaluate("document.querySelector('#followClock').scrollIntoView({block:'center'})")
                    screenshot('clock-source',False)
                    assert evaluate("!!document.querySelector('#betweenTicks')")
                    if evaluate("!!document.querySelector('#intervalExamples')"):
                        evaluate("document.querySelector('#betweenTicks').scrollIntoView({block:'center'})")
                        screenshot('between-ticks',False)
                        if evaluate("!!document.querySelector('#blockedOrders')"):
                            evaluate("document.querySelector('#blockedOrders').open=true;"
                                     "document.querySelector('#blockedOrders').scrollIntoView({block:'center'})")
                            screenshot('order-barriers',False)
                            print('Size constraints:',evaluate("document.querySelector('#blockedOrders').innerText.slice(0,325)"))
                            pair,k=evaluate("var sizeLink=document.querySelector('[data-size-pair]');"
                                            "sizeLink.click();[sizeLink.dataset.sizePair,sizeLink.dataset.sizeTick]")
                            assert evaluate("document.querySelector('#followPick').value")==pair
                            assert evaluate("document.querySelector('#followSample').textContent").startswith('第 '+k+' 次')
                        print('Interval replay:',evaluate("document.querySelector('#betweenTicks').innerText.slice(0,160)"))
                        evaluate("document.querySelector('#intervalExamples').open=true")
                        if evaluate("!!document.querySelector('[data-interval-pair]')"):
                            pair,k=evaluate("var link=document.querySelector('[data-interval-pair]');"
                                            "link.click();[link.dataset.intervalPair,link.dataset.endpoint]")
                            assert evaluate("document.querySelector('#followPick').value")==pair
                            assert evaluate("document.querySelector('#followSample').textContent").startswith('第 '+k+' 次')
                            screenshot('selected-endpoint',False)
                            print('Pair and original endpoint selected.')
                    else:
                        assert '未知' in evaluate("document.querySelector('#betweenTicks').textContent")
                else:
                    assert '未知' in evaluate("document.querySelector('#followClock').textContent")
                assert not evaluate("document.querySelector('#readFollowClock').disabled")
            verified_history=0
            allocation_checked=0
            verified_costs=0
            for i in [int(priced_index==0),priced_index]:
                pick('#followRound',i)
                rid=evaluate("document.querySelector('#followWindow').dataset.run")
                r=next(x for x in results['rounds'] if x['id']==rid)
                if r['state']!='recorded':
                    assert evaluate("document.querySelector('#followBody').textContent.includes('未知')")
                    continue
                cohort=[e for e in r['entries'] if e['initial'] in ('stale_book','asynchronous_books') and e['observations']]
                if not cohort:
                    continue
                for selector,slots in (('#hitsEarly',[2,3,4,5]),('#hitsSpread',[2,10,20,30]),('#hitsFull',range(1,31))):
                    hits=sum(any(e['observations'][j-1] in ('no_positive_size','positive_conditional_quote') for j in slots) for e in cohort)
                    assert evaluate(f"document.querySelector('{selector}').textContent")==f'{hits} / {len(cohort)}'
                selectable=[j for j,e in enumerate(r['entries']) if e in cohort]
                fresh=sorted(selectable,key=lambda j:(r['entries'][j].get('clock') or {}).get('age',float('inf')))
                assert r['selection']['ordered']==selectable[:4] and r['selection']['freshest']==fresh[:4]
                if r['entries'][fresh[0]].get('clock'):
                    evaluate("document.querySelector('#followAllocation summary').click()")
                    for arm,indices in [('ordered',selectable[:4]),('freshest',fresh[:4])]:
                        hits=sum(bool(r['entries'][j]['priced_ticks']) for j in indices)
                        assert evaluate(f"document.querySelector('[data-arm={arm}]').textContent")==f'{hits} / {len(indices)}'
                        if hits:
                            costs=[r['entries'][j]['cost'] for j in indices if r['entries'][j].get('cost',{}).get('state')=='cost_matched']
                            bound=sum(c.get('metadata_source')=='decision' and c['certificate']=='bound' and c['clarifications']=='checked_empty' for c in costs)
                            assert evaluate(f"document.querySelector('[data-evidence={arm}]').textContent")==f'成本相符 {len(costs)} · 同时有证书和澄清核验 {bound}'
                    evaluate("document.querySelector('#followAllocation').scrollIntoView({block:'center'})")
                    screenshot('follow-allocation-'+str(allocation_checked),False)
                    evaluate("document.querySelectorAll('[data-follow-row]')[document.querySelectorAll('[data-follow-row]').length/2].click()")
                    assert evaluate("document.querySelector('#followPick').value")==str(fresh[0])
                    assert '初始收齐时' in evaluate("document.querySelector('#followRestAge').textContent")
                    allocation_checked+=1
                    evaluate("document.querySelector('#followAllocation summary').click()")
                index=next((j for j,e in enumerate(r['entries']) if e in cohort and e['priced_ticks']),r['entries'].index(cohort[0]))
                pick('#followPick',index)
                chosen=r['entries'][index]
                prior=chosen.get('prior')
                if prior is not None:
                    evaluate("document.querySelector('#priorPair summary').click()")
                    detail=evaluate("document.querySelector('#priorPair').textContent")
                    assert f"共取价 {prior['attempts']:,} 次" in detail and f"曾可定价 {prior['priced']:,} 次" in detail
                    assert f"其中本日 {prior['today']:,} 次" in detail and f"{r['history']['rounds']:,} 轮" in detail
                    if prior['group_priced'] is not None:
                        assert ('同组已有定价' if prior['group_priced'] else '同组未见定价') in detail
                    verified_history+=1
                    if verified_history==1:
                        screenshot('prior-pair',False)
                    evaluate("document.querySelector('#priorPair summary').click()")
                else:
                    assert evaluate("document.querySelector('#priorPair').textContent.includes('未知')")
                assert evaluate("document.querySelectorAll('.follow-strip button').length")==30
                for j in [0,29,(chosen['priced_ticks'] or [2])[0]-1]:
                    evaluate(f"document.querySelectorAll('.follow-strip button')[{j}].click()")
                    assert f'第 {j+1} 次' in evaluate("document.querySelector('#followSample').textContent")
                    assert evaluate(f"document.querySelectorAll('.follow-strip button')[{j}].getAttribute('aria-pressed')")=='true'
                if chosen.get('cost',{}).get('state')=='cost_matched':
                    verified_costs+=1
                    cost=chosen['cost']
                    assert '$'+cost['spend'] in evaluate("document.querySelector('.follow-cost').textContent")
                    evaluate("document.querySelector('.follow-cost summary').click()")
                    text=evaluate("document.querySelector('.follow-cost').textContent")
                    assert all('$'+cost[key] in text for key in ('a','b','fee_a','fee_b','buffer'))
                    source=evaluate("document.querySelector('.follow-source').textContent")
                    if cost.get('metadata_source')=='legacy_round':
                        assert '未留存逐笔市场快照' in source and cost['certificate']!='bound'
                    elif cost.get('metadata_source')=='decision':
                        assert '决策引用的两份市场快照' in source
                    else:
                        assert '未报告市场快照来源' in source
                    if verified_costs==1:
                        evaluate("document.querySelector('.follow-cost').scrollIntoView({block:'center'})")
                        screenshot('follow-snapshot-source',False)
                    if cost['certificate']!='bound':
                        assert '缺少有效规则证书' in text
                    evaluate("document.querySelector('.follow-cost summary').click()")
                visited.append((rid,chosen['a'],chosen['b']))
            assert allocation_checked>0,'no bound initial clocks in checked rounds'
            assert verified_costs>0 and visited and visited[-1][0]==evaluate("document.querySelector('#followWindow').dataset.run")
            assert verified_history>0,'no auditable prefix to check'
            print('Retained history panels checked:',verified_history)
            print('Saved cost panels checked:',verified_costs)
            screenshot('follow-window',False)
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
            evaluate("document.querySelector('.follow-strip').scrollIntoView({block:'center'})")
            screenshot('follow-mobile',False)
            evaluate("document.querySelector('#followTransfer').click()")
            until("!!document.querySelector('#benchForm')")
            assert evaluate("[document.querySelector('#benchA').value,document.querySelector('#benchB').value]")==list(visited[-1][1:])
            assert not errors,errors
            print('PASS: observer, stage, two rounds, observed timing subsets, 30 recorded slots, mobile, transfer without submitting',stage,visited)
            raise SystemExit(0)
        if args.admission_view:
            until("!!document.querySelector('#coverageLedger')",checks=300)
            evaluate("document.querySelector('#coverageLedger').click()")
            until("!!document.querySelector('#openBacklog')",checks=300)
            text=evaluate("document.querySelector('#queueAdmission').textContent")
            assert '本轮未获队列名额' in text and '临时审核' in text and '50,000 / 50,000' in text,text
            evaluate("document.querySelector('#queueAdmission').scrollIntoView({block:'center'})")
            screenshot('queue-admission',False)
            evaluate("document.querySelector('#openBacklog').click()")
            until("!!document.querySelector('#pendingSummary')",checks=300)
            assert evaluate("document.querySelector('#researchFilters select[name=status]').value")=='quote_pending'
            assert not errors,errors
            print('PASS: real capacity and navigation',text.strip())
            raise SystemExit(0)
        if args.pending_cohort:
            until("!!document.querySelector('#candidateExplorer')",checks=400)
            evaluate("document.querySelector('#candidateExplorer').click()")
            until("!!document.querySelector('#researchResults [data-record]')",checks=300)
            evaluate("document.querySelector('#researchFilters select[name=status]').value='quote_pending';"
                     "document.querySelector('#researchFilters').requestSubmit()")
            until("!!document.querySelector('#pendingSummary')",checks=300)
            def pending_counts():
                return evaluate("""Object.fromEntries([...document.querySelectorAll('#pendingSummary button')].map(
                  b=>[b.dataset.pending,Number(b.textContent.split(' ').pop().replaceAll(',',''))]))""")
            all_counts=pending_counts()
            assert all_counts['']==sum(v for k,v in all_counts.items() if k),all_counts
            assert all_counts['baseline'] and all_counts['past_end'],all_counts
            screenshot('archived-backlog',False)
            def select_reason(reason):
                key=json.dumps(reason)
                evaluate(f"[...document.querySelectorAll('[data-pending]')].find(b=>b.dataset.pending==={key}).click()")
                until(f"document.querySelector('#pendingSummary [aria-pressed=true]')?.dataset.pending==={key}",checks=300)
                width=evaluate("document.querySelectorAll('#researchResults [data-record]').length")
                assert width==min(20,pending_counts()[reason])
            select_reason('past_end')
            assert '已过目录截止' in evaluate("document.querySelector('#researchResults tbody').textContent")
            evaluate("document.querySelector('#researchResults [data-record]').click()")
            until("!!document.querySelector('#researchBack') && !!document.querySelector('#researchResults pre.rule')",checks=300)
            evaluate("document.querySelector('#researchBack').click()")
            until("document.querySelector('#pendingSummary [aria-pressed=true]')?.dataset.pending==='past_end'",checks=300)
            select_reason('recheck')
            if pending_counts()['recheck']==0:
                assert '没有匹配的记录' in evaluate("document.querySelector('#researchResults').textContent")
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            screenshot('archived-backlog-mobile',False)
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth"),evaluate(
                "[...document.querySelectorAll('#sheet *')].filter(e=>e.getBoundingClientRect().right>375).slice(0,5).map(e=>[e.tagName,e.id,e.offsetWidth])")
            print('PASS: archived unquoted candidates, deadline filter, rules, return, recheck scope and mobile',all_counts)
            assert not errors,errors
            raise SystemExit(0)
        if args.blocked_clock:
            until("!!document.querySelector('[data-case]')",checks=200)
            select="""[...document.querySelectorAll('[data-case]')].find(item=>
                ['报价过旧','报价不同步'].includes(item.querySelector('.outcome small').textContent))"""
            if not evaluate(f"!!({select})") and evaluate("!!document.querySelector('#picks .more')"):
                evaluate("document.querySelector('#picks .more').click()")
            assert evaluate(f"!!({select})"),'no retained timing block visible in this round'
            evaluate(f"({select}).click()")
            until("!!document.querySelector('#quoteOrigin')")
            clocks=evaluate("detail.timing")
            assert clocks['age_stage'] and clocks['skew_source']
            assert evaluate("document.querySelector('#quoteOrigin').textContent.includes(detail.timing.exchange.toFixed(3)+' 秒')")
            assert evaluate("document.querySelector('#quoteOrigin').textContent.includes(detail.timing.max_age_at_pair.toFixed(3)+' 秒')")
            assert not errors,errors
            screenshot('blocked-clock',False)
            print('PASS: retained REST pair with verified clocks',clocks)
            raise SystemExit(0)
        if args.request_day:
            day=args.request_day
            receipt=json.loads((root/'docs/acceptance/orbit-request-quality-2026-12-26.json').read_text())
            quality=receipt['source_details'][day]['quality']
            comparison=receipt['results'][day]
            until("!!document.querySelector('#dailyReport')",checks=400)
            evaluate("document.querySelector('#dailyReport').click()")
            until("!!document.querySelector('#reportDate')")
            evaluate(f"document.querySelector('#reportDate').value={json.dumps(day)};document.querySelector('#reportDate').dispatchEvent(new Event('change'))")
            until("!!document.querySelector('#quoteSector') && !document.querySelector('#reportDate').disabled",checks=400)
            assert evaluate("document.querySelector('#reportDate').value")==day
            def verify_table(target,expected,fields):
                values=evaluate(f"""[...document.querySelectorAll('{target} tbody tr')].map(row=>
                        [...row.querySelectorAll('td')].slice(1).map(td=>Number(td.textContent.replace(/,/g,''))))""")
                assert values==[[row[field] for field in fields] for row in expected],values
            def check_lanes(summary):
                verify_table('#quoteLanes',[summary['first'],summary['revisit']],
                             ('requests','groups','initial','recovered','priced','positive'))
            check_lanes(quality)
            evaluate("document.querySelector('#quoteSector').value='stocks';document.querySelector('#quoteSector').dispatchEvent(new Event('change'))")
            check_lanes(quality['by_topic']['stocks'])
            evaluate("document.querySelector('#quoteSector').value='';document.querySelector('#quoteSector').dispatchEvent(new Event('change'))")
            check_lanes(quality)
            evaluate("document.querySelector('#revisitStudy summary').click()")
            verify_table('#revisitStudy',[comparison['baseline'],comparison['policy']],
                         ('requests','priced','pairs','groups','other_classified_priced','positive'))
            breadth=comparison['breadth']
            title=evaluate("document.querySelector('#revisitStudy summary').textContent")
            assert f"去重有价对 {breadth['baseline_pairs']:,} → {breadth['policy_pairs']:,}" in title, title
            detail=evaluate("document.querySelector('#revisitBreadth').textContent")
            assert f"多覆盖 {breadth['gained']:,} 对，少覆盖 {breadth['lost']:,} 对" in detail, detail
            assert f"可定价事件组 {breadth['baseline_groups']:,} → {breadth['policy_groups']:,}" in detail
            evaluate("document.querySelector('#requestQuality').scrollIntoView()")
            screenshot('revisit-comparison',False)
            evaluate("document.querySelector('#quoteCauses summary').click()")
            verify_table('#quoteCauses',sorted(quality['reasons'].values(),key=lambda x:-x['initial']),
                         ('initial','recovered','remaining'))
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
            assert not errors,errors
            print('PASS: archived request quality, sector filter, recovery reasons and equal-count revisit comparison',day)
            raise SystemExit(0)
        if args.quote_timestamps:
            evidence=evaluate("({received:state.source.book_receipt_at,exchange:state.source.book_exchange_at})")
            assert evidence['received'] and evidence['exchange'],evidence
            assert evaluate("document.querySelector('#bookReceiptAt').textContent===stamp(state.source.book_receipt_at)")
            assert evaluate("document.querySelector('#bookExchangeAt').textContent===stamp(state.source.book_exchange_at)")
            assert evaluate("document.querySelector('#bookExchangeAt').previousElementSibling.textContent.includes('交易所')")
            evaluate("document.querySelector('#refreshSource').click()")
            until("!!state.manualReceipt && !activeRead")
            assert evaluate("document.querySelector('#bookReceiptAt').textContent===stamp(state.source.book_receipt_at)")
            assert not errors,errors
            screenshot('live-quote-timestamps',False)
            print('PASS: real observer book receipt and exchange timestamps are distinct from scan age;',evidence)
            raise SystemExit(0)
        if args.latest_listing:
            ident=json.dumps(args.latest_listing)
            marker=json.dumps(f'#researchResults [data-record="{args.latest_listing}"]')
            evaluate("document.querySelector('#coverageLedger').click()")
            until("!!document.querySelector('#latestCatalogView')")
            evaluate("document.querySelector('#latestCatalogView').click()")
            until("document.querySelector('#researchFilters').elements.feed.value==='latest'")
            evaluate(f"document.querySelector('#researchFilters').elements.q.value={ident};"
                     "document.querySelector('#researchFilters').requestSubmit()")
            until(f"!!document.querySelector({marker})")
            assert '本次最大编号样本' in evaluate("document.querySelector('#researchResults').textContent")
            evaluate(f"document.querySelector({marker}).click()")
            until("!!document.querySelector('#benchSetA')")
            detail=evaluate("document.querySelector('#researchResults').textContent")
            assert '事件 ID' in detail and args.latest_listing in detail
            assert evaluate("!!document.querySelector('#researchResults details pre')"),detail
            screenshot('latest-market',False)
            evaluate("document.querySelector('#benchSetA').click()")
            until(f"document.querySelector('#benchA')?.value==={ident}")
            assert not errors,errors
            print('PASS: actual newest-ID sample, current market details, and Workbench selection.',args.latest_listing)
            raise SystemExit(0)
        if args.workspace_archive:
            overview=evaluate("fetch('/api/research/overview?mode=live').then(r=>r.json())")
            assert overview['workspace']['kind']=='local_orbit_workspace'
            assert overview['workspace']['catalog_rows']>100
            assert overview['decision_delay_replay']['kind']=='archived_real_quote_timing'
            assert overview['clause_bridge_comparison']['eligible_count']>0
            assert overview['verified_frontier']['persisted_event_families']>0
            evaluate("document.querySelector('#coverageLedger').click()")
            until("!!document.querySelector('#orbitWorkspaceReceipt')")
            assert '原始研究记录' in evaluate("document.querySelector('#orbitWorkspaceReceipt').textContent")
            screenshot('integrated-research-workspace',False)
            evaluate("document.querySelector('#closeSheet').click()")
            selector=json.dumps(f'[data-study="{args.workspace_archive}"]')
            for _ in range(2):
                evaluate("document.querySelector('#openWorkbench').click()")
                until("!!document.querySelector('#benchHistorySearch')")
                evaluate("document.querySelector('#benchHistoryQuery').value="+json.dumps(args.workspace_archive)+";"
                         "document.querySelector('#benchHistorySearch').requestSubmit()")
                until("document.querySelector('#benchHistoryCount')?.textContent==='1 条记录'")
                until(f"!!document.querySelector({selector})")
                assert evaluate(f"document.querySelector({selector}).closest('p').textContent.includes('归档')")
                evaluate(f"document.querySelector({selector}).click()")
                until("document.querySelector('#benchResult h3')?.textContent==='历史研究记录'")
                headers=evaluate("[...document.querySelectorAll('#benchResult table th')].map(x=>x.textContent)")
                assert {'份额','含费成本','其中费用','最低支付','净下界'}.issubset(headers),headers
                assert '卖盘证据' in evaluate("document.querySelector('#benchResult').textContent")
                screenshot('integrated-workspace-archived-quote',False)
                command('Page.navigate',{'url':url})
                until("!!document.querySelector('#openWorkbench')")
            assert not errors,errors
            print('PASS: combined read-only data, history search and archived quote after reload.',flush=True)
            raise SystemExit(0)
        if args.queue_challenges:
            evaluate("document.querySelector('#candidateExplorer').click()")
            until("!!document.querySelector('#researchFilters')")
            evaluate("var f=document.querySelector('#researchFilters'); f.elements.source.value='challenges';"
                     "f.elements.source.dispatchEvent(new Event('change'))")
            until("!!document.querySelector('#challengeScope')")
            assert '35 条' in evaluate("document.querySelector('#researchResults').textContent")
            evaluate("document.querySelector('#researchNext').click()")
            until("document.querySelectorAll('#researchResults [data-record]').length===15")
            for a,b,hint,witness in [('3208506','3208509','结算主体不同',True),
                                     ('3081957','8014151','异常结算不同',False),
                                     ('3091686','4852555','有条件线索',False)]:
                evaluate("var f=document.querySelector('#researchFilters');f.elements.q.value="+json.dumps(a)+";f.requestSubmit()")
                until("document.querySelectorAll('#researchResults [data-record]').length===1")
                assert hint in evaluate("document.querySelector('#researchResults').textContent")
                evaluate("document.querySelector('#researchResults [data-record]').click()")
                until("!!document.querySelector('#clauseTriage')")
                detail=evaluate("document.querySelector('#researchResults').textContent")
                assert hint in detail and '未请求盘口' in detail and '待独立复审' in detail
                assert ('每对支付 0 美元' in detail)==witness
                assert evaluate("document.querySelectorAll('#researchResults pre.rule').length===3")
                evaluate("document.querySelector('#clauseTriage').scrollIntoView({block:'center'})")
                screenshot('rules-'+a,False)
                if a=='3091686':
                    evaluate("document.querySelector('#benchCandidate').click()")
                    until("!!document.querySelector('#benchA') && !!document.querySelector('#benchB')")
                    assert evaluate("['A','B'].map(side=>document.querySelector('#bench'+side).value)")==[a,b]
                else:
                    evaluate("document.querySelector('#researchBack').click()")
                    until("!!document.querySelector('#challengeScope')")
            assert not errors,errors
            print('PASS: 35 offline challenges, pagination, counterexample, fallback, unresolved lead and Workbench.',flush=True)
            raise SystemExit(0)
        if args.clause_bridge_case:
            record,a,b=args.clause_bridge_case
            evaluate("document.querySelector('#coverageLedger').click()")
            until("!!document.querySelector('#clauseBridgeStudy')")
            evaluate("document.querySelector('#clauseBridgeStudy summary').click();"
                     "document.querySelector('#clauseBridgeView').click()")
            until("!!document.querySelector('#researchFilters')")
            evaluate("document.querySelector('#researchFilters').elements.q.value="+json.dumps(a)+";"
                     "document.querySelector('#researchFilters').requestSubmit()")
            selector=json.dumps(f'#researchResults [data-record="{record}"]')
            until(f"!!document.querySelector({selector})")
            evaluate(f"document.querySelector({selector}).click()")
            until("!!document.querySelector('#clauseTriage')")
            snippet=evaluate("document.querySelector('#clauseTriage').textContent")
            assert '待独立复审' in snippet and snippet.count('0 美元')==2
            assert evaluate("!!document.querySelector('#sharedOutcomePhrases')")
            assert '未请求盘口' in evaluate("document.querySelector('#researchResults').textContent")
            assert evaluate("document.querySelectorAll('#researchResults pre.rule').length===3")
            assert '目录截止 2027' in evaluate("document.querySelector('#researchResults').textContent")
            evaluate("document.querySelector('#clauseTriage').scrollIntoView({block:'start'})")
            screenshot('clause-bridges-witnesses',False)
            evaluate("document.querySelector('#benchCandidate').click()")
            until("!!document.querySelector('#benchA') && !!document.querySelector('#benchB')")
            assert evaluate("['A','B'].map(side=>document.querySelector('#bench'+side).value)")==[a,b]
            assert not errors,errors
            print('PASS: cross-event archive, two counterexamples, frozen rules and Workbench handoff.',flush=True)
            raise SystemExit(0)
        if args.decision_delay_study:
            report=evaluate("fetch('/api/research/overview?mode=live').then(async r=>(await r.json()).decision_delay_replay)")
            assert report['kind']=='archived_real_quote_timing' and report['book_requests']==0
            for _ in range(2):
                evaluate("document.querySelector('#coverageLedger').click()")
                until("!!document.querySelector('#quoteTimingStudy summary')")
                evaluate("document.querySelector('#quoteTimingStudy summary').click();"
                         "document.querySelector('#quoteTimingStudy').scrollIntoView({block:'start'})")
                for scope in ('cross_market','same_market'):
                    evaluate(f"document.querySelector('#quoteTimingScope').value={json.dumps(scope)};"
                             "document.querySelector('#quoteTimingScope').dispatchEvent(new Event('change'))")
                    rows=evaluate("[...document.querySelectorAll('#quoteTimingRows tbody tr')].map(tr=>"
                                  "[...tr.querySelectorAll('td')].slice(1).map(x=>Number(x.textContent)))")
                    columns=('slots','periodic_priced','policy_priced','gained','lost',
                             'distinct_gained_quote_states','policy_positive')
                    expected=[[r[k] for k in columns] for r in report['rows'] if r['scope']==scope]
                    assert rows==expected,(scope,rows,expected)
                    screenshot('archived-quote-timing-'+scope,False)
                command('Page.navigate',{'url':url})
                until("!!document.querySelector('#coverageLedger')")
            assert not errors,errors
            print('PASS: archived timing study, scopes and prices match the API after reload.',flush=True)
            raise SystemExit(0)
        if args.frontier_archive:
            evaluate("document.querySelector('#coverageLedger').click()")
            until("!!document.querySelector('#verifiedFrontierView')")
            portfolio_coverage=evaluate("document.querySelector('#researchLedger').textContent")
            assert '独立事件候选' in portfolio_coverage
            evaluate("document.querySelector('#verifiedFrontierView').click()")
            until("!!document.querySelector('#researchResults [data-record]')")
            assert evaluate("document.querySelector('#researchFilters').elements.source.value==='offline'")
            kind=('cross_event_deadline_review_frontier' if args.cross_event_frontier else
                  'deadline_review_frontier' if args.deadline_frontier else
                  'threshold_review_frontier' if args.pending_frontier else 'verified_event_frontier')
            placement=json.dumps(f'#researchResults [data-record="{args.portfolio_frontier}"]'
                                 if args.portfolio_frontier else f'#researchResults [data-kind="{kind}"]')
            until(f"!!document.querySelector({placement})")
            evaluate(f"document.querySelector({placement}).closest('tr').querySelector('button').click()")
            until("!!document.querySelector('#researchResults #benchCandidate')")
            archive=evaluate("document.querySelector('#researchResults').textContent")
            assert '离线探索未请求盘口' in archive
            if args.portfolio_frontier:
                assert '研究分类' in archive and '两份合约共同的已核对官方标签' in archive
                assert '按已核对标签分配审核名额' in portfolio_coverage
            if args.cross_event_frontier:
                assert '跨事件 ID' in archive and '须核对观察区间及方向' in archive
            elif args.pending_frontier or args.deadline_frontier:
                assert '待审核' in archive and '方向待审核' in archive
            if args.deadline_frontier or args.cross_event_frontier:
                if args.deadline_frontier:
                    assert '早截止与晚截止' in archive
                pinned=evaluate("Array.from(document.querySelectorAll('#researchResults details[open] summary'))"
                                ".map(x=>x.textContent.split(' · ').at(-1))")
                assert len(pinned)==2 and all(mid.isdecimal() for mid in pinned)
                screenshot('frontier-deadline-evidence',False)
                evaluate("document.querySelector('#benchCandidate').click()")
                until("!!document.querySelector('#benchA') && !!document.querySelector('#benchB')")
                chosen=evaluate("['A','B'].map(side=>document.querySelector('#bench'+side).value)")
                assert chosen==pinned and chosen[0]!=chosen[1]
                print('PASS: actual deadline archive, two frozen rules, and Workbench pair preparation.',chosen,flush=True)
                if not args.workbench_pair:
                    assert not errors,errors
                    raise SystemExit(0)
            screenshot('frontier-archived-evidence',False)
            evaluate("document.querySelector('#closeSheet').click()")
            print('PASS: browser coverage → actual offline frontier → frozen rules and quote boundary.',flush=True)
        saved_id=args.workbench_saved_price or args.workbench_saved_clarification or args.workbench_saved_creation
        if args.workbench_saved_rule_outcome:
            saved_id,expected_rule_outcome=args.workbench_saved_rule_outcome
        if saved_id:
            selector=json.dumps(f'[data-study="{saved_id}"]')
            for _ in range(2):
                evaluate("document.querySelector('#openWorkbench').click()")
                until("!!document.querySelector('#benchHistoryQuery')")
                if args.workbench_saved_price:
                    evaluate("document.querySelector('#pricedOnly').click()")
                    until("document.querySelector('#pricedOnly')?.getAttribute('aria-pressed')==='true'")
                    assert evaluate("!!document.querySelector('#benchHistory [data-study]')")
                evaluate(f"document.querySelector('#benchHistoryQuery').value={json.dumps(saved_id)};"
                         "document.querySelector('#benchHistorySearch').requestSubmit()")
                until(f"!!document.querySelector({selector}) && document.querySelectorAll('[data-study]').length===1")
                evaluate(f"document.querySelector({selector}).click()")
                until("document.querySelector('#benchResult h3')?.textContent==='历史研究记录'")
                if args.workbench_saved_price:
                    headers=evaluate("[...document.querySelectorAll('#benchResult table th')].map(x=>x.textContent)")
                    assert {'份额','含费成本','其中费用','最低支付','净下界'}.issubset(headers),headers
                    assert '卖盘证据' in evaluate("document.querySelector('#benchResult').textContent")
                    screenshot('workbench-saved-price',False)
                    assert '原报价已复算一致' in evaluate("document.querySelector('#savedCalculator').textContent")
                    def reprice(quantity, expected):
                        evaluate(f"""document.querySelector('#savedQuantity').value={json.dumps(quantity)};
                            document.querySelector('#savedCalculator form').requestSubmit()""")
                        until("!document.querySelector('#savedQuantity').disabled")
                        output=evaluate("document.querySelector('#savedCalculator output').textContent")
                        assert expected in output,(quantity,output)
                    reprice('1','未满足最低份额')
                    if args.check_reprice:
                        amount,cost,net=args.check_reprice
                        reprice(amount,'条件净下界 '+net+' 美元')
                        output=evaluate("document.querySelector('#savedCalculator output').textContent")
                        assert '含费成本 '+cost+' 美元' in output,output
                        assert 'A 否' in output and 'B 是' in output
                        evaluate("document.querySelector('#savedCalculator details summary').click()")
                        evaluate("document.querySelector('#savedCalculator').scrollIntoView({block:'center'})")
                        screenshot('reprice-'+saved_id[:6],False)
                        command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
                        assert evaluate("document.querySelector('#savedCalculator').scrollWidth<=document.querySelector('#savedCalculator').clientWidth")
                        assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
                        command('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1080,'deviceScaleFactor':1,'mobile':False})
                        print('PASS: archived order minimum, custom size, original fees and cash floor',amount,cost,net)

                elif args.workbench_saved_creation:
                    evaluate("document.querySelector('#benchDeadlineWindow').open=true")
                    boundary=evaluate("document.querySelector('#benchDeadlineWindow dd').textContent")
                    assert boundary=='2026-12-23 12:49',boundary
                    assert '0.295886 秒' in evaluate("document.querySelector('#benchDeadlineWindow').textContent")
                    screenshot('workbench-saved-creation',False)
                elif args.workbench_saved_rule_outcome:
                    assert expected_rule_outcome in evaluate("document.querySelector('#benchOutcome').textContent")
                    assert '本次未请求盘口' in evaluate("document.querySelector('#benchRuleOnlyScope')?.textContent||''")
                    assert evaluate("!!document.querySelector('#benchMetadataReads')")
                    assert not evaluate("document.querySelector('#benchResult').textContent.includes('卖盘证据')")
                    screenshot('workbench-saved-rule-outcome',False)
                    if args.check_saved_comparison:
                        expected=args.check_saved_comparison
                        until("!!document.querySelector('#benchComparison')?.dataset.state")
                        box=evaluate("document.querySelector('#benchComparison').textContent")
                        target='matched' if expected=='component' else expected
                        assert evaluate("document.querySelector('#benchComparison').dataset.state")==target,box
                        assert '版本一致也不能证明' in box
                        if expected=='component':
                            assert '组合条款版本对照' in box and '未重新下载附件' in box
                            assert '第 2 条' in box and '665353' in box and '694027' in box
                            assert '目录入库时未留存' in box and '同方向提名对照' not in box
                        else:
                            assert '提名时未留存' in box
                        if expected=='clarification_gap':
                            assert '有官方澄清早于目录采集时间' in box
                            assert '变更' not in box
                        evaluate("document.querySelector('#benchComparison').scrollIntoView({block:'center'})")
                        screenshot('rule-comparison',False)
                        command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
                        assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
                        evaluate("document.querySelector('#benchComparison').scrollIntoView({block:'center'})")
                        screenshot('rule-comparison-mobile',False)
                        command('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1080,'deviceScaleFactor':1,'mobile':False})
                else:
                    assert evaluate("document.querySelector('#benchClarificationGate')?.open")
                    assert evaluate("!!document.querySelector('#benchClarificationGate pre')")
                    assert not evaluate("document.querySelector('#benchResult').textContent.includes('卖盘证据')")
                    screenshot('workbench-saved-clarification',False)
                command('Page.navigate',{'url':url})
                until("!!document.querySelector('#openWorkbench')")
            assert not errors,errors
            scope=('price, costs and depth' if args.workbench_saved_price else
                   'creation start in Eastern time' if args.workbench_saved_creation else
                   'rule-only outcome and request boundary' if args.workbench_saved_rule_outcome else 'market clarifications')
            print(f'PASS: saved {scope}, reopened after reload.',saved_id)
            raise SystemExit(0)
        if args.workbench_pair:
            assert evaluate('state.actions.workbench && !state.actions.scan && !state.actions.watch')
            evaluate("document.querySelector('#openWorkbench').click()")
            a,b=map(json.dumps,args.workbench_pair)
            if args.workbench_catalog:
                evaluate("document.querySelector('#benchQuantity').value='12'")
                queries=map(json.dumps,args.market_search) if args.market_search else (a,b)
                for side, mid, query in zip('AB',(a,b),queries):
                    until(f"!!document.querySelector('#benchFind{side}')")
                    evaluate(f"document.querySelector('#benchFind{side}').click()")
                    until("!!document.querySelector('#researchFilters')")
                    evaluate(f"document.querySelector('#researchFilters').elements.q.value={query};"
                             "document.querySelector('#researchFilters').requestSubmit()")
                    selector=json.dumps('[data-record="'+json.loads(mid)+'"]')
                    until(f"!!document.querySelector({selector})")
                    evaluate(f"document.querySelector({selector}).click()")
                    until("!!document.querySelector('#benchPickMarket')")
                    assert evaluate("!!document.querySelector('#researchResults details pre')")
                    evaluate("document.querySelector('#benchPickMarket').click()")
                    until(f"document.querySelector('#bench{side}')?.value==={mid}")
                assert evaluate(f"document.querySelector('#benchA').value==={a} && document.querySelector('#benchB').value==={b}")
                assert evaluate("document.querySelector('#benchQuantity').value==='12'")
            else:
                evaluate(f"document.querySelector('#benchA').value={a};document.querySelector('#benchB').value={b}")
            if args.workbench_push_study:
                evaluate("document.querySelector('#benchPushStudy').click()")
                assert evaluate("document.querySelector('#benchSynchronize').checked")
            elif args.workbench_sync:
                evaluate("document.querySelector('#benchSynchronize').click()")
            submit_id="#benchRulesOnly" if args.workbench_rules_only else "#benchSubmit"
            evaluate(f"document.querySelector('{submit_id}').click()")
            until("!!document.querySelector('#benchOutcome') || !!document.querySelector('#benchStatus')?.dataset.failure",
                  checks=445 if args.workbench_sync or args.workbench_push_study else 290)
            if evaluate("!!document.querySelector('#benchStatus')?.dataset.failure"):
                raise AssertionError(evaluate("document.querySelector('#benchStatus').textContent"))
            if args.workbench_sync:
                assert '同步复取' in evaluate("document.querySelector('#benchResult').textContent")
            assert '结果已保存' in evaluate("document.querySelector('#benchStatus').textContent")
            outcome=evaluate("document.querySelector('#benchOutcome').textContent")
            if args.workbench_document:
                assert evaluate("!!document.querySelector('#benchRuleDocument a')"),outcome
                assert '独立复审' in outcome or '反向关系' in outcome
                assert not evaluate("document.querySelector('#benchResult').textContent.includes('卖盘证据')")
                evaluate("document.querySelector('#benchRuleDocument').open=true")
                attachment_hash=evaluate("document.querySelector('#benchRuleDocument code').textContent")
                assert len(attachment_hash)==64
                document_details=evaluate("document.querySelector('#benchRuleDocument').textContent")
                assert '美东' in document_details
                assert '2027-07-04 23:59' in document_details and '2028-01-04 23:59' in document_details
            if args.workbench_benchmark:
                expected={'any':'独立复审','next':'不同模型','reverse':'反向关系'}
                assert expected[args.workbench_benchmark] in outcome,outcome
                until("!!document.querySelector('#benchBenchmarkSelection')")
                evaluate("document.querySelector('#benchBenchmarkSelection').open=true")
                benchmark_view=evaluate("document.querySelector('#benchBenchmarkSelection').textContent")
                assert '每对支付 0 美元' in benchmark_view
                if args.workbench_benchmark=='next':
                    assert '下一次符合条件' in benchmark_view and '若选中不同模型' in benchmark_view
                assert not evaluate("document.querySelector('#benchResult').textContent.includes('卖盘证据')")
            if args.workbench_rules_only:
                assert not evaluate("document.querySelector('#benchResult').textContent.includes('卖盘证据')")
                assert '本次未请求盘口' in evaluate("document.querySelector('#benchRuleOnlyScope')?.textContent||''")
            if args.workbench_treasury:
                assert ('独立复审' if args.workbench_treasury=='forward' else '反向关系') in outcome,outcome
                evaluate("document.querySelector('#benchTreasuryThreshold').open=true")
                treasury_view=evaluate("document.querySelector('#benchTreasuryThreshold').textContent")
                assert '2027-01-01' in treasury_view and '2027-12-31' in treasury_view
                assert '5.00%' in treasury_view and '4.95%' in treasury_view and '每对支付 0 美元' in treasury_view
            if args.workbench_fed:
                assert ('独立复审' if args.workbench_fed=='forward' else '反向关系') in outcome,outcome
                until("!!document.querySelector('#benchFedThreshold')")
                evaluate("document.querySelector('#benchFedThreshold').open=true")
                fed_view=evaluate("document.querySelector('#benchFedThreshold').textContent")
                assert '2027-01-01 00:00' in fed_view and '2027-12-31 23:59' in fed_view
                assert '3.25%' in fed_view and '3.5%' in fed_view and '支付 0 美元' in fed_view
                assert not evaluate("document.querySelector('#benchResult').textContent.includes('卖盘证据')")
            if args.workbench_deadline:
                assert evaluate("!!document.querySelector('#benchDeadlineWindow')"),outcome
                evaluate("document.querySelector('#benchDeadlineWindow').open=true")
                deadline_view=evaluate("document.querySelector('#benchDeadlineWindow').textContent")
                states={'shared-start':'共同事件起点','unresolved-start':'观察起点仍需证据','creation-start':'独立复审','reverse':'反向关系'}
                assert states[args.workbench_deadline] in outcome,outcome
                assert not evaluate("document.querySelector('#benchResult').textContent.includes('卖盘证据')")
                if args.workbench_deadline=='shared-start':
                    assert '2027-01-03 12:00' in deadline_view
                if args.workbench_deadline=='creation-start':
                    assert '2026-12-23 12:49' in deadline_view and '均从各自合约创建' in deadline_view
                    assert '0.295886 秒' in deadline_view
                    assert '2027-03-31 23:59' in deadline_view and '2027-06-30 23:59' in deadline_view
                if args.workbench_deadline=='unresolved-start':
                    assert '待核实' in deadline_view
            if args.workbench_push_study:
                prefix=evaluate("document.querySelector('#benchPushResult').textContent")
                assert '推送观察' in prefix and 'REST' in prefix
            if args.workbench_metadata:
                assert evaluate("!!document.querySelector('#benchMetadataReads')"),outcome
                evaluate("document.querySelector('#benchMetadataReads').open=true")
                admitted=evaluate("document.querySelector('#benchMetadataReads').textContent")
                assert '规则版本' in admitted and all(mid in admitted for mid in args.workbench_pair)
                if args.workbench_clarification_batch:
                    assert '规则澄清（两腿同次读取）' in admitted,admitted
                    assert evaluate("document.querySelectorAll('#benchClarificationGate pre').length===2")
            if args.workbench_depth:
                card="document.querySelector('#benchDepthObservation')"
                until(f"!!{card}")
                assert evaluate(f"{card}.querySelectorAll('dt').length") == 2
                text_before=evaluate(f"{card}.textContent")
                assert text_before.count('次更新') == 2
                evaluate(f"{card}.open=true")
            screenshot('workbench-live',False)
            until("!!document.querySelector('[data-study]')")
            study=evaluate("document.querySelector('[data-study]').dataset.study")
            evaluate("document.querySelector('#closeSheet').click()")
            command('Page.navigate',{'url':url})
            until("!!document.querySelector('#openWorkbench')")
            evaluate("document.querySelector('#openWorkbench').click()")
            until("!!document.querySelector('[data-study]')")
            assert evaluate("document.querySelector('[data-study]').dataset.study")==study
            evaluate("document.querySelector('[data-study]').click()")
            until("document.querySelector('#benchResult h3')?.textContent==='历史研究记录'")
            assert evaluate("document.querySelector('#benchOutcome').textContent")==outcome
            if args.workbench_sync:
                assert '同步复取' in evaluate("document.querySelector('#benchResult').textContent")
            if args.workbench_document:
                assert evaluate("document.querySelector('#benchRuleDocument code').textContent")==attachment_hash
                evaluate("document.querySelector('#benchRuleDocument').open=true")
            if args.workbench_benchmark:
                assert evaluate("document.querySelector('#benchBenchmarkSelection').textContent")==benchmark_view
            if args.workbench_fed:
                assert evaluate("document.querySelector('#benchFedThreshold').textContent")==fed_view
            if args.workbench_treasury:
                assert evaluate("document.querySelector('#benchTreasuryThreshold').textContent")==treasury_view
            if args.workbench_deadline:
                assert evaluate("document.querySelector('#benchDeadlineWindow').textContent")==deadline_view
            if args.workbench_push_study:
                assert evaluate("document.querySelector('#benchPushResult').textContent")==prefix
            if args.workbench_metadata:
                assert evaluate("document.querySelector('#benchMetadataReads').textContent")==admitted
                if args.workbench_clarification_batch:
                    assert evaluate("document.querySelectorAll('#benchClarificationGate pre').length===2")
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
            if args.workbench_depth:
                assert evaluate(f"{card}.textContent")==text_before
                evaluate(f"{card}.open=true")
            screenshot('workbench-mobile',False)
            command('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1080,'deviceScaleFactor':1,'mobile':False})
            evaluate("document.querySelector('#closeSheet').click()")
            evaluate("document.querySelector('#demoMode').click()")
            until("state?.mode==='demo'")
            assert not evaluate("!!document.querySelector('#openWorkbench')")
            assert not errors,errors
            action='live rule check' if args.workbench_benchmark or args.workbench_fed or args.workbench_deadline or args.workbench_document or args.workbench_rules_only else 'public quote attempt'
            print(f'PASS: actual browser {action}, stored evidence reopened after reload, mobile workbench, collector controls disabled.',
                  'Outcome:',outcome,'Study ID:',study,flush=True)
            raise SystemExit(0)
        if evaluate('!!state.run?.discovery'):
            assert '首次取价' in evaluate("document.querySelector('#metrics').textContent")
            if evaluate("!!document.querySelector('#activity')"):
                evaluate("document.querySelector('#activity').click()")
                until("!!document.querySelector('#day h3')")
                assert '本次启动后首次取价' in evaluate("document.querySelector('#sheetBody').textContent")
                evaluate("document.querySelector('#closeSheet').click()")
            if evaluate("!!document.querySelector('#dailyReport')"):
                evaluate("document.querySelector('#dailyReport').click()")
                until("!!document.querySelector('#reportDate')")
                assert 'Codex' in evaluate("document.querySelector('#sheetBody').textContent")
                if evaluate("!!state.daily?.price_stages"):
                    assert '差价消失在哪一步' in evaluate("document.querySelector('#sheetBody').textContent")
                    if evaluate("!!state.daily.price_stages.priced"):
                        assert '扣费后有差价' in evaluate("document.querySelector('#sheetBody').textContent")
                screenshot('daily-report',False)
                if evaluate("!!state.daily?.timing?.probe"):
                    evaluate("document.querySelector('#timingNote').open=true")
                    assert '卖盘没变' in evaluate("document.querySelector('#timingNote').textContent")
                if evaluate("state.daily?.recovery_rounds"):
                    assert '同步报价' in evaluate("document.querySelector('#sheetBody').textContent")
                if evaluate("!!document.querySelector('#newEvents')"):
                    evaluate("document.querySelector('#newEvents summary').click()")
                    assert evaluate("document.querySelector('#newEvents').open")
                    assert evaluate("document.querySelectorAll('#newEvents p').length")>0
                evaluate("document.querySelector('#closeSheet').click()")
            if evaluate("!!document.querySelector('#bridgeReport')"):
                evaluate("document.querySelector('#bridgeReport').click()")
                until("!!document.querySelector('#backDay')")
                assert '跨领域线索' in evaluate("document.querySelector('#sheetBody').textContent")
                if evaluate("!!state.daily?.comparison"):
                    assert '额外线索' in evaluate("document.querySelector('#sheetBody').textContent")
                    assert '逐对比较' in evaluate("document.querySelector('#comparisonScope').textContent")
                screenshot('bridge-report',False)
                if evaluate("!!state.daily?.comparison"):
                    evaluate("document.querySelector('#inspectLinks').click()")
                    until("!!document.querySelector('#ruleLinks h3')")
                    assert '不计入 Codex' in evaluate("document.querySelector('#ruleLinks').textContent")
                    evaluate("document.querySelector('#ruleLinks').scrollIntoView()")
                    screenshot('rule-links',False)
                if evaluate("!!document.querySelector('[data-bridge]')"):
                    evaluate("document.querySelector('[data-bridge]').closest('details').open=true")
                    evaluate("document.querySelector('[data-bridge]').click()")
                    until("!!document.querySelector('.evidence pre')")
                    assert 'frozen_markets' in evaluate("document.querySelector('.evidence pre').textContent")
                evaluate("document.querySelector('#backDay').click()")
                until("!!document.querySelector('#reportDate')")
                if evaluate("!!state.daily?.comparison"):
                    evaluate("document.querySelector('#reportDate').value=new Date(state.daily.comparison.created).toLocaleDateString('sv-SE',{timeZone:'Asia/Taipei'})")
                    evaluate("document.querySelector('#reportDate').dispatchEvent(new Event('change'))")
                    until("!document.querySelector('#reportDate').disabled")
                    assert '逐对明细' in evaluate("document.querySelector('#sheetBody').textContent")
                    screenshot('comparison-day',False)
                evaluate("document.querySelector('#closeSheet').click()")
            screenshot('discovery-overview',False)
            evaluate("document.querySelector('[data-pick=events]').click()")
            assert evaluate("listFilter==='events'")
            assert evaluate("document.querySelectorAll('[data-case]').length<=checks().filter(c=>c.first_group).length")
            evaluate("document.querySelector('[data-pick=priced]').click()")
            if evaluate("!!document.querySelector('[data-case]')"):
                evaluate("document.querySelector('[data-case]').click()")
                until("document.querySelector('#sheet').open && !!document.querySelector('#detail')")
                screenshot('quote-detail',False)
                assert '校准' in evaluate("document.querySelector('#costHelp').textContent")
                evaluate("document.querySelector('#closeSheet').click()")
            evaluate("document.querySelector('[data-pick=all]').click()")
            evaluate("document.querySelector('[data-tab=research]').click()")
            evaluate("document.querySelector('[data-tab=queue]').click()")
            if evaluate("state.ai_connection?.provider === 'codex_cli' && !!state.ai_connection.last_success"):
                assert '本机 Codex' in evaluate("document.querySelector('#workspace').textContent")
                assert '最近模型成功审核' in evaluate("document.querySelector('#workspace').textContent")
            until("document.querySelectorAll('[data-queue-key]').length > 0")
            evaluate("document.querySelector('[data-queue-key]').click()")
            until("!!document.querySelector('#queueDetail details[open]')")
            assert 'frozen_markets' in evaluate("document.querySelector('#queueDetail').textContent")
            screenshot('discovery-queue-evidence',False)
            evaluate("document.querySelector('[data-tab=discovery]').click()")
        screenshot('dashboard-desktop')
        # Completed windows are saved results, not a request to resume collection.
        evaluate('''window._savedStudyState=state;refreshing=true;
          state={...state,forward:{pairs:15,market_count:11,independent_event_families:1,
            ticks:1,valid_observations:0,positive_observations:0,paper_trades:0,
            observed_sampling_seconds:10,latest_rows:[],counts:[],per_pair:[],relations:[],
            accounts:[],trades:[],shares_only_shadow_positive_observations:0,
            status:{running:false,responsive:false,end_at:new Date(Date.now()-3600000).toISOString()},
            stream:{state:'stopped'}}}; tab='overview';render();''')
        assert '本期观察窗口已结束' in evaluate("document.querySelector('#decision').textContent")
        assert '恢复采集后' not in evaluate("document.querySelector('#decision').textContent")
        evaluate("state.forward.status.end_at=new Date(Date.now()+3600000).toISOString();render()")
        assert '本期观察窗口已结束' not in evaluate("document.querySelector('#decision').textContent")
        evaluate('state=window._savedStudyState;delete window._savedStudyState;refreshing=false;render()')
        has_forward=evaluate('!!state.forward')
        evaluate("document.querySelector('[data-tab=relations]').click()")
        if has_forward:
            assert evaluate("document.querySelectorAll('[data-pair]').length")==evaluate('state.forward.pairs')
            evaluate("document.querySelector('[data-pair]').click()")
            until('pairDetail !== null')
            assert '完整规则' in evaluate("document.querySelector('#pairDetail').textContent")
            evaluate("document.querySelector('#pairDetail details').open=true")
            evaluate('refresh()')
            assert evaluate("document.querySelector('#pairDetail details').open")
            screenshot('relation-evidence')
        evaluate("document.querySelector('[data-tab=portfolio]').click()")
        assert evaluate("document.querySelectorAll('.account').length")==2
        evaluate("document.querySelector('#demoMode').click()")
        until("mode === 'demo' && state?.mode === 'demo'")
        assert '合成' in evaluate("document.querySelector('#notice').textContent")
        evaluate("document.querySelector('[data-tab=discovery]').click()")
        assert not evaluate("!!document.querySelector('#watch') || !!document.querySelector('#openWorkbench')")
        evaluate("document.querySelector('#tryExample').click()")
        until("document.querySelector('#sheet').open && !!document.querySelector('#detail')")
        # Hold one real demo calculator response behind an edit to the input.
        assert evaluate("!!document.querySelector('#calculate')")
        evaluate("""window.originalCalcFetch=window.fetch;
            window.fetch=(url,...opts)=>String(url).startsWith('/api/quote?')?
            new Promise(resolve=>{window.releaseQuote=()=>resolve(window.originalCalcFetch(url,...opts))}):
            window.originalCalcFetch(url,...opts);
            document.querySelector('#quantity').value='20';
            window.pendingCalc=document.querySelector('#calculate').onclick();
            document.querySelector('#quantity').value='37';
            document.querySelector('#quantity').dispatchEvent(new Event('input'));
            window.fetch=window.originalCalcFetch;
            window.releaseQuote();window.pendingCalc;""")
        until("!document.querySelector('#calculate').disabled")
        assert '37份' not in evaluate("document.querySelector('#calcresult').textContent"),'old quote labelled as the edited quantity'
        evaluate("document.querySelector('#calculate').click()")
        until("document.querySelector('#calcresult').textContent.includes('37份')")
        evaluate("document.querySelector('#closeSheet').click()")
        evaluate("document.querySelector('[data-tab=research]').click()")
        until("document.querySelectorAll('[data-id]').length > 0")
        evaluate("document.querySelector('[data-id]').click()")
        until('detail !== null')
        assert evaluate("!!document.querySelector('[data-archive]')")
        evaluate("document.querySelector('[data-archive=timeline]').click()")
        assert evaluate("document.querySelectorAll('.timeline-item').length > 0")
        evaluate("document.querySelector('#liveMode').click()")
        until("mode === 'live' && state?.mode === 'live'")
        evaluate("document.querySelector('[data-tab=overview]').click()")
        command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
        if evaluate('!!state.run?.discovery'):
            evaluate("document.querySelector('[data-tab=discovery]').click()")
            until("!!document.querySelector('#picks')")
            assert evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth'), 'Discovery mobile overflows'
            time.sleep(.3)
            screenshot('discovery-mobile',False)
            if evaluate("!!document.querySelector('#bridgeReport')"):
                evaluate("document.querySelector('#bridgeReport').click()")
                until("!!document.querySelector('#backDay')")
                assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
                screenshot('bridge-mobile',False)
                if evaluate("!!document.querySelector('#inspectLinks')"):
                    evaluate("document.querySelector('#inspectLinks').click()")
                    until("!!document.querySelector('#ruleLinks h3')")
                    evaluate("document.querySelector('#ruleLinks').scrollIntoView()")
                    assert evaluate("document.querySelector('#sheet').scrollWidth<=document.querySelector('#sheet').clientWidth")
                    screenshot('links-mobile',False)
                evaluate("document.querySelector('#closeSheet').click()")
        time.sleep(.2)
        assert evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth'), 'Mobile page overflows horizontally'
        screenshot('dashboard-mobile')
        assert not errors,errors
        print('PASS: real-data default, source labels, navigation, relation proof, preserved expanded evidence, accounts, demo archive, timeline, completed-window versus paused-state labels, mobile width, and no JS exceptions.')
    finally:
        if ws:
            try:
                command('Browser.close')
            except (websocket.WebSocketException,OSError):
                pass
            ws.close()
        if browser:
            try:browser.wait(timeout=5)
            except subprocess.TimeoutExpired:pass
        for process in (browser,server):
            if process:
                if process.poll() is None:process.terminate()
                try:process.wait(timeout=8)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
