"""Exercise the paper collector on isolated synthetic transports, with a simulated clock."""
from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from polyarb import ledger
from polyarb.continuous import DepthState
from polyarb.demo import DEMO_NOW, DemoClient, fixtures
from polyarb.follow import follow
from polyarb.markets import CLOB
from polyarb.observation_window import read_rounds, replay_cost
from polyarb.pipeline import scan
from polyarb.scout import RollingStore
from polyarb.store import Store
from polyarb.util import digest, load_config, utc


class LocalBooks(DemoClient):
    def catalog(self,run,force=False):
        self.store.put('discovery','catalog',{'new_market_ids':2})
        return dict(super().catalog(run),markets=fixtures()[-2:])

    def books(self,tokens):
        source,errors=super().books(tokens)
        orders={}
        for key,record in source.items():
            record.pop('snapshot_id')
            record.update(source=CLOB,method='POST /books',origin='live',
                          sent_at=self.issued_at,received_at=self.issued_at)
            record['raw']['timestamp']=str(int((self.issued_at-45)*1000))
            record['raw']['asks'][1]['price']='.65'
            record['snapshot_id']=self.store.evidence('book',record)
            orders[key]=record
        self.seed=orders
        return orders,errors


class PublishedClock(TestCase):
    def setUp(self):
        self.prepare()
        self.publish(DEMO_NOW)

    def prepare(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.archive=RollingStore(tmp.name)
        self.archive.put('control','watch',True)
        self.cfg=dict(load_config(),background=True,catalog_mode='sweep',measurement_only=True,
                      discovery_stream_seconds=60,max_book_pairs=1)

    def publish(self,at):
        clock=[at]
        now=lambda:clock[0]
        client=LocalBooks(self.archive)
        client.issued_at=at
        client.http=Mock()
        client.http.get.return_value=[]
        with patch('time.time',side_effect=now), patch('polyarb.pipeline.MarketClient',return_value=client), \
                patch('polyarb.pipeline.paper_choices',return_value=([],[])), \
                patch('polyarb.follow.available',return_value=True), patch('polyarb.follow.Collector') as factory, \
                patch('polyarb.follow.time') as timer:
            run=scan(self.archive,None,self.cfg,paper=True,force=True,defer_publication=True)
            self.assertEqual(run['quote_attempts'],1,(run['eligible_count'],run['quote_reasons']))
            self.assertEqual(run['valid_quotes'],0)
            ledger.transition(self.archive,run['attempt'],run['id'],'following')
            timer.time.side_effect=timer.monotonic.side_effect=now
            timer.sleep.side_effect=lambda delay:clock.__setitem__(0,now()+delay)
            stream=factory.return_value
            stream.fatal=None
            depth=stream.state=DepthState(client.seed)
            depth.reset('connection')
            for i,rest in enumerate(client.seed.values()):
                event=dict(rest['raw'],event_type='book',timestamp=str(int(now()*1000)))
                depth.ingest([event],now(),dict(file='local',seq=i+1,tape_session='local'))
            stream.status=dict(frames=2,reconnects=0)
            stream.capture.side_effect=depth.capture
            stream.snapshot_status.side_effect=lambda at:dict(state='connected',connection_healthy=True,
                    connection_session='connection',updated_at=utc(at))
            report=follow(self.archive,run,self.cfg,paper=True)
            self.assertEqual(report['ticks'],30,report)
            run['stream_observation']=report
            self.archive.finish(run)
        self.reader=Store.readonly(self.archive.directory)
        self.run=self.reader.get('run',run['id'])
        self.c,=[c for c in self.run['candidates'] if 'first_quote' in c]
        self.markets=self.reader.get('run_markets',run['id'])
        self.ticks=[self.reader.get('discovery_tick',f"{run['id']}/{i+1}") for i in range(30)]

    def replay(self,c,markets=None):
        return replay_cost(self.reader,self.run,c,self.markets if markets is None else markets,self.ticks)

    def test_disk_reopen_after_scan_follow_publication(self):
        report=read_rounds(self.reader)['rounds'][0]
        self.assertEqual(report['state'],'recorded',report.get('reason'))
        row,=report['entries']
        self.assertEqual(row['initial'],'stale_book')
        self.assertEqual(row['cost']['state'],'cost_matched',row['cost'])
        self.assertEqual(row['cost']['certificate'],'bound')
        self.assertEqual(row['cost']['clarifications'],'checked_empty')
        self.assertEqual(self.c['status'],'no_positive_size')
        self.assertEqual(self.run['trades_this_run'],[])

    def test_do_not_borrow_the_round_table_for_damaged_decision_links(self):
        for change in ('markets','books','at','missing_leg'):
            with self.subTest(change=change):
                bad=deepcopy(self.c)
                if change=='markets':bad['decision_metadata'].reverse()
                if change=='books':bad['decision_books'].reverse()
                if change=='at':bad['decision_at']+=1
                if change=='missing_leg':bad['decision_metadata'][1]='missing'
                self.assertEqual(self.replay(bad)['state'],'unknown')

    def test_bound_legs_do_not_prove_a_changed_verdict(self):
        bad=deepcopy(self.c)
        bad['review']['certificate']['basis']='another reason'
        bad['review']['certificate_id']=digest(bad['review']['certificate'])
        result=self.replay(bad)
        self.assertEqual(result['state'],'cost_matched')
        self.assertNotEqual(result['certificate'],'bound')

    def test_no_downgrade_when_a_versioned_link_is_erased(self):
        old=deepcopy(self.c)
        for key in ('decision_metadata','decision_books','decision_at'):
            old.pop(key)
        self.assertEqual(self.replay(old)['state'],'unknown')
        legacy={k:v for k,v in self.run.items() if k not in ('code_id','config_id','attempt','publication')}
        old['review'].pop('certificate')
        old['review'].pop('certificate_id')
        replay=replay_cost(self.reader,legacy,old,self.markets,self.ticks)
        self.assertEqual((replay['state'],replay['metadata_source']),('cost_matched','legacy_round'))
        self.assertNotEqual(replay['certificate'],'bound')

    def test_missing_run_table_does_not_erase_a_full_decision(self):
        saved=self.replay(self.c,{})
        self.assertEqual(saved['state'],'cost_matched')
        self.assertEqual(saved['metadata_source'],'decision')
        self.assertEqual(saved['certificate'],'bound')
        self.assertEqual(saved['clarifications'],'checked_empty')

    def test_tampered_policy_or_missing_market_body_cannot_supply_evidence(self):
        changed=deepcopy(self.run)
        changed['config']['max_book_age_seconds']+=1
        replay=replay_cost(self.reader,changed,self.c,self.markets,self.ticks)
        self.assertEqual(replay['state'],'unknown')
        ref=self.c['decision_metadata'][0]
        market=self.reader.get('market',ref)
        self.archive.begin(self.run['id'])
        self.archive.put('market',ref,dict(market,liquidity='changed'))
        self.assertEqual(self.replay(self.c)['state'],'unknown')

    def test_a_newer_certificate_cannot_support_an_earlier_book(self):
        from polyarb.logic import deterministic_review
        a,b=[self.markets[self.c[k]] for k in 'ab']
        bad=deepcopy(self.c)
        bad['review']=deterministic_review(a,b,bad['decision_at']+10)
        self.assertEqual(bad['review']['status'],'proven')
        self.assertNotEqual(self.replay(bad)['certificate'],'bound')
