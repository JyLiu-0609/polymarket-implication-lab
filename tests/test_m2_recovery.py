import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from polyarb.__main__ import scan_lock
from polyarb.pipeline import scan, export, latest
from polyarb.rotation import history, mark_requested
from polyarb.store import Store
from polyarb.util import Blocked, load_config


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root)
        self.cfg = load_config()

    def test_r5_first_request_survives_without_round(self):
        history(self.store)
        for key in ('before', 'restart'):
            pair = dict(a='a', b='b', family='group')
            mark_requested(Store(self.root), [pair], key)
            self.assertEqual((pair['first_quote'],pair['first_group']), (key=='before',)*2)
        self.assertFalse(self.store.all('scout_round'))
        self.assertEqual(len(self.store.all('request_receipt')), 2)
        first = next(row for row in self.store.all('request_receipt') if row['run']=='before')
        self.assertTrue(first['first_quote'] and first['first_group'])

    def test_r5_restart_has_explicit_incomplete_attempt(self):
        with scan_lock(self.store), patch('polyarb.pipeline.discover', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                scan(self.store,None,self.cfg,demo=True)
        with scan_lock(Store(self.root)):
            self.assertIsNone(latest(self.store))
            states = {row['phase'] for row in self.store.all('round_transition')}
            self.assertTrue({'started','catalog_received','interrupted','recovered'} <= states)

    def test_r7_changed_book_must_fail_export(self):
        result=scan(self.store,None,self.cfg,demo=True,paper=True)
        ref=next(c['book_ids'][0] for c in result['candidates'] if c.get('book_ids'))
        self.store.put('book',ref,dict(invalid=True))
        with self.assertRaisesRegex(Blocked,'evidence'):
            export(self.store,self.root/'out.json')
        self.assertFalse((self.root/'out.json').exists())

    def test_r8_default_capture_files_are_packaged(self):
        from polyarb.util import ROOT, RESOURCES
        for name in ('forward_validation_capture.json','broad_discovery_capture.json'):
            self.assertEqual((ROOT/'data'/name).read_bytes(),(RESOURCES/name).read_bytes())

    def test_snapshot_backup_round_trip_and_tamper(self):
        from polyarb.ledger import backup, code_version
        from polyarb.util import digest
        from polyarb.evidence import verify
        s=self.store
        result=scan(s,None,self.cfg,demo=True,paper=True)
        with s.snapshot() as view:
            before=view.get('latest','run')
            s.put('latest','run',{'id':'next'})
            self.assertEqual(latest(view)['id'],result['id'])
        s.put('latest','run',before)
        backup(self.root,self.root/'backup')
        with self.assertRaises(FileExistsError):
            backup(self.root,self.root/'backup')
        copy=Store.readonly(self.root/'backup')
        self.assertEqual(copy.accounts(),s.accounts())
        p=self.root/'proof.json'
        export(copy,p)
        original=json.loads(p.read_text())
        self.assertEqual(verify(original)['cash_checks'],2)
        for key in ('books','run','execution_metadata','trades','plans','markets','timeline'):
            with self.subTest(missing=key),self.assertRaisesRegex(Blocked,'manifest'):
                verify({k:v for k,v in original.items() if k!=key})
        original.pop('manifest')
        self.assertEqual(original['run']['code_id'],code_version())
        original['run']['code_id']='other'
        with self.assertRaisesRegex(Blocked,'incompatible'):
            verify(dict(original,manifest=digest(original)))

    def test_rollover_is_visible_and_one_daily_negative_is_pinned(self):
        from polyarb.scout import RollingStore
        from polyarb.survey import report
        from polyarb.util import utc, epoch
        s=RollingStore(self.root)
        end='2026-12-22T15:59:59+00:00'
        published=epoch('2026-12-22T16:00:01+00:00')
        revisions=[]
        for i in range(1,4):
            run=f'live-{i:012x}'
            s.begin(run)
            c=dict(id='pair',a='a',b='b',family='group',first_quote=i==1,
                   question_a='A',question_b='B',status='quote_blocked',quote_error='stale_book')
            r=dict(id=run,coverage=dict(first_quotes=int(i==1),repeat_quotes=int(i!=1),quoted_groups=1,first_groups=0),
                   discovery={'catalog':{'new_market_ids':0}},finished_at=end,valid_quotes=0,
                   positive_snapshot_quotes=0,trades_this_run=[],candidates=[c],config=self.cfg)
            s.put('book',run,{'i':i})
            with patch('time.time',return_value=published+i):
                s.finish(r,keep=1)
            daily=report(s,'2026-12-22')
            self.assertEqual(daily['rounds'],i)
            self.assertEqual(len(daily['late_rounds']),i)
            revisions.append(daily['revision_id'])
        self.assertEqual(len(set(revisions)),3)
        self.assertEqual(s.get('book','live-000000000001'),{'i':1})
        self.assertIsNone(s.get('book','live-000000000002'))
        self.assertTrue(s.get('eviction','live-000000000002'))
        self.assertEqual(report(s,'2026-12-23')['rounds'],0)

    def test_hard_exit_with_wal_and_locked_restart(self):
        import sys, subprocess
        from polyarb.ledger import audit
        from polyarb.util import dec
        code = """
import os,sys
from polyarb.store import Store
from polyarb.rotation import history,mark_requested
from polyarb import ledger
from polyarb.__main__ import scan_lock
from polyarb.pipeline import scan
from polyarb.util import load_config
from unittest.mock import patch
s=Store(sys.argv[1])
cfg=load_config()
fault=sys.argv[2]
emit=s.event
def fail(run,stage,value):
    emit(run,stage,value)
    if stage==fault: os._exit(73)
s.event=fail
with scan_lock(s):
    if fault=='requested':
        history(s)
        aid=ledger.begin(s,'once',cfg)
        mark_requested(s,[dict(a='a',b='b',family='group')],'once')
        os._exit(73)
    if fault=='before_daily':
        from polyarb.scout import RollingStore
        s=RollingStore(s.directory)
        result=scan(s,None,cfg,demo=True,paper=True,defer_publication=True)
        result['coverage'].update(first_quotes=0,repeat_quotes=0,first_groups=0,quoted_groups=0)
        result['discovery']={'catalog':{'new_market_ids':0}}
        with patch('polyarb.ledger.publish',side_effect=lambda *args:os._exit(73)):
            s.finish(result)
    else:
        scan(s,None,cfg,demo=True,paper=True)
"""
        for fault,n in (('discovered',0),('requested',0),('planned',0),('paper_execution',1),('before_daily',2)):
            with self.subTest(fault=fault):
                target=self.root/fault
                process=subprocess.run([sys.executable,'-c',code,str(target),fault],timeout=20)
                self.assertEqual(process.returncode,73)
                s=Store(target)
                self.assertFalse(s.all('scout_round'))
                self.assertIsNone(latest(s))
                cash=s.accounts()
                self.assertEqual(len(s.trades()),n)
                with scan_lock(s):
                    with self.assertRaisesRegex(Blocked,'another_scan'):
                        with scan_lock(Store(target)):
                            self.fail()
                    self.assertEqual(len(audit(s)['interrupted']),1)
                    self.assertEqual(audit(s)['first_pairs'],int(fault=='requested'))
                    self.assertEqual(s.accounts(),cash)
                    if fault!='requested':
                        scan(s,None,self.cfg,demo=True,paper=True)
                        self.assertEqual(len(s.trades()),2)
                        repeat=s.accounts()
                        scan(s,None,self.cfg,demo=True,paper=True)
                        self.assertEqual(s.accounts(),repeat)
                        self.assertEqual(len(s.trades()),2)
                with scan_lock(s):
                    self.assertEqual(len(audit(s)['interrupted']),1)
