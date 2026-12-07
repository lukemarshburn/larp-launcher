# Larp Launcher - GNU GPL v3; see LICENSE.
# The Connected Storage calls (list, manifest, atom download, lock, block upload, commit, savedgames update) follow
# Save Garage's engine/xbox_cloud/storage.py and uploads.py by LotteWS (GPL-3.0), which players tested on Xbox Series.
"""GTA VI's Xbox Connected Storage: read every save container, and replace the files of existing ones."""
import base64
import json
import re
import ssl
import struct
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

GTA6_TITLE_ID = '2035456122'          # 0x7952987A
GTA6_SCID_SUFFIX = '7952987a'
STORAGE = 'https://titlestorage.xboxlive.com'
CONTRACT = '107'


class CloudError(RuntimeError):
    pass


class Response:
    def __init__(self, status, headers, content):
        self.status = int(status)
        self.headers = {str(k).lower(): str(v) for k, v in dict(headers or {}).items()}
        self.content = bytes(content)

    def json(self):
        return json.loads(self.content)


def _check_blob_url(url):
    p = urlsplit(url)
    host = (p.hostname or '').lower()
    if (p.scheme != 'https' or '@' in p.netloc or p.port not in (None, 443)
            or not re.fullmatch(r'[a-z0-9]{3,24}\.blob\.core\.windows\.net', host)
            or re.search(r'(?i)\.\.|//|%2e|%2f|%5c|%00', p.path)):
        raise CloudError('Refused an unexpected upload address from the Xbox service.')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def direct(method, url, headers, body, timeout=60):
    """An upload address Microsoft gave for one new file (a SAS URL): no credentials, proxy or redirects."""
    _check_blob_url(url)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect(),
                                         urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with opener.open(req, timeout=timeout) as r:
            return Response(r.status, r.headers.items(), r.read())
    except urllib.error.HTTPError as e:
        with e:
            return Response(e.code, e.headers.items() if e.headers else (), e.read(65536))


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def discover(broker):
    """GTA VI's entry in the signed-in account's Title Hub history: {'scid', 'pfn', 'name'}."""
    url = 'https://titlehub.xboxlive.com/users/xuid(%s)/titles/titlehistory/decoration/scid,image,detail' % broker.xuid
    token = None
    for _ in range(200):
        q = {'maxItems': 100}
        if token:
            q['continuationToken'] = token
        r = broker.exchange({'command': 'http', 'method': 'GET', 'url': url + '?' + urlencode(q),
                             'headers': {'x-xbl-contract-version': '2', 'accept-language': 'en-US',
                                         'accept': 'application/json'}, 'body_base64': ''})
        if r['status'] != 200:
            raise CloudError('Looking up your games returned HTTP %s.' % r['status'])
        p = json.loads(base64.b64decode(r['body_base64']))
        for t in p.get('titles') or []:
            if isinstance(t, dict) and str(t.get('titleId', '')) == GTA6_TITLE_ID:
                scid = str(t.get('serviceConfigId') or t.get('scid') or '').lower()
                pfn = str(t.get('pfn') or t.get('packageFamilyName') or '')
                if not scid.endswith(GTA6_SCID_SUFFIX) or not pfn:
                    raise CloudError('GTA VI is in your history but Xbox gave no cloud storage details for it.')
                return {'scid': str(uuid.UUID(scid)), 'pfn': pfn, 'name': str(t.get('name') or 'GTA VI')}
        token = (p.get('pagingInfo') or {}).get('continuationToken') or p.get('continuationToken')
        if not token:
            break
    raise CloudError('GTA VI is not in this Xbox account\'s game history. Play it on the Xbox once with this account.')


def atoms_of(manifest):
    """{name: atom id} from a container manifest (a map, or a list of {name, atom})."""
    raw = manifest.get('atoms', manifest.get('Atoms'))
    if isinstance(raw, dict):
        out = {str(k): str(v) for k, v in raw.items()}
    elif isinstance(raw, list):
        out = {}
        for a in raw:
            out[str(a.get('name', a.get('Name')))] = str(a.get('atom', a.get('Atom')))
    else:
        raise CloudError('The Xbox service sent a container manifest this program does not understand.')
    for name, atom in out.items():
        if not name or not re.fullmatch(r'[0-9A-Fa-f-]{36}(?:,binary)?', atom):
            raise CloudError('The Xbox service sent an invalid file reference.')
    return out


class ReadOnlyError(CloudError):
    """A write to the Xbox cloud was attempted on a read-only connection (testing mode)."""


