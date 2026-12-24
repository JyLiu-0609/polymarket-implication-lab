"""Real subprocess checks for the daytime controller. No model calls."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from scripts import engine_loop as e


class WorkdayProcess(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def test_unread_input_does_not_escape_the_process_deadline(self):
        started = time.monotonic()
        with self.assertRaisesRegex(e.Reject, '^timeout$'):
            e.bounded([sys.executable, '-B', '-c', 'import time; time.sleep(2)'],
                      self.home, 0.15, stdin='x' * (2 * 1024 * 1024))
        self.assertLess(time.monotonic() - started, 1.5)

    def test_full_input_and_eof_reach_a_normal_command(self):
        payload = '角色资料\n' * 28000
        argv = [sys.executable, '-B', '-c',
                'import sys; data=sys.stdin.buffer.read(); print(len(data)); print(data[-1])']
        rc, out, err = e.bounded(argv, self.home, 3, stdin=payload)
        self.assertEqual(rc, 0)
        self.assertEqual(err, '')
        self.assertEqual(out.splitlines(), [str(len(payload.encode())), '10'])

    def test_lock_survives_control_process_exit_until_child_finishes(self):
        child = """
from pathlib import Path
import sys,time
root=Path(sys.argv[1])
(root/'ready').touch()
for i in range(240):
    if (root/'release').exists():
        break
    time.sleep(0.025)
"""
        outer = """
from pathlib import Path
import os,subprocess,sys,time
from scripts import engine_loop as e
root=Path(sys.argv[1])
with e.locked(root) as fd:
    subprocess.Popen([sys.executable,'-B','-c',sys.argv[2],str(root)],
                     pass_fds=(fd,),start_new_session=True,stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    for i in range(120):
        if (root/'ready').exists():
            os._exit(23)
        time.sleep(0.025)
    os._exit(24)
"""
        result = subprocess.run([sys.executable, '-B', '-c', outer, str(self.home), child],
                                cwd=e.ROOT, timeout=6, capture_output=True)
        self.assertEqual(result.returncode, 23, result.stderr.decode())
        try:
            with self.assertRaisesRegex(e.Reject, 'already running'):
                with e.locked(self.home):
                    self.fail('concurrent dispatch acquired the working tree lock')
        finally:
            (self.home/'release').touch()
        deadline = time.monotonic() + 3
        while True:
            try:
                with e.locked(self.home):
                    break
            except e.Reject:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.025)
