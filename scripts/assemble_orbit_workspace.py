"""Assemble one new local workspace from read-only catalog and Workbench archives."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.market_catalog import FILE, MAX_BYTES, MAX_ROWS, connection, get, put
from polyarb.util import digest, utc
from polyarb.workbench import ARCHIVE_SCHEMA, SAMPLES_SCHEMA, history_summary, verify_history_row


WORKBENCH = 'workbench.sqlite3'
STUDIES = {'last_experiment','verified_frontier','decision_delay_replay','clause_bridge_comparison'}
CANDIDATE_SOURCES = '''CREATE TABLE workspace_candidate_sources (
    id TEXT, original_key TEXT, label TEXT, PRIMARY KEY(id,label))'''


def source_path(directory, name):
    candidate=directory/name
    if not candidate.is_file() or candidate.is_symlink():
        raise ValueError(f'missing or linked input {name} in {directory.name}')
    return candidate


def add_catalog(out, source, label, *, base):
    counts={}
    counts['tied_market_variants']=0
    rows=source.execute('SELECT * FROM markets')
    for row in rows:
        old=out.execute('SELECT seen,body FROM markets WHERE id=?',(row['id'],)).fetchone()
        if old is not None and old['seen']==row['seen'] and old['body']!=row['body']:
            counts['tied_market_variants']+=1
        out.execute("""INSERT INTO markets VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
        title=excluded.title,ids=excluded.ids,category=excluded.category,status=excluded.status,
        source=excluded.source,seen=excluded.seen,generation=excluded.generation,body=excluded.body
        WHERE excluded.seen>markets.seen""",row)
    counts['markets']=source.execute('SELECT count(*) FROM markets').fetchone()[0]
    counts['candidate_records']=counts['candidate_variants']=0
    for key,sector,status,at,body in source.execute('SELECT * FROM nominations ORDER BY key'):
        stored=out.execute('SELECT body FROM nominations WHERE key=?',(key,)).fetchone()
        effective=key
        if stored is not None and json.loads(stored[0])!=json.loads(body):
            effective=digest([key,json.loads(body)])
            counts['candidate_variants']+=1
        out.execute('INSERT OR IGNORE INTO nominations VALUES (?,?,?,?,?)',(effective,sector,status,at,body))
        out.execute('INSERT INTO workspace_candidate_sources VALUES (?,?,?)',(effective,key,label))
        counts['candidate_records']+=1
    if base:
        out.executemany('INSERT INTO checkpoint VALUES (?,?)',source.execute('SELECT key,body FROM checkpoint'))
        out.executemany('INSERT INTO latest_members VALUES (?,?,?)',source.execute('SELECT * FROM latest_members'))
    return counts


def append_history(out, source, label):
    imported=0
    for ident,summary,body in source.execute('SELECT id,summary,body FROM samples ORDER BY seq'):
        item=json.loads(body)
        if item.get('id')!=ident or not re.fullmatch('[0-9a-f]{32}',ident) or history_summary(item)!=json.loads(summary):
            raise ValueError(f'inconsistent history record in {label}')
        verify_history_row(item)
        seen=out.execute('SELECT body FROM samples WHERE id=?',(ident,)).fetchone()
        if seen is not None and json.loads(seen[0])!=item:
            raise ValueError(f'conflicting history record in {label}')
        out.execute('INSERT OR IGNORE INTO samples (id,summary,body) VALUES (?,?,?)',(ident,summary,body))
        out.execute('INSERT INTO workspace_history_sources VALUES (?,?)',(ident,label))
        imported+=1
    return imported


def assemble(target,catalogs,studies,histories):
    if target.is_symlink():
        raise ValueError('workspace output cannot be a symbolic link')
    target=target.resolve()
    if target.exists() or not 1<=len(catalogs)<=8 or len(histories)>16:
        raise ValueError('use a new workspace and a bounded set of explicit sources')
    if any(not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,31}',key) for key in (*catalogs,*histories)):
        raise ValueError('source labels must be short ASCII IDs')
    for sources in (catalogs,histories):
        directories=[folder.resolve() for folder in sources.values()]
        if len(directories)!=len(set(directories)) or any(target.is_relative_to(folder) for folder in directories):
            raise ValueError('use distinct input directories and a separate output')
    if set(studies)-STUDIES or not set(studies.values())<=catalogs.keys():
        raise ValueError('unknown study or catalog source')
    receipt=dict(kind='local_orbit_workspace',assembled_at=utc(),catalogs={},histories={},study_sources=studies)
    with TemporaryDirectory(dir=target.parent,prefix='.orbit-workspace-') as temporary:
        staged=Path(temporary)/'ready'
        staged.mkdir()
        with connection(staged/FILE) as index:
            index.execute(CANDIDATE_SOURCES)
            for pos,(label,folder) in enumerate(catalogs.items()):
                with connection(source_path(folder,FILE),readonly=True) as source:
                    receipt['catalogs'][label]=add_catalog(index,source,label,base=pos==0)
                    for kind,owner in studies.items():
                        if label==owner:
                            value=get(source,kind)
                            if value is None:
                                raise ValueError(f'{label} has no archived {kind}')
                            put(index,kind,value)
            receipt['catalog_rows'],receipt['catalog_payload_bytes']=index.execute(
                'SELECT count(*),coalesce(sum(length(body)+length(title)+length(ids)+128),0) FROM markets').fetchone()
            receipt['candidate_records']=index.execute('SELECT count(*) FROM nominations').fetchone()[0]
            if receipt['catalog_rows']>MAX_ROWS or receipt['catalog_payload_bytes']>MAX_BYTES:
                raise ValueError('workspace exceeds the market index size limit')
            with closing(sqlite3.connect(staged/WORKBENCH)) as out, out:
                out.execute(SAMPLES_SCHEMA)
                out.execute(ARCHIVE_SCHEMA)
                for label,folder in histories.items():
                    uri=source_path(folder,WORKBENCH).resolve().as_uri()+'?mode=ro'
                    with closing(sqlite3.connect(uri,uri=True,timeout=3)) as source, source:
                        source.execute('BEGIN')
                        receipt['histories'][label]=append_history(out,source,label)
                receipt['history_records']=out.execute('SELECT count(*) FROM samples').fetchone()[0]
            put(index,'workspace_compilation',receipt)
        staged.rename(target)
    return receipt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace',type=Path)
    parser.add_argument('--catalog',nargs=2,action='append',metavar=('LABEL','DIRECTORY'),required=True,
                        help='read-only catalog source; the first owns catalog feed metadata')
    parser.add_argument('--study',nargs=2,action='append',metavar=('CHECKPOINT','LABEL'),default=[],
                        help='choose one source for a complete archived study')
    parser.add_argument('--history',nargs=2,action='append',metavar=('LABEL','DIRECTORY'),default=[])
    args=parser.parse_args()
    for pairs in (args.catalog,args.study,args.history):
        if len(dict(pairs))!=len(pairs):
            parser.error('source and study keys cannot repeat')
    catalogs={label:Path(path) for label,path in args.catalog}
    histories={label:Path(path) for label,path in args.history}
    print(json.dumps(assemble(args.workspace,catalogs,dict(args.study),histories),indent=2))


if __name__=='__main__':
    main()
