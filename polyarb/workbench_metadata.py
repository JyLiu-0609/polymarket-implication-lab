"""Bounded recovery for the public Workbench's version and clarification reads."""
from http.client import IncompleteRead, RemoteDisconnected
import socket
import ssl
from threading import Lock
import time
from urllib.error import URLError

from .http import CurlTransportError, Http, HttpStatusError
from .markets import GAMMA
from .util import Blocked, utc


_ENDPOINTS = {GAMMA+'/markets/keyset':'market_rules', GAMMA+'/market-clarifications':'clarifications'}
_RETRYABLE = {'timeout','connection_closed','temporary_dns'}
_CURL_ERRORS = {28:'timeout', 52:'connection_closed', 55:'connection_closed', 56:'connection_closed'}


def outcome(error):
    cause=error.__cause__ or error
    if isinstance(cause,HttpStatusError):
        return f'http_{cause.status}'
    if isinstance(cause,CurlTransportError):
        return _CURL_ERRORS.get(cause.code,'transport_error')
    if isinstance(cause,URLError):
        cause=cause.reason
    if isinstance(cause,TimeoutError):
        return 'timeout'
    if isinstance(cause,(RemoteDisconnected,IncompleteRead,ConnectionResetError,
                         ConnectionAbortedError,BrokenPipeError,ssl.SSLEOFError)):
        return 'connection_closed'
    if isinstance(cause,socket.gaierror) and cause.errno==socket.EAI_AGAIN:
        return 'temporary_dns'
    return 'request_failed'


class WorkbenchMetadataHttp(Http):
    def __init__(self,cfg,*,stopped=lambda:False):
        super().__init__(cfg)
        self.recovery=Http({**cfg,'request_timeout_seconds':2,'retries':0})
        self.stopped=stopped
        self.metadata_reads=[]
        self._lock=Lock()
        self._retry_available=True

    def disable_recovery(self):
        with self._lock:
            self._retry_available=False

    def _reserve_recovery(self):
        if self.stopped():
            return False
        with self._lock:
            if not self._retry_available:
                return False
            self._retry_available=False
            return True

    def get(self,base,params=None,ttl=0):
        if base not in _ENDPOINTS:
            return super().get(base,params,ttl)
        params=params or {}
        selected=params.get('id',params.get('market_id'))
        ids=selected if isinstance(selected,list) else [selected]
        for attempt,reader in ((1,super().get),(2,self.recovery.get)):
            if attempt==2 and self.stopped():
                raise Blocked('emergency_stop')
            began=time.monotonic()
            entry={'stage':_ENDPOINTS[base],'market_ids':ids,'started_at':utc(),'attempt':attempt}
            try:
                result=reader(base,params,ttl)
                entry['state']='ok'
                return result
            except (Blocked,IncompleteRead) as error:
                state=entry['state']=outcome(error)
                if attempt!=1 or state not in _RETRYABLE or not self._reserve_recovery():
                    if isinstance(error,Blocked):
                        raise
                    raise Blocked('request_failed:'+base+':'+state) from error
            finally:
                entry['elapsed_seconds']=round(time.monotonic()-began,3)
                with self._lock:
                    self.metadata_reads.append(entry)
