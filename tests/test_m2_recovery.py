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
