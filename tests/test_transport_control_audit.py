from unittest import TestCase

from scripts.summarize_quote_transports import fixed_control


PLAN = dict(seconds=120,interval=60,cases=[{'market':'7'}])
SUMMARY = dict(outcome='clock_discontinuity',rounds=1,planned_rounds=2,
               planned_seconds=120,interval_seconds=60,pairs=[['7','7']],
               started='2026-12-25T15:00:00Z',ended='2026-12-25T15:00:45Z')


def row(rest, websocket, seconds=5, slot=0):
    return {'pair':['7','7'],'slot':slot,'elapsed_seconds':seconds,
            'results':{'rest':rest,'websocket':websocket}}


def book(status, ages=None):
    return dict(status=status,**({'ages':ages} if ages is not None else {}))


class TransportControlAudit(TestCase):
    def test_counts_unknown_slots_and_reports_same_exchange_timestamp(self):
        rows=[row(book('stale_book',[400.,400.]),book('stale_book',[400.,400.]))]
        out=fixed_control(PLAN,SUMMARY,rows)['markets']['7']
        self.assertEqual((out['planned'],out['observations'],out['unobserved']),(2,1,1))
        counts=out['counts']
        self.assertEqual((counts['both_arms_have_timestamps'],counts['both_arms_same_exchange_timestamps']),(1,1))
        self.assertEqual(counts['websocket_priced'],0)
        self.assertEqual(out['statuses']['rest'],{'stale_book':1})

    def test_priceability_can_move_in_either_direction_and_is_not_profit(self):
        rows=[row(book('waiting_for_depth'),book('no_positive_size',[1.,1.])),
              row(book('positive_conditional_quote',[2.,2.]),book('asynchronous_books',[3.,6.]),65,1)]
        out=fixed_control(PLAN,dict(SUMMARY,rounds=2),rows)['markets']['7']
        counts=out['counts']
        self.assertEqual((counts['websocket_only_priced'],counts['rest_only_priced']),(1,1))
        self.assertEqual((counts['websocket_positive'],counts['rest_positive']),(0,1))

    def test_rejects_duplicate_unregistered_and_mistimed_rows(self):
        sample=row(book('book_unavailable'),book('waiting_for_depth'))
        for rows in ([sample,sample],[dict(sample,pair=['8','8'])],[dict(sample,elapsed_seconds=60.)]):
            with self.subTest(rows=rows),self.assertRaises(ValueError):
                fixed_control(PLAN,SUMMARY,rows)
        with self.assertRaises(ValueError):
            fixed_control(PLAN,dict(SUMMARY,ended=None),[sample])

    def test_replay_cannot_join_two_observations_across_a_missing_slot(self):
        from scripts.summarize_quote_transports import eligible_intervals

        rows=[dict(at=f'2026-12-25T15:0{i}:02Z',slot=i) for i in (0,2,3)]
        metadata=[dict(received_at='2026-12-25T15:00:00Z',markets={'7':{}})]
        _,eligible=eligible_intervals(rows,metadata,dict(interval_seconds=60),dict(catalog_ttl_seconds=300))
        self.assertEqual(list(eligible),[2])
