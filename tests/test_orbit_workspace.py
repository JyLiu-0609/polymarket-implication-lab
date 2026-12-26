from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from polyarb.market_catalog import FILE, connection, get, put
from polyarb.research_explorer import nominations
from polyarb.util import dumps
from polyarb.workbench import History
from scripts.assemble_orbit_workspace import assemble


class OrbitWorkspace(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.sources={}
        for label in ('base','leads'):
            folder=self.root/label
            folder.mkdir()
            self.sources[label]=folder

    def row(self, record_id, finished, reason='no_current_independent_proof'):
        return dict(id=record_id,a='101',b='102',finished_at=finished,status='blocked',
                    reason=reason,source='live_public_market_metadata',quantity='2')

    def catalog(self,label,seen,reason):
        with connection(self.sources[label]/FILE) as db:
            db.execute('INSERT INTO markets VALUES(?,?,?,?,?,?,?,?,?)',
                       ('101','Captured title','11','business','eligible','collector_pool',seen,None,b'closed'))
            item=dict(candidate=dict(a='101',b='102',retrieval='example',family='events:11,12'),
                      markets=[dict(id='101',question='First'),dict(id='102',question='Second')],
                      review=dict(reason=reason,status='unreviewed'),as_of=seen)
            db.execute('INSERT INTO nominations VALUES(?,?,?,?,?)',
                       ('same-source-key','business','unreviewed',seen,dumps(item)))
            put(db,'verified_frontier',dict(at=seen))

    def test_workspace_preserves_alternative_reviews_and_saved_study_identity(self):
        self.catalog('base',1,'first view')
        self.catalog('leads',2,'second view')
        earlier=self.row('1'*32,'2026-12-25T09:00:00Z')
        later=self.row('2'*32,'2026-12-25T10:00:00Z')
        for label,sample in [('base',earlier),('leads',later)]:
            History(self.sources[label]/'workbench.sqlite3').save(sample)
        result=assemble(self.root/'out',self.sources,{'verified_frontier':'leads'},self.sources)
        self.assertEqual(result['catalog_rows'],1)
        self.assertEqual(result['candidate_records'],2)
        with connection(self.root/'out'/FILE,readonly=True) as db:
            self.assertEqual(db.execute('SELECT seen FROM markets').fetchone()[0],2)
            self.assertEqual(get(db,'verified_frontier')['at'],2)
            entries=nominations(db)['rows']
            self.assertEqual({nominations(db,key=row['id'])['reason'] for row in entries},
                             {'first view','second view'})
        history=History(self.root/'out'/'workbench.sqlite3')
        self.assertEqual(history.read(earlier['id']),earlier)
        self.assertEqual(history.browse('101',0)['rows'][0]['archive_sources'],['leads'])
        self.assertEqual(history.browse(earlier['id'],0)['total'],1)
        self.assertFalse((self.sources['base']/'workspace.json').exists())
        self.assertEqual(History(self.sources['base']/'workbench.sqlite3').read(),[
            {k:v for k,v in earlier.items() if k!='source'}])

    def test_conflicting_identity_fails_before_exposing_new_workspace(self):
        self.catalog('base',1,'first view')
        item=self.row('1'*32,'2026-12-25T09:00:00Z')
        History(self.sources['base']/'workbench.sqlite3').save(item)
        History(self.sources['leads']/'workbench.sqlite3').save(dict(item,reason='changed'))
        target=self.root/'out'
        with self.assertRaisesRegex(ValueError,'conflicting history record'):
            assemble(target,{'base':self.sources['base']},{},self.sources)
        self.assertFalse(target.exists())

    def test_archived_history_is_not_evicted_by_new_local_studies(self):
        self.catalog('base',1,'first view')
        old=self.row('f'*32,'2026-12-25T01:00:00Z')
        History(self.sources['base']/'workbench.sqlite3').save(old)
        target=self.root/'out'
        assemble(target,{'base':self.sources['base']},{},{'base':self.sources['base']})
        history=History(target/'workbench.sqlite3')
        for seq in range(105):
            history.save(self.row(f'{seq:032x}','2026-12-26T01:00:00Z'))
        self.assertEqual(history.browse('',0)['total'],101)
        self.assertEqual(history.browse('',5)['rows'][0]['id'],old['id'])
        self.assertEqual(history.read(old['id']),old)
