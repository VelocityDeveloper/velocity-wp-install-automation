"""Saklar object storage per akun hosting, dipanggil CRM new-vdnet (POST /api/crm/object-storage/*).

Kontrak: workspace grup New-VDnet kontrak-object-storage-aktifkan.md (disetujui Pemilik 5 Des 2026).
- Autentikasi (token + asal 127.0.0.1 tanpa X-Real-IP) dicek di file_manager.py sebelum modul ini dipanggil.
- Perintah selalu array tanpa shell; user wajib ^[a-z0-9]{3,16}$; server wajib di SERVER_MEDIA.
- Aktifkan memanggil velocity-media-akun TANPA --hapus-lokal. Nonaktifkan hanya mencabut (bucket & isi tetap).
- Kuota tidak diterima dari CRM; dibaca dari DA user.conf di server.
"""
import fcntl
import json
import os
import re
import signal
import subprocess
import time

SKRIP = '/root/velocity-media/layanan/velocity-media-akun'
SERVER_MEDIA = {'sanke'}                      # server yang sudah memasang velocity-media-layanan
POLA_USER = re.compile(r'^[a-z0-9]{3,16}$')
SOCK = '/usr/local/velocity-media/media.sock'
ADDON_FITUR = 'wp-content/plugins/velocity-addons/includes/class-velocity-addons-object-storage.php'
KUNCI_DIR = '/run/lock'
# total terburuk = _cek 15 + skrip 45 + _cek 15 = 75 dtk < HTTP CRM 100 dtk & retry antrean 90 dtk
BATAS_SKRIP = 45
BATAS_SSH = 15
KALI_KERAS = 1.1

# dijalankan di server hosting lewat `ssh <server> bash -s -- <user>`; user sudah lolos POLA_USER
CEK_REMOTE = r'''
set -u
U=$1
C=/usr/local/directadmin/data/users/$U/user.conf
if ! id -u "$U" >/dev/null 2>&1 || [ ! -f "$C" ]; then echo ada=0; exit 0; fi
echo ada=1
sed -n -e 's/^quota=/quota=/p' -e 's/^suspended=/suspended=/p' -e 's/^domain=/domain=/p' "$C"
echo "layanan=$(systemctl is-active velocity-media-layanan 2>/dev/null)"
D=$(sed -n 's/^domain=//p' "$C")
if [ -n "$D" ] && [ -f "/home/$U/domains/$D/public_html/__ADDON__" ]; then echo addon=1; else echo addon=0; fi
if [ -S __SOCK__ ]; then
  echo "status=$(runuser -u "$U" -- curl -s --max-time 5 --unix-socket __SOCK__ http://l/v1/status)"
else
  echo status=
fi
'''.replace('__ADDON__', ADDON_FITUR).replace('__SOCK__', SOCK)


class Galat(Exception):
    def __init__(self, status, kode, pesan):
        super().__init__(pesan)
        self.status, self.kode, self.pesan = status, kode, pesan


def _masukan(body):
    server = str(body.get('server') or '').strip().lower()
    user = str(body.get('user') or '').strip()
    if not POLA_USER.match(user) or not re.match(r'^[a-z0-9-]{1,32}$', server):
        raise Galat(400, 'masukan_tidak_valid', 'server atau user tidak sah')
    if server not in SERVER_MEDIA:
        raise Galat(422, 'server_belum_didukung', 'Server %s belum memasang layanan object storage' % server)
    return server, user


def _ssh(server):
    return ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', server]


def _cek(server, user):
    try:
        p = subprocess.run(_ssh(server) + ['bash', '-s', '--', user], input=CEK_REMOTE, text=True,
                           capture_output=True, timeout=BATAS_SSH)
    except subprocess.TimeoutExpired:
        raise Galat(504, 'waktu_habis', 'Server %s tidak menjawab' % server)
    if p.returncode != 0:
        raise Galat(502, 'gagal', 'Server %s tidak terjangkau' % server)
    d = {}
    for baris in p.stdout.splitlines():
        if '=' in baris:
            k, v = baris.split('=', 1)
            d[k] = v.strip()
    if d.get('ada') != '1':
        raise Galat(404, 'akun_tidak_ada', 'User %s tidak ada di DirectAdmin %s' % (user, server))
    try:
        st = json.loads(d.get('status') or '{}')
    except ValueError:
        st = {}
    q = d.get('quota', '')
    return {
        'suspend': d.get('suspended') == 'yes',
        'paket_mb': float(q) if re.match(r'^[0-9]+(\.[0-9]+)?$', q) else None,
        'layanan': d.get('layanan') == 'active',
        'addon': d.get('addon') == '1',
        'aktif': st.get('ok') is True,
        # status pasti hanya bila layanan menjawab aktif atau belum_aktif; selain itu (socket mati/curl gagal) tidak diketahui
        'diketahui': st.get('ok') is True or st.get('kode') == 'belum_aktif',
        'st': st,
    }


def _pastikan(c):
    """Status aktif/nonaktif wajib terbaca dari layanan; jangan pernah menebak 'nonaktif' saat layanan diam."""
    if not c['layanan'] or not c['diketahui']:
        status, pesan = PESAN['layanan_mati']
        raise Galat(status, 'layanan_mati', pesan + '; status akun tidak bisa dipastikan')


