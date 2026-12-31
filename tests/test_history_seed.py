"""Isolated fixture pins only. Never publish a guest's records or overwrite their DB."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from polyarb.util import digest, dumps
from polyarb.store import Store
from scripts.assemble_orbit_workspace import WORKBENCH
from polyarb.workbench import History
from scripts import replay_repeat_books as study
import test_repeat_books


class HistorySeed(TestCase):
    def setUp(self):
        c=test_repeat_books.RepeatBooks()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.source=c.history.path
        self.dest=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path=self.dest/WORKBENCH
        self.a=c.visit(0,(41,0))
        self.b=c.visit(60)
        self.other=c.visit(120)
        self.sql("INSERT INTO workspace_history_sources VALUES (?,?)",(self.a['id'],'w1'))
        self.sql("INSERT INTO workspace_history_sources VALUES (?,?)",(self.b['id'],'w2'))
        self.sql("INSERT INTO workspace_history_sources VALUES (?,?)",(self.other['id'],'unrelated'))
        # These fixtures are synthetic, unlike the CLI's unchangeable W1/W2 pins.
        self.enterContext(patch.dict(study.PINS,{'w1':digest([self.a]),'w2':digest([self.b])},clear=True))

    def sql(self,query,params=()):
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute(query,params)

    def prepare(self):
        return study.prepare_history(self.source,self.dest)

    def test_fixed_cohorts_only_and_both_decisions_replay(self):
        before=self.source.read_bytes()
        self.prepare()
        self.assertEqual(before,self.source.read_bytes())
        target=History(self.path)
        self.assertEqual(target.browse()['total'],2)
        self.assertEqual(target.browse(priced_only=True)['total'],1)
        self.assertEqual(target.browse(self.other['id'])['total'],0)
        for row,label,expected in [(self.a,'w1','timing_failure'),(self.b,'w2','price')]:
            self.assertEqual(target.browse(row['id'])['rows'][0]['archive_sources'],[label])
            self.assertEqual(target.read(row['id'],include_replay=True)['archive_replay']['state'],expected)
            self.assertEqual(target.read(row['id']),History(self.source).read(row['id']))
        self.assertEqual(self.path.stat().st_mode&0o777,0o600)
        self.assertFalse(self.path.samefile(self.source))

    def test_do_not_honor_partial_or_relabelled_inputs(self):
        self.sql("DELETE FROM workspace_history_sources WHERE label='w1'")
        with self.assertRaises(ValueError):
            self.prepare()
        self.sql("INSERT INTO workspace_history_sources VALUES (?,?)",(self.other['id'],'w1'))
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(self.path.exists())

    def test_unbound_summary_or_identity_stops_whole_import(self):
        self.sql("UPDATE samples SET summary='{}' WHERE id=?",(self.b['id'],))
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_reverify_execution_even_for_a_matching_test_pin(self):
        import json
        self.b['result']['best']['spend']='100000'
        self.sql("UPDATE samples SET body=? WHERE id=?",(dumps(self.b),self.b['id']))
        study.PINS['w2']=digest([json.loads(dumps(self.b))])
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(self.path.exists())

    def test_preexisting_files_symlinks_and_sidecars_are_untouched(self):
        for suffix in ('','-shm','-journal','-wal'):
            with TemporaryDirectory() as tmp:
                old=Path(tmp)/(WORKBENCH+suffix)
                old.write_bytes(b'preserve')
                with self.assertRaises((ValueError,FileExistsError)):
                    study.prepare_history(self.source,old.parent)
                self.assertEqual(old.read_bytes(),b'preserve')
                self.assertEqual(list(old.parent.iterdir()),[old])
        self.path.symlink_to(self.dest/'missing')
        with self.assertRaises((ValueError,FileExistsError)):
            self.prepare()
        self.assertTrue(self.path.is_symlink())

    def test_forbid_collector_and_linked_input(self):
        linked=self.dest/'linked'
        linked.symlink_to(self.source)
        with self.assertRaises(ValueError):
            study.prepare_history(linked,self.dest)
        Store.readonly(self.dest).path.touch()
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(self.path.exists())

    def test_a_concurrent_creation_wins_without_being_replaced(self):
        link=os.link
        def race(source,target):
            self.path.write_bytes(b'created by the Workbench')
            link(source,target)
        with patch('os.link',side_effect=race),self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(self.path.read_bytes(),b'created by the Workbench')
        self.assertEqual(list(self.dest.iterdir()),[self.path])

    def test_batch_receipt_together_does_not_override_exchange_age_or_gap(self):
        d=study.clock_counts([History(self.source).read(r['id']) for r in (self.a,self.b)])
        self.assertEqual((d['visits'],d['same_rest_batch'],d['blocked']),(2,2,1))
        self.assertEqual((d['already_old_at_send'],d['exchange_gap'],d['overlap']),(1,1,1))
        self.assertEqual((d['receipt_gap'],d['request_too_slow'],d['age_or_exchange']),(0,0,1))

    def test_strict_limits_and_arrival_vs_decision(self):
        from types import SimpleNamespace
        # Keep clock checks separate from the archived evidence verification.
        def measured(before,received,decision):
            leg=dict(old_at_send=before>30,old=decision>30,slow=False,future=False)
            return SimpleNamespace(clock=dict(state='timing_failure' if leg['old'] else 'price',
                legs=[leg,leg],age_limit=30,exchange_block=False,receipt_block=False),
                records=[dict(method='POST /books',sent_at=before,received_at=received,
                    raw=dict(timestamp='0'))]*2)
        items=[measured(29,30,30),measured(30,30.1,31),measured(29,30,30.1)]
        rows=[dict(records=i.records) for i in items]
        with patch.object(study,'verify_history_row',side_effect=[dict(archive_replay=i.clock) for i in items]):
            d=study.clock_counts(rows)
        self.assertEqual((d['blocked'],d['already_old_at_send'],d['age_or_exchange']),(2,0,0))
        self.assertEqual((d['first_old_on_receipt'],d['first_old_after_receipt']),(1,1))

    def test_bad_clock_evidence_must_never_count(self):
        saved=History(self.source).read(self.a['id'])
        saved['timing'][0]['age_seconds']=0
        with self.assertRaises(ValueError):
            study.clock_counts([saved])