class Storage:
    def __init__(self, broker, scid, pfn, send_direct=direct, writable=False):
        """writable=False (the default) refuses every request but GET before it is sent: locks, uploads and
        updates can only happen on a connection opened writable, which testing mode never does."""
        if not scid.lower().endswith(GTA6_SCID_SUFFIX):
            raise CloudError('Only GTA VI cloud storage is used.')
        self.broker, self.scid, self.pfn, self.direct = broker, scid.lower(), pfn, send_direct
        self.writable = writable
        self.root = '%s/connectedstorage/users/xuid(%s)/scids/%s' % (STORAGE, broker.xuid, self.scid)
        self.lock_ext = None

    def call(self, method, suffix='', *, body=None, expected=(200,), extra=None, retry=True):
        if method != 'GET' and not self.writable:
            raise ReadOnlyError('Blocked: %s to the Xbox cloud on a read-only connection (testing mode).' % method)
        url = self.root + suffix
        payload = json.dumps(body, separators=(',', ':')).encode() if body is not None else b''
        headers = {'x-xbl-contract-version': CONTRACT, 'accept': 'application/json, */*', 'accept-language': 'en-US',
                   'x-xbl-pfn': self.pfn, 'accept-encoding': 'identity',
                   'ms-cv': base64.b64encode(uuid.uuid4().bytes).decode().rstrip('=') + '.0'}
        if body is not None:
            headers['content-type'] = 'application/json'
        if self.lock_ext:
            headers['x-xbl-lock-ext'] = self.lock_ext
        headers.update(extra or {})
        headers = {k.lower(): v for k, v in headers.items()}     # as Save Garage's transport hands them over
        for attempt in range(3):
            r = self.broker.exchange({'command': 'http', 'method': method, 'url': url, 'headers': headers,
                                      'body_base64': base64.b64encode(payload).decode()})
            resp = Response(r['status'], r.get('headers'), base64.b64decode(r.get('body_base64') or ''))
            if resp.status in expected:
                return resp
            if retry and resp.status in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(min(float(resp.headers.get('retry-after', '1') or 1), 20))
                continue
            raise CloudError('Xbox cloud: %s %s returned HTTP %d %s' % (
                method, suffix.split('?')[0] or '/', resp.status, resp.content[:200].decode('utf-8', 'replace')))

    def list_containers(self):
        out, token, seen = [], None, set()
        for _ in range(1000):
            q = {'maxItems': '100'}
            if token:
                q['continuationToken'] = token
            r = self.call('GET', '?' + urlencode(q), expected=(200, 404))
            if r.status == 404:            # no cloud saves at all for this account
                return out
            p = r.json()
            for c in p.get('blobs') or []:
                if c.get('fileName') and c['fileName'] not in seen:
                    seen.add(c['fileName'])
                    out.append(c)
            token = (p.get('pagingInfo') or {}).get('continuationToken')
            if not token:
                return out
        raise CloudError('Too many pages of cloud saves.')

    def manifest(self, file_name):
        r = self.call('GET', '/' + quote(file_name, safe=',._-'))
        p = r.json()
        return p, atoms_of(p), r.headers.get('etag')

    def download(self, atom):
        ident = atom if ',' in atom else atom + ',binary'
        return self.call('GET', '/' + quote(ident, safe=',-')).content

    def acquire_lock(self):
        self.lock_ext = base64.b64encode(uuid.uuid4().bytes).decode()
        try:
            self.call('PUT', '/lock?' + urlencode({'friendlyName': 'Larp Launcher'}),
                      extra={'x-xbl-lock-ver': '1'}, expected=(200, 201), retry=False)
        except Exception:
            self.lock_ext = None
            raise

    def release_lock(self, uploaded):
        try:
            self.call('DELETE', '/lock?newSavesUploaded=' + ('true' if uploaded else 'false'), expected=(200, 204))
        finally:
            self.lock_ext = None

    def upload_atom(self, atom_uuid, data, block_size=4 * 1024 * 1024):
        if not self.writable:
            raise ReadOnlyError('Blocked: upload to the Xbox cloud on a read-only connection (testing mode).')
        r = self.call('POST', '/atoms/' + atom_uuid, body={'size': len(data)}, expected=(200, 201), retry=False)
        p = r.json()
        uri = p.get('blobUri', p.get('BlobUri'))
        if not uri:
            raise CloudError('The Xbox service gave no upload address.')
        _check_blob_url(uri)
        ids = []
        for index, offset in enumerate(range(0, max(len(data), 1), block_size)):
            block_id = base64.b64encode(struct.pack('<I', index)).decode()
            ids.append(block_id)
            u = urlsplit(uri)
            query = u.query + ('&' if u.query else '') + urlencode({'comp': 'block', 'blockid': block_id})
            for attempt in range(3):
                resp = self.direct('PUT', urlunsplit((u.scheme, u.netloc, u.path, query, '')),
                                   {'Content-Type': 'application/octet-stream', 'x-ms-blob-type': 'BlockBlob'},
                                   data[offset:offset + block_size])
                if resp.status in (200, 201):
                    break
                if attempt == 2:
                    raise CloudError('Uploading a file block failed with HTTP %d.' % resp.status)
                time.sleep(1)
        self.call('POST', '/atoms/%s?commit=true' % atom_uuid, body={'blockIds': ids, 'size': len(data)},
                  expected=(200, 201, 204), retry=False)

    def update(self, container, atoms, etag):
        """Point an existing savedGame container at atoms ({name: atom id}); If-Match keeps it all-or-nothing."""
        name = container['fileName']
        if not name.lower().endswith(',savedgame'):
            raise CloudError('Container %s is not a savedGame; not touched.' % name)
        base = name[:-len(',savedGame')]
        q = urlencode({'clientFileTime': now_iso(), 'displayName': container.get('displayName', base)})
        wire = {'atoms': [{'name': n, 'atom': a.split(',')[0]} for n, a in atoms.items()]}
        self.call('PUT', '/savedgames/' + quote(base, safe='') + '?' + q, body=wire,
                  extra={'If-Match': etag}, expected=(200, 201, 204), retry=False)