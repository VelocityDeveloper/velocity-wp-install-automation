"""Catatan domain exp & plugin luar di /server/cms. python3 tests/test_cms_catatan.py"""
import io
import json
import sys
import tempfile
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'services'))
import server_cms as c  # noqa: E402


def nx(zona, status='NXDOMAIN'):
    return f';; ->>HEADER<<- opcode: QUERY, status: {status}, id: 1\n;; AUTHORITY SECTION:\n{zona}\t900\tIN\tSOA\ta.b. c.d. 1 2 3 4 5\n'


assert c.nx_registry(nx('com.')) and c.nx_registry(nx('co.id.')) and c.nx_registry(nx('sch.id.'))
assert not c.nx_registry(nx('contoh.com.'))  # subdomain belum dibuat, domainnya masih hidup
assert not c.nx_registry(nx('contoh.id.'))
assert not c.nx_registry(nx('com.', 'NOERROR')) and not c.nx_registry('') and not c.nx_registry(';; status: SERVFAIL')

c.LUAR = Path(tempfile.mkdtemp()) / 'luar.json'
panggil = []


def palsu(url):
    panggil.append(url)
    if 'putus' in url:
        raise OSError('timeout')
    galat = 'Plugin not found.' if 'bb-plugin' in url else 'closed' if 'quick-chat' in url else None
    if galat:
        raise urllib.error.HTTPError(url, 404, 'x', {}, io.BytesIO(json.dumps({'error': galat}).encode()))
    return {'name': 'x'}


c._ambil_json = palsu
K = {('plugin', x) for x in ('bb-plugin', 'quick-chat', 'kirki', 'putus')}
assert c.luar_wporg(K) == {('plugin', 'bb-plugin')}
panggil.clear()
assert c.luar_wporg(K) == {('plugin', 'bb-plugin')}
assert len(panggil) == 1 and 'putus' in panggil[0]  # sisanya dari cache; yang gagal dicoba lagi
# Hitungan rentan = domain aktif saja; DNS tak terjawab memakai keadaan terakhir
K = {'k': {'tingkat': 'kritis', 'judul': 'x'}}
T = [{'jenis': 'plugin', 'slug': 'p', 'nama': 'p', 'versi': '1', 'id': ['k'], 'ditutup': False}]
D = {'kerentanan': K, 'situs': [{'path': 'a', 'versi': '7', 'temuan': T}, {'path': 'b', 'versi': '7', 'temuan': T, 'domain_exp': True}]}
r = c._ringkas(D)
assert (r['situs'], r['rentan'], r['kritis'], r['kerentanan'], r['domain_exp']) == (2, 1, 1, 1, 1)
assert {k[0] for k in c._kritis(D)} == {'a'}
# Telegram 'kerentanan baru': ID berganti dengan CVE sama = kunci sama
def kunci_tg(i, cve):
    return set(c._kritis({'kerentanan': {i: {'tingkat': 'kritis', 'cve': cve}}, 'situs': [{'path': 'a', 'temuan': [{**T[0], 'id': [i]}]}]}))


assert kunci_tg('x', ['CVE-1']) == kunci_tg('y', ['CVE-1']) != kunci_tg('y', ['CVE-2'])
# GP Premium: Font Library baru ada di 2.5.0; XSS 2.4.0 tertutup hanya bila mu-plugin tambalannya terpasang
F, X, MU = {'cve': ['CVE-2026-66627']}, {'cve': ['CVE-2024-3469']}, ['velocity-tambalan-gp-premium.php']
assert c.tak_berlaku(F, '2.4.0', []) and not c.tak_berlaku(F, '2.5.0', MU) and not c.tak_berlaku(F, None, [])
assert c.tak_berlaku(X, '2.4.0', MU) and not c.tak_berlaku(X, '2.4.0', None) and not c.tak_berlaku({'cve': []}, '2.4.0', MU)
R = {'cve': ['CVE-2026-9050']}
assert [c.tak_berlaku(R, v, []) for v in ('6.7.55', '6.7.56', '6.8.2', '7.0.0', '7.0.14')] == [False, True, True, False, False]
assert c.tak_berlaku({'cve': ['CVE-2026-9048']}, '6.8.2', []) and not c.tak_berlaku({'cve': ['CVE-2026-9048']}, '7.0.1', [])
c.DOMAIN_EXP = c.LUAR.with_name('domain-exp.json')
jawab = {'mati.com': True, 'hidup.com': False, 'putus.com': None}
c.domain_exp = jawab.get
assert c.domain_habis(list(jawab)) == {'mati.com'}
jawab.update({'mati.com': None})
assert c.domain_habis(['mati.com', 'putus.com']) == {'mati.com'}  # gangguan DNS tidak menghidupkan domain
jawab.update({'mati.com': False})
assert c.domain_habis(['mati.com']) == set() and json.loads(c.DOMAIN_EXP.read_text()) == []
print('ok')

# PHP usang: terpisah dari rentan, domain exp & suspend tidak dihitung, tanpa data = kunci tidak ada
P = {'versi': '7.0', 'temuan': []}
r = c._ringkas({'situs': [{**P, 'php': '7.4'}, {**P, 'php': '7.4', 'domain_exp': True}, {**P, 'php': '7.4', 'suspend': True}, {**P, 'php': '8.4'}, P]})
assert r['php_usang'] == 1 and r['php_segera'] == 0 and r['rentan'] == 0
assert 'php_usang' not in c._ringkas({'situs': [P]})
print('php ok')
