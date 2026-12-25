import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from polyarb.util import epoch, load_config
from polyarb.workbench import History, sample
from test_workbench import TestClient


AT='2026-12-25T15:21:00Z'
FIXTURE=Path(__file__).parent/'fixtures'/'orbit_creation_deadline.json'


class CreationDeadline(TestCase):
    def study(self, forward, changed=False):
        early,late=json.loads(FIXTURE.read_text())
        if changed:
            early['description']=early['description'].replace('between market creation','between market opening')
        a,b=(early,late) if forward else (late,early)
        client=TestClient(a,b,{})
        with patch('polyarb.certificates.utc',return_value=AT):
            row=sample(a['id'],b['id'],20,load_config(),client,
                       clock=lambda:epoch(AT),rules_only=True)
        self.assertFalse(client.book_requests)
        self.assertEqual(row['records'],[])
        self.assertIsNone(row['result'])
        with TemporaryDirectory() as tmp:
            history=History(Path(tmp)/'workbench.sqlite3')
            history.save(row)
            self.assertEqual(history.read(row['id'])['review'],row['review'])
        return row

    def test_broader_earlier_creation_covers_forward_but_still_requires_review(self):
        row=self.study(True)
        self.assertEqual(row['reason'],'manual_deadline_review_pending')
        m=row['review']['certificate']['measurement']
        self.assertEqual(m['window_start_basis'],'market_creation')
        self.assertEqual(m['eligible_from'],'2026-12-23T17:49:37.833406Z')
        self.assertEqual(m['broad_created_before_narrow_seconds'],0.295886)

    def test_reverse_rejected_with_a_hypothetical_arrest_between_cutoffs(self):
        row=self.study(False)
        self.assertEqual(row['reason'],'manual_deadline_reverse_direction')
        self.assertIn('May 1, 2027',row['review']['counterexample_attempt'])
        self.assertIn('pays 0',row['review']['counterexample_attempt'])

    def test_changed_creation_clause_does_not_inherit_review(self):
        self.assertEqual(self.study(True,changed=True)['reason'],'manual_deadline_market_changed')
