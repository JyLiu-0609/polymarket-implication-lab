"""Isolated headless-Chrome project test; never opens a user's browser profile.
Optional: --url http://127.0.0.1:8765 --screenshots local/ui-check
Without --url, starts an empty local lab and checks live/teaching modes offline.
"""
import argparse
import base64
import json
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
p.add_argument('--paper-history', action='store_true', help='Read the public partial diagnostic example in a new temporary store')
args=p.parse_args()
if args.paper_history and args.url:
    p.error('--paper-history is restricted to a disposable local store')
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
            if args.paper_history:
                sys.path[:0] = [str(root), str(root / 'tests')]
                from polyarb.store import Store
                from test_paper_isolation import load_partial_history
                load_partial_history(Store(tmp / 'data'))
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            server=subprocess.Popen([sys.executable,'-m','polyarb','--data-dir',str(tmp/'data'),'serve','--port',str(port)],cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            url=f'http://127.0.0.1:{port}'
        chrome_log=tmp/'chrome-stderr.log'
        with chrome_log.open('wb') as output:
            browser=subprocess.Popen([chrome,'--headless=new','--no-first-run','--no-default-browser-check',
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
        def command(method,params=None):
            global seq
            seq+=1;identifier=seq;ws.send(json.dumps({'id':identifier,'method':method,'params':params or {}}))
            while True:
                r=json.loads(ws.recv())
                if r.get('method')=='Runtime.exceptionThrown':errors.append(r['params'])
                if r.get('id')==identifier:
                    if r.get('error'):raise RuntimeError(r['error'])
                    return r.get('result',{})
        def evaluate(code):
            r=command('Runtime.evaluate',{'expression':code,'returnByValue':True,'awaitPromise':True})
            if r.get('exceptionDetails'):raise AssertionError(r['exceptionDetails'])
            return r.get('result',{}).get('value')
        def until(code):
            for _ in range(100):
                if evaluate(code):return
                time.sleep(.1)
            raise AssertionError('UI wait failed: '+code+' '+str(errors)[:600])
        def screenshot(name,full=True):
            if args.screenshots:
                out=Path(args.screenshots);out.mkdir(parents=True,exist_ok=True)
                data=command('Page.captureScreenshot',{'format':'png','captureBeyondViewport':full})['data']
                (out/(name+'.png')).write_bytes(base64.b64decode(data))
        command('Runtime.enable');command('Page.enable')
        command('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1080,'deviceScaleFactor':1,'mobile':False})
        command('Page.navigate',{'url':url})
        until("typeof state !== 'undefined' && state !== null && !!document.querySelector('#decision h2')")
        assert evaluate('mode')=='live'
        assert '演示' not in evaluate("document.querySelector('#notice').textContent")
        assert evaluate('tab')=='discovery'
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
        if args.paper_history:
            assert evaluate("state.trades.length===0 && state.accounts.length===0")
            assert evaluate("state.held.trades.length===4 && state.held.accounts.length===2")
            assert evaluate("state.held.accounts.every(a=>a.available_cash===null && a.reserved_buffer===null)")
            evaluate("document.querySelector('#paperHeld summary').click()")
            assert '还没有生成模拟成交' not in evaluate("document.querySelector('#workspace').innerText")
            assert '954.8615' in evaluate("document.querySelector('#paperHeld').innerText")
            assert evaluate("document.querySelectorAll('#paperHeld > details').length===4")
            assert evaluate("Array.from(document.querySelectorAll('.account')).every(a=>a.textContent.includes('暂停使用'))")
            evaluate("document.querySelector('#paperHeld details summary').click()")
            assert evaluate("Array.from(document.querySelectorAll('.account')).every(a=>!a.innerText.includes('$0.00'))")
            assert evaluate("document.querySelectorAll('#paperHeld .paper-record').length===4")
            assert evaluate("document.querySelector('#paperHeld .paper-record').innerText.includes('NO 20 份')")
            assert evaluate("document.querySelector('#paperHeld .paper-record').innerText.includes('YES 0 份')")
            assert evaluate("document.querySelector('#paperHeld .paper-record').innerText.includes('1339769')")
            evaluate("document.querySelector('#paperHeld .paper-record details summary').click()")
            assert 'diagnostic_negative_edge_paper_only' in evaluate("document.querySelector('#paperHeld pre').innerText")
            evaluate("document.querySelector('#paperHeld .paper-record details summary').click()")
            evaluate('refresh()')
            until("document.querySelector('#paperHeld[open] details[open]')!==null")
            screenshot('held-history',False)
            command('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
            assert evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth")
            screenshot('held-mobile',False)
            command('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1080,'deviceScaleFactor':1,'mobile':False})
            print('PASS archived diagnostic example, 4 held entries, 0 ordinary entries, separate balances, refresh and mobile.')
        if evaluate("!!portfolioSource().diagnostic?.trades?.length"):
            evaluate("document.querySelector('#paperDiagnostic summary').click()")
            until("document.querySelector('#paperDiagnostic').open")
            assert '不计入普通模拟' in evaluate("document.querySelector('#paperDiagnostic').textContent")
            screenshot('separate-paper',False)
        # Off-screen fixture data must not leak into ordinary balances or totals.
        evaluate("""window._paperState=state; refreshing=true;
          const extra={accounts:[{id:'live:diagnostic:lenient',available_cash:'9.91'}],
            trades:[{id:'isolated',scenario:'lenient',cash_spent:'1.23',unhedged_shares:'9',
                     plan:{diagnostic:true},status:'unhedged_partial'}]};
          state={...state,forward:null,accounts:[],trades:[],diagnostic:extra,held:extra};
          renderPortfolio();""")
        assert evaluate("document.querySelectorAll('.account').length===2")
        assert evaluate("Array.from(document.querySelectorAll('.account')).every(a=>a.textContent.includes('0 笔模拟记录'))")
        assert evaluate("!!document.querySelector('#paperDiagnostic') && !!document.querySelector('#paperHeld')")
        evaluate("document.querySelector('#paperDiagnostic summary').click()")
        assert '9.91' in evaluate("document.querySelector('#paperDiagnostic').innerText")
        assert '暂停' in evaluate("document.querySelector('#paperHeld summary').textContent")
        evaluate("state=window._paperState;delete window._paperState;refreshing=false;render()")
        evaluate("document.querySelector('#demoMode').click()")
        until("mode === 'demo' && state?.mode === 'demo'")
        assert '合成' in evaluate("document.querySelector('#notice').textContent")
        evaluate("document.querySelector('[data-tab=discovery]').click()")
        assert not evaluate("!!document.querySelector('#watch')")
        evaluate("document.querySelector('#tryExample').click()")
        until("document.querySelector('#sheet').open && !!document.querySelector('#detail')")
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
