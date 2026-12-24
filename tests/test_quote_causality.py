"""A recorded order book must have been available at the decision time."""
from dataclasses import replace
from decimal import Decimal
import unittest

import test_pricing as pricing
from polyarb.pricing import fresh, quote, size_curve
from polyarb.util import Blocked


class QuoteCausality(unittest.TestCase):
    setUp = pricing.PricingTests.setUp

    def test_received_after_decision_cannot_generate_positive_curve(self):
        late = replace(self.bb, received=self.now+0.5)
        with self.assertRaisesRegex(Blocked, '^book_received_after_decision$'):
            size_curve(self.a,self.b,self.ba,late,self.now,self.cfg)
        with self.assertRaisesRegex(Blocked, '^book_received_after_decision$'):
            quote(self.a,self.b,self.ba,late,Decimal('20'),self.now,self.cfg)

    def test_websocket_depth_cannot_be_used_before_receipt(self):
        late = replace(self.bb, sent=self.now+0.25, received=self.now+0.25,
                       request_latency_measured=False)
        with self.assertRaisesRegex(Blocked, '^book_received_after_decision$'):
            fresh([self.ba,late],self.now,self.cfg)

    def test_waiting_does_not_cure_exchange_timestamp_from_after_receipt(self):
        bad = replace(self.bb, exchange=self.now+2.5)
        other = replace(self.ba, exchange=self.now+1)
        with self.assertRaisesRegex(Blocked, '^future_book_timestamp_or_clock_skew$'):
            fresh([other,bad],self.now+4,self.cfg)

    def test_nonfinite_decision_rejected_even_for_valid_books(self):
        for when in (float('nan'),float('inf'),float('-inf')):
            with self.subTest(when=when),self.assertRaisesRegex(Blocked,'^invalid_decision_timestamp$'):
                fresh([self.ba,self.bb],when,self.cfg)

    def test_receipt_at_decision_and_external_tolerance_still_pass(self):
        a,b = (replace(book, exchange=self.now+2.0) for book in (self.ba,self.bb))
        fresh([a,b],self.now,self.cfg)
        self.assertEqual(size_curve(self.a,self.b,self.ba,self.bb,self.now,self.cfg)['decision'],
                         'positive_conditional_quote')
