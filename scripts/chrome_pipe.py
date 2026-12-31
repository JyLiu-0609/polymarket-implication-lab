"""Local Chrome debugging over process-owned pipes for isolated dashboard tests."""
import json
import os
import select
import subprocess
import sys
import time


class ChromePipe:
    def __init__(self,reader,writer):
        self.reader=reader
        self.writer=os.fdopen(writer,'wb')
        self.buffer=b''
        self.session=None

    def send(self,value):
        message=json.loads(value)
        if self.session:
            message['sessionId']=self.session
        self.writer.write(json.dumps(message).encode()+b'\0')
        self.writer.flush()

    def recv(self):
        deadline=time.monotonic()+12
        while b'\0' not in self.buffer:
            remaining=deadline-time.monotonic()
            if remaining<=0 or not select.select([self.reader],[],[],remaining)[0]:
                raise TimeoutError('Chrome debugging pipe timed out')
            data=os.read(self.reader,65536)
            if not data:
                raise OSError('Chrome closed its debugging pipe')
            self.buffer+=data
        message,self.buffer=self.buffer.split(b'\0',1)
        return message

    def request(self,identifier,method,params):
        self.send(json.dumps(dict(id=identifier,method=method,params=params)))
        while True:
            result=json.loads(self.recv())
            if result.get('id')==identifier:
                if 'error' in result:
                    raise RuntimeError(result['error'])
                return result['result']

    def close(self):
        try:
            self.writer.close()
        finally:
            os.close(self.reader)


def launch(chrome,profile,url,output):
    if os.name!='posix':
        raise ValueError('the Chrome pipe test requires a POSIX host')
    send_r,send_w=os.pipe()
    recv_r,recv_w=os.pipe()
    # Chrome reserves descriptors 3 and 4. Use a child launcher to leave the
    # parent process and its existing file descriptors untouched.
    launcher=(
        'import fcntl,os,sys;'
        'r,w=map(int,sys.argv[1:3]);'
        'rr,ww=fcntl.fcntl(r,fcntl.F_DUPFD,9),fcntl.fcntl(w,fcntl.F_DUPFD,9);'
        'os.dup2(rr,3);os.dup2(ww,4);os.close(rr);os.close(ww);'
        'os.execv(sys.argv[3],sys.argv[3:])'
    )
    try:
        proc=subprocess.Popen([sys.executable,'-c',launcher,str(send_r),str(recv_w),chrome,
            '--headless=new','--no-first-run','--no-default-browser-check','--no-proxy-server',
            '--remote-debugging-pipe','--user-data-dir='+str(profile),url],
            pass_fds=(send_r,recv_w),stdout=subprocess.DEVNULL,stderr=output)
    except OSError:
        os.close(send_w)
        os.close(recv_r)
        raise
    finally:
        os.close(send_r)
        os.close(recv_w)
    channel=ChromePipe(recv_r,send_w)
    try:
        target=channel.request(100002,'Target.createTarget',{'url':url})['targetId']
        channel.session=channel.request(100003,'Target.attachToTarget',{'targetId':target,'flatten':True})['sessionId']
    except (OSError,ValueError,RuntimeError,KeyError):
        channel.close()
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        raise
    return proc,channel
