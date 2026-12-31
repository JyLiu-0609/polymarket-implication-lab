from __future__ import annotations
import json
import os
import random
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode
from .util import Blocked, digest, utc

class CurlTransportError(Blocked):
    def __init__(self, code):
        super().__init__('curl_transport_error:'+str(code))
        self.code=code


class HttpStatusError(Blocked):
    def __init__(self,status):
        super().__init__(f'HTTP {status}')
        self.status=status


class Http:
    def __init__(self, cfg, store=None):
        self.cfg, self.store = cfg, store

    def request(self, url, data=None, headers=None, ttl=0):
        key = digest([url, data])
        if ttl and self.store:
            cached = self.store.get('http', key)
            if cached and time.time() - cached['at'] < ttl:
                return cached['value']
        last = None
        for attempt in range(self.cfg['retries'] + 1):
            start = time.time()
            try:
                value, status = self._request(url, data, headers or {})
                if self.store:
                    self.store.event('connection', 'http', {'url':url, 'at':utc(), 'status':status, 'latency_seconds':time.time()-start, 'attempt':attempt})
                    if ttl:
                        self.store.put('http', key, {'at':time.time(), 'value':value})
                return value
            except (OSError, ValueError, urllib.error.URLError) as exc:
                last = exc
                # Never log headers, model prompt, secrets, or a full error body.
                if self.store:
                    self.store.event('connection', 'http_error', {'url':url, 'at':utc(), 'error':str(exc)[:200], 'attempt':attempt})
                if 'HTTP 403' in str(exc) or 'HTTP 404' in str(exc) or 'HTTP 422' in str(exc):
                    break
                if attempt < self.cfg['retries']:
                    time.sleep(min(4, 0.5 * 2**attempt) + random.random() * .1)
        raise Blocked('request_failed:' + url.split('?')[0] + ':' + str(last)[:160]) from last

    def _request(self, url, data, headers):
        h = {'User-Agent':'ImplicationLab/1.0 (public market research)', 'Accept':'application/json', **headers}
        body = None if data is None else json.dumps(data).encode()
        if body is not None:
            h['Content-Type'] = 'application/json'
        if os.environ.get('POLYARB_HTTP_TRANSPORT') != 'curl':
            try:
                req = urllib.request.Request(url, body, h)
                with urllib.request.urlopen(req, timeout=self.cfg['request_timeout_seconds']) as response:
                    return json.loads(response.read()), response.status
            except urllib.error.HTTPError as e:
                raise HttpStatusError(e.code) from e
            except (ssl.SSLCertVerificationError, urllib.error.URLError) as e:
                # Native curl on macOS can use the OS certificate store. TLS stays on.
                if not isinstance(getattr(e, 'reason', e), ssl.SSLCertVerificationError):
                    raise
        # Headers go through stdin, so API keys never appear in a process listing.
        def q(s):
            return str(s).replace('\\', '\\\\').replace('"', '\\"').replace('\r', '').replace('\n', '')
        lines = ['http1.1', 'url = "' + q(url) + '"', 'silent', 'show-error', 'max-time = ' + str(self.cfg['request_timeout_seconds']), 'write-out = "\\n%{http_code}"']
        lines.extend('header = "' + q(k + ': ' + v) + '"' for k,v in h.items())
        if body is not None:
            lines += ['request = "POST"', 'data-binary = "' + q(body.decode()) + '"']
        try:
            r = subprocess.run(['curl', '--config', '-'], input='\n'.join(lines), capture_output=True, text=True, timeout=self.cfg['request_timeout_seconds']+3)
        except subprocess.TimeoutExpired as e:
            raise Blocked('curl_process_timeout') from e
        except FileNotFoundError as e:
            raise Blocked('TLS_trust_error: configure SSL_CERT_FILE or install curl') from e
        if r.returncode:
            raise CurlTransportError(r.returncode)
        content, _, code = r.stdout.rpartition('\n')
        status = int(code)
        if status >= 400:
            raise HttpStatusError(status)
        return json.loads(content), status

    def get(self, base, params=None, ttl=0):
        url = base + ('?' + urlencode(params, doseq=True) if params else '')
        return self.request(url, ttl=ttl)
