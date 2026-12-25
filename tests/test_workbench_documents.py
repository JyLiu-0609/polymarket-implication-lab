from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from polyarb.logic import deterministic_review
from polyarb.util import Blocked, epoch, load_config
from polyarb.workbench import History, sample
import test_workbench


PDF_FIXTURE = b'%PDF-1.4\nsynthetic attachment payload\n'
AT = '2026-12-25T12:00:00+00:00'


class WorkbenchDocumentTests(TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory())
        self.history=History(Path(folder)/'workbench.sqlite3')
        self.cfg=load_config()
        self.a, self.b = json.loads(Path(__file__).with_name('anduril_rule_pair.json').read_text())
        self.a['_fetched_at'] = self.b['_fetched_at'] = AT
        self.client = test_workbench.TestClient(self.a, self.b, {})
        self.stamp = epoch(AT)
        self.enterContext(patch('polyarb.certificates.utc',return_value=AT))
        self.fetch=self.enterContext(patch('polyarb.workbench.fetch_document',create=True,return_value=PDF_FIXTURE))
        if find_spec('polyarb.rule_documents') is not None:
            self.enterContext(patch('polyarb.rule_documents.PDF_SHA256',sha256(PDF_FIXTURE).hexdigest()))

    def sample(self, left=None, right=None, **options):
        return sample(left or self.a['id'],right or self.b['id'],20,self.cfg,
                      self.client,clock=lambda:self.stamp,**options)

    def test_exact_official_document_advances_rule_review_and_is_saveable(self):
        row=self.sample()
        self.assertEqual(row['reason'],'rule_document_review_pending')
        self.assertEqual(row['review']['status'],'needs_review')
        document=row['rule_document']
        self.assertEqual(document['sha256'],sha256(PDF_FIXTURE).hexdigest())
        self.assertEqual(row['review']['certificate']['measurement']['document_sha256'],document['sha256'])
        self.assertEqual(row['review']['certificate']['measurement']['document_cutoff_a'],
                         '2027-07-04T23:59:00-04:00')
        self.assertEqual(row['review']['certificate']['measurement']['document_cutoff_b'],
                         '2028-01-04T23:59:00-05:00')
        self.assertEqual(self.client.book_requests,0)
        self.fetch.assert_called_once_with()
        self.history.save(row)
        self.assertEqual(self.history.read(row['id'])['rule_document'],document)
        self.assertEqual(deterministic_review(self.a,self.b,self.stamp)['status'],'needs_review')

    def test_reverse_has_concrete_zero_payout_counterexample(self):
        row=self.sample(self.b['id'],self.a['id'])
        self.assertEqual(row['reason'],'rule_document_reverse_direction')
        self.assertEqual(row['review']['status'],'rejected')
        self.assertIn('pays 0',row['review']['counterexample_attempt'])
        self.assertEqual(self.client.book_requests,0)

    def test_changed_document_and_fetch_failure_do_not_use_the_old_rule(self):
        self.fetch.return_value = PDF_FIXTURE + b'changed'
        row=self.sample()
        self.assertEqual(row['reason'],'rule_document_changed')
        self.assertNotIn('rule_document',row)
        self.fetch.side_effect = Blocked('rule_document_unavailable')
        self.assertEqual(self.sample()['reason'],'rule_document_unavailable')
        self.assertEqual(self.client.book_requests,0)

    def test_wrong_identity_and_changed_market_block_before_document_request(self):
        original=self.b['events']
        self.b['events']=[dict(id='999')]
        self.assertEqual(self.sample()['reason'],'rule_document_market_changed')
        self.b['events']=original
        self.b['description']+=' A changed rule.'
        self.assertEqual(self.sample()['reason'],'rule_document_market_changed')
        self.assertEqual(self.client.book_requests,0)
        self.fetch.assert_not_called()

    def test_history_rejects_altered_attachment_or_injected_quote(self):
        from copy import deepcopy
        from base64 import b64encode
        row=self.sample()
        for index,patches in enumerate((
            {'rule_document':{**row['rule_document'],'pdf_base64':b64encode(PDF_FIXTURE+b'edit').decode()}},
            {'result':{'decision':'positive_conditional_quote'}},
            {'review':{**row['review'],'status':'proven'}},
            {'reason':'positive_conditional_quote'},
            {'rule_document':None},
        )):
            with self.subTest(patches=patches):
                spoiled={**deepcopy(row),**patches,'id':f'{index:032x}'}
                self.history.save(spoiled)
                with self.assertRaisesRegex(Blocked,'rule_document_history_mismatch'):
                    self.history.read(spoiled['id'])

    def test_stop_during_attachment_check_keeps_market_as_unpriced(self):
        check=iter((False,True))
        row=self.sample(stopped=lambda:next(check))
        self.assertEqual(row['reason'],'emergency_stop')
        self.assertNotIn('rule_document',row)
        self.assertEqual(self.client.book_requests,0)

    def test_curl_receipt_requires_200_and_has_fixed_scope(self):
        from subprocess import CompletedProcess
        from polyarb.rule_documents import PDF_URL, fetch_document
        with patch('polyarb.rule_documents.subprocess.run') as run:
            run.return_value=CompletedProcess([],0,PDF_FIXTURE+b'\n200')
            self.assertEqual(fetch_document(),PDF_FIXTURE)
            argv=run.call_args.args[0]
            self.assertEqual(argv[-1],PDF_URL)
            self.assertEqual(argv[1],'--disable')
            self.assertNotIn('--location',argv)
            run.return_value=CompletedProcess([],0,b'\n302')
            with self.assertRaisesRegex(Blocked,'rule_document_unavailable'):
                fetch_document()