def _alasan(c):
    a = []
    if c['suspend']:
        a.append('akun_suspend')
    if not c['paket_mb']:
        a.append('paket_unlimited')
    if not c['layanan']:
        a.append('layanan_mati')
    if not c['addon']:
        a.append('addon_belum_dukung')
    return a


PESAN = {
    'akun_suspend': (422, 'Akun hosting sedang disuspend'),
    'paket_unlimited': (422, 'Paket tanpa kuota (unlimited) tidak bisa memakai object storage'),
    'layanan_mati': (502, 'Layanan object storage di server sedang tidak aktif'),
    'addon_belum_dukung': (422, 'velocity-addons di situs belum memuat fitur object storage; perbarui addon dulu'),
}


def _jalankan(args):
    """Jalankan skrip dengan batas waktu; seluruh grup proses (termasuk ssh) dibunuh bila lewat."""
    p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, start_new_session=True)
    try:
        out, err = p.communicate(timeout=BATAS_SKRIP)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        raise Galat(504, 'waktu_habis', 'Proses lewat %d detik; cek ulang status sebelum mencoba lagi' % BATAS_SKRIP)
    if p.returncode != 0:
        baris = [b for b in (err or out or '').splitlines() if b.strip() and not re.search(r'AKEY|SKEY|secret', b, re.I)]
        pesan = baris[-1].strip()[:300] if baris else 'exit %d' % p.returncode
        raise Galat(502, 'gagal', pesan)


def _hasil(status, sudah, server, user, c):
    st = c['st']
    paket = st.get('paket') or (int(c['paket_mb'] * 1024 * 1024) if c['paket_mb'] else None)
    url = st.get('url_dasar') or ''
    return {
        'ok': True, 'status': status, 'sudah': sudah, 'server': server, 'user': user,
        'bucket': url.rstrip('/').rsplit('/', 1)[-1] if url else user,
        'paket_bytes': paket, 'keras_bytes': int(paket * KALI_KERAS) if paket else None,
        'hapus_lokal': bool(st.get('hapus_lokal', False)), 'waktu': int(time.time()),
    }


class _Kunci:
    def __init__(self, server, user):
        self.f = open(os.path.join(KUNCI_DIR, 'crm-object-storage-%s-%s.lock' % (server, user)), 'w')

    def __enter__(self):
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.f.close()
            raise Galat(409, 'sibuk', 'Proses lain untuk akun ini masih berjalan')
        return self

    def __exit__(self, *_):
        self.f.close()


def cek(body):
    server, user = _masukan(body)
    c = _cek(server, user)
    _pastikan(c)
    alasan = [] if c['aktif'] else _alasan(c)
    return {'ok': True, 'bisa': not alasan, 'alasan': alasan, 'status': 'aktif' if c['aktif'] else 'nonaktif'}


def aktifkan(body):
    server, user = _masukan(body)
    with _Kunci(server, user):
        c = _cek(server, user)
        _pastikan(c)
        if c['aktif']:
            return _hasil('aktif', True, server, user, c)
        alasan = _alasan(c)
        if alasan:
            status, pesan = PESAN[alasan[0]]
            raise Galat(status, alasan[0], pesan)
        _jalankan([SKRIP, 'aktifkan', server, user])          # tanpa --hapus-lokal (keputusan Pemilik)
        c = _cek(server, user)
        _pastikan(c)
        if not c['aktif']:
            raise Galat(502, 'gagal', 'Skrip selesai tapi layanan belum melihat akun aktif')
        return _hasil('aktif', False, server, user, c)


def nonaktifkan(body):
    server, user = _masukan(body)
    with _Kunci(server, user):
        c = _cek(server, user)
        _pastikan(c)
        if not c['aktif']:
            r = _hasil('nonaktif', True, server, user, c)
            return {k: r[k] for k in ('ok', 'status', 'sudah', 'server', 'user', 'bucket', 'waktu')}
        _jalankan([SKRIP, 'nonaktif', server, user])          # cabut saja; bucket & isi tidak dihapus
        c2 = _cek(server, user)
        _pastikan(c2)
        if c2['aktif']:
            raise Galat(502, 'gagal', 'Skrip selesai tapi akun masih aktif di layanan')
        r = _hasil('nonaktif', False, server, user, c)
        return {k: r[k] for k in ('ok', 'status', 'sudah', 'server', 'user', 'bucket', 'waktu')}


RUTE = {
    '/api/crm/object-storage/cek': cek,
    '/api/crm/object-storage/aktifkan': aktifkan,
    '/api/crm/object-storage/nonaktifkan': nonaktifkan,
}


def tangani(path, body):
    """-> (status_http, data). Dipanggil sesudah autentikasi lolos."""
    fungsi = RUTE.get(path)
    if not fungsi:
        return 404, {'ok': False, 'kode': 'tidak_ada', 'pesan': 'endpoint tidak ada'}
    try:
        return 200, fungsi(body)
    except Galat as g:
        return g.status, {'ok': False, 'kode': g.kode, 'pesan': g.pesan}
    except Exception as e:   # jangan bocorkan jejak; cukup di log
        print('crm-object-storage galat %r' % e, flush=True)
        return 502, {'ok': False, 'kode': 'gagal', 'pesan': 'galat internal dashboard'}
