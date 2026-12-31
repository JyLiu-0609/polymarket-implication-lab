"""Exercise the private local reader in a disposable Chromium profile. No collector required."""
import argparse
import base64
from itertools import count
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.archive_follow import reopen
from scripts.chrome_pipe import launch


def browser(chrome, path, expected, output):
    with TemporaryDirectory() as profile:
        proc, channel = launch(chrome,profile,'about:blank',subprocess.DEVNULL)
        seq = count(100)
        def call(method,**params):
            return channel.request(next(seq),method,params)

        def js(code):
            result=call('Runtime.evaluate',expression=code,returnByValue=True)
            if 'exceptionDetails' in result:
                raise ValueError('browser_script_failed')
            return result['result'].get('value')

        def screenshot(name):
            if output:
                time.sleep(.15)
                data=call('Page.captureScreenshot',format='png')['data']
                with (output/(name+'.png')).open('xb') as f:
                    f.write(base64.b64decode(data))

        def device(width,height):
            call('Emulation.setDeviceMetricsOverride',width=width,height=height,
                 deviceScaleFactor=1,mobile=width<600)

        def count_rows():
            return js("document.querySelectorAll('.case:not([hidden])').length")

        def filters(key):
            js(f"document.querySelector('[data-key={key}]').click()")

        try:
            call('Network.enable')
            call('Network.setBlockedURLs',urls=['http://*','https://*'])
            device(1310,900)
            call('Page.navigate',url=path.as_uri())
            for _ in range(100):
                if js("document.readyState==='complete' && !!document.querySelector('#visible')"):
                    break
                time.sleep(.05)
            assert js("document.title.includes('Orbit') && !document.querySelector('iframe,form,img')")
            records=[r for r in expected['rounds'] if r['state']=='replayed']
            total=sum(r['requests'] for r in records)
            assert total==count_rows() and expected['sha256'] in js('document.body.textContent')
            if not records:
                assert js("document.body.textContent.includes('没有可复算的轮次')")
                return
            assert js("document.querySelector('#visible').textContent")==f'{total} 条'
            screenshot('overview')
            overall=js("document.querySelector('#coverage').textContent")
            assert '个无向对' in overall
            breakdown={}
            for option in js("[...document.querySelector('#sector').options].slice(1).map(o=>o.value)"):
                js("document.querySelector('#sector').value="+json.dumps(option)+";"
                   "document.querySelector('#sector').dispatchEvent(new Event('change'))")
                assert count_rows()>0 and js("[...document.querySelectorAll('.case:not([hidden])')].every("
                                            "r=>r.dataset.sector===document.querySelector('#sector').value)")
                coverage=js("document.querySelector('#coverage').textContent")
                n=count_rows()
                facet=js("Object.fromEntries([...document.querySelectorAll('button[data-key]')].map("
                         "b=>[b.dataset.key,Number(b.textContent.split(' ').pop())]))")
                assert facet['all']==n, (option,n,facet)
                for key,value in facet.items():
                    filters(key)
                    assert count_rows()==value
                assert facet['priced']+facet['barrier']+facet['no_sync']+facet['other']==n
                filters('priced')
                breakdown[option]=dict(requests=n,recovered=count_rows(),units=coverage,results=facet,
                    recovered_units=js("document.querySelector('#coverage').textContent"))
                if count_rows() and output and not (output/'sector.png').exists():
                    screenshot('sector')
                filters('all')
            assert sum(row['requests'] for row in breakdown.values())==total
            assert sum(row['recovered'] for row in breakdown.values())==sum(r['priced'] for r in records)
            js("document.querySelector('#sector').selectedIndex=0;"
               "document.querySelector('#sector').dispatchEvent(new Event('change'))")
            assert js("document.querySelector('#coverage').textContent")==overall
            js("document.querySelector('input').value='orbit-unmatched-test-001';"
               "document.querySelector('input').dispatchEvent(new Event('input'))")
            assert count_rows()==0 and js("!document.querySelector('#empty').hidden")
            assert js("[...document.querySelectorAll('[data-key]')].every(b=>b.textContent.endsWith(' 0'))")
            js("document.querySelector('input').value=document.querySelector('.pair div').textContent.slice(1);"
               "document.querySelector('input').dispatchEvent(new Event('input'))")
            assert count_rows()>=1
            js("document.querySelector('input').value='';document.querySelector('input').dispatchEvent(new Event('input'))")
            visits={}
            for value in ('first','repeat','all'):
                js("document.querySelector('#visit').value="+json.dumps(value)+";"
                   "document.querySelector('#visit').dispatchEvent(new Event('change'))")
                filters('all')
                if value=='all':
                    assert count_rows()==total
                    continue
                n=count_rows()
                assert n==sum(r[value] for r in records)
                assert js(f"[...document.querySelectorAll('.case:not([hidden])')].every(r=>r.dataset.visit==='{value}')")
                initial=js("document.querySelectorAll('.case:not([hidden])[data-initial-priced=yes]').length")
                final=js("document.querySelectorAll('.case:not([hidden])[data-final-priced=yes]').length")
                if n:
                    assert f'初始有价 {initial} 次 · 跟踪后有价 {final} 次' in js("document.querySelector('#coverage').textContent")
                filters('priced')
                recovered=count_rows()
                assert recovered==js("Number(document.querySelector('[data-key=priced] span').textContent)")
                visits[value]=dict(requests=n,initial=initial,final=final,recovered=recovered)
                if recovered and value=='first':
                    js("document.querySelector('.case:not([hidden]) > summary').click()")
                    assert js("document.querySelector('.case:not([hidden]) .body').textContent.includes('首次取价')")
                    screenshot('first')
                    js("document.querySelector('.case:not([hidden]) > summary').click()")
            assert sum(r['final'] for r in visits.values())==sum(r['recorded_valid'] for r in records)
            assert sum(r['recovered'] for r in visits.values())==sum(r['priced'] for r in records)
            filters('no_sync')
            if count_rows():
                js("document.querySelector('.case:not([hidden]) > summary').click()")
                assert js("document.querySelector('.case:not([hidden]) .body').textContent.includes('卖盘变动')")
                screenshot('updates')
            filters('slow')
            slow=count_rows()
            assert slow==sum(r['rest'].get('over_latency',0) for r in records)
            filters('barrier')
            limits=count_rows()
            assert limits==sum(sum(r['barriers'].values()) for r in records)
            if limits:
                js("document.querySelector('.case:not([hidden]) > summary').click()")
                assert js("document.querySelector('.case[open]:not([hidden]) .body').textContent.includes('共同份额上限')")
                screenshot('constraints')
            comparisons={}
            for key in ('same','changed','offset','unknown'):
                wanted=sum(r['recovery_cost'].get(key,0) for r in records)
                if not js(f"!!document.querySelector('[data-key={key}]')"):
                    assert not wanted
                    continue
                filters(key)
                assert count_rows()==wanted
                comparisons[key]=wanted
                if not wanted:
                    continue
                assert js(f"[...document.querySelectorAll('.case:not([hidden])')].every(row=>"
                          f"row.dataset.cost==='{key}' && row.querySelector('.comparison')"
                          ".textContent.includes('旧卖盘不可用于定价'))")
                js("document.querySelector('.case:not([hidden]) > summary').click()")
                if key=='unknown':
                    assert js("!document.querySelector('.case:not([hidden]) .levels')")
                else:
                    js("document.querySelector('.case:not([hidden]) .levels summary').click()")
                    assert js("document.querySelectorAll('.case[open]:not([hidden]) .levels[open] div').length===2")
                    assert js("document.querySelector('.case[open]:not([hidden]) .levels').textContent.includes('× $')")
                js("document.querySelector('.case:not([hidden])').scrollIntoView({block:'start'})")
                screenshot('compare-'+key)
                js("document.querySelector('.case:not([hidden]) > summary').click()")
            filters('priced')
            priced=count_rows()
            assert sum(comparisons.values())==priced
            assert priced==sum(r['priced'] for r in records)
            if priced:
                js("document.querySelector('.case:not([hidden]) > summary').click()")
                js("document.querySelector('.case:not([hidden]) button.priced').click()")
                assert js("document.querySelector('.case:not([hidden]) output').textContent.includes('两腿费用')")
                assert js("document.querySelectorAll('.case[open]:not([hidden]) .sizes:not([hidden]) tbody tr').length===5")
                js("document.querySelector('.case:not([hidden]) .points button:not(.priced)')?.click()")
                assert js("!document.querySelector('.case:not([hidden]) .points button:not(.priced)') || !document.querySelector('.case[open]:not([hidden]) .sizes:not([hidden])')")
                js("document.querySelector('.case:not([hidden]) button.priced').click()")
                js("document.querySelector('.case:not([hidden]) .rule summary').click()")
                assert js("document.querySelector('.case:not([hidden]) .rule[open] p').textContent.length>0")
                screenshot('cost')
            device(390,844)
            assert js("document.documentElement.scrollWidth<=innerWidth")
            assert js("[...document.querySelectorAll('.scroll')].filter(x=>x.clientWidth).every(x=>x.scrollWidth<=x.clientWidth)")
            js("document.querySelector('.case:not([hidden])')?.scrollIntoView()")
            screenshot('mobile')
            filters('all')
            assert count_rows()==total
            assert js("performance.getEntriesByType('resource').length===0")
            print(json.dumps(dict(rows=total,recovered=priced,barriers=limits,slow=slow,external_assets=0,
                                  units=overall,visits=visits,comparisons=comparisons,sectors=breakdown),ensure_ascii=False))
        finally:
            # Let Chrome finish writing its isolated profile before removing it.
            try:
                if proc.poll() is None:
                    call('Browser.close')
                    proc.wait(timeout=5)
            except (OSError,subprocess.TimeoutExpired):
                pass
            finally:
                channel.close()
                if proc.poll() is None:
                    proc.terminate()
                proc.wait(timeout=8)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('file',type=Path)
    p.add_argument('--sha256',required=True)
    p.add_argument('--screenshots',type=Path,help='new private directory')
    args=p.parse_args()
    chrome=shutil.which('chromium') or shutil.which('google-chrome') or '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
    if args.screenshots:
        args.screenshots.mkdir(mode=0o700)
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/'orbit-follow-test.html'
        result=reopen(args.file,args.sha256,path)
        browser(chrome,path,result,args.screenshots)
