import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from polyarb.cloud import active_directory,new_study,study_complete,main
from polyarb.store import Store
from polyarb.util import Blocked,atomic_json

class CloudTests(unittest.TestCase):
    def test_no_credential_no_paid_or_network_action(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'POLYARB_DATA_DIR':d},clear=True):
            with self.assertRaisesRegex(Blocked,'DASHBOARD_PASSWORD'):
                main()
            self.assertFalse((Path(d)/'cloud_status.json').exists())
    def test_study_selection_persists_and_blocks_path_escape(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve();self.assertEqual(active_directory(root),root/'forward')
            name=new_study(root);atomic_json(root/'cloud_status.json',{'active_study':name})
            directory=active_directory(root)
            self.assertEqual(directory,root/name/'forward')
            Store(directory).put('forward','schedule',{'end_epoch':100})
            self.assertFalse(study_complete(directory,99));self.assertTrue(study_complete(directory,100))
            atomic_json(root/'cloud_status.json',{'active_study':'../outside'})
            with self.assertRaisesRegex(Blocked,'outside_persistent_root'):
                active_directory(root)
    def test_blueprint_has_one_paid_service_and_disk(self):
        root=Path(__file__).resolve().parent.parent
        cfg=json.loads((root/'render.yaml').read_text());service=cfg['services'][0]
        self.assertEqual(len(cfg['services']),1)
        self.assertEqual(service['numInstances'],1)
        self.assertEqual(service['disk']['mountPath'],'/var/data')
        self.assertEqual(service['disk']['sizeGB'],3)
        self.assertNotEqual(service['plan'],'free')
        env={x['key']:x for x in service['envVars']}
        self.assertTrue(env['DASHBOARD_PASSWORD']['generateValue'])
        self.assertEqual(service['autoDeployTrigger'],'off')

    def test_supervisor_reuses_study_after_process_restart(self):
        from unittest.mock import Mock
        import signal
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve();relative=new_study(root)
            atomic_json(root/'cloud_status.json',{'active_study':relative})
            fs=Store(root/relative/'forward');(fs.directory/'cohort.json').write_text('{}')
            fs.put('forward','schedule',{'end_epoch':10**12})
            handlers={};children=[]
            def spawn(args,**kwargs):
                child=Mock();child.poll.return_value=None;child.wait.return_value=0;child.pid=100+len(children)
                children.append((args,child));return child
            def register(sig,callback):handlers[sig]=callback
            def pause(seconds):handlers[signal.SIGTERM](signal.SIGTERM,None)
            with patch.dict(os.environ,{'POLYARB_DATA_DIR':d,'DASHBOARD_PASSWORD':'test-only'},clear=True),patch('polyarb.cloud.subprocess.Popen',side_effect=spawn),patch('polyarb.cloud.signal.signal',side_effect=register),patch('polyarb.cloud.time.sleep',side_effect=pause):
                main()
            state=json.loads((root/'cloud_status.json').read_text())
            self.assertEqual(state['active_study'],relative)
            commands=[args for args,_ in children]
            self.assertEqual(len(commands),2)
            self.assertTrue(any('run' in args and 'forward' in args for args in commands))
            self.assertFalse(any('prepare' in args for args in commands))
            self.assertEqual(fs.get('forward','schedule')['end_epoch'],10**12)
            self.assertEqual(state['state'],'stopped')

    def test_external_dashboard_fails_closed_without_password(self):
        from polyarb.web import serve
        from polyarb.util import load_config
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True):
            with self.assertRaisesRegex(Blocked,'external_dashboard_requires'):
                serve(d,load_config(),8765,'0.0.0.0',True)
