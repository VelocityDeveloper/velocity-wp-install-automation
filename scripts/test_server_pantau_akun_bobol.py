"""Uji aksi `akun_bobol` agen pantau dengan mainlog + CSV negara tiruan: python3 scripts/test_server_pantau_akun_bobol.py"""
import builtins
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server_pantau_agent as a  # noqa: E402


def baris(det, isi):
    return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time() - det)) + ' ' + isi


d = tempfile.mkdtemp()
log, geo = os.path.join(d, 'mainlog'), os.path.join(d, 'geo.csv')
with open(geo, 'w') as f:  # urut naik seperti dbip-country-lite
    f.write('1.0.0.0,1.255.255.255,CN\n2.0.0.0,2.255.255.255,US\n3.0.0.0,3.255.255.255,JP\n'
            '5.0.0.0,5.255.255.255,FR\n36.0.0.0,36.255.255.255,ID\n209.85.0.0,209.85.255.255,US\n::,ffff::,ZZ\n')
L = []
for i, ip in enumerate(('1.1.1.1', '2.2.2.2', '3.3.3.3')):  # 3 negara → bahaya
    L.append(baris(900 - i, '1xA%d-000000aaa-AA <= bobol@x.com H=(ABCDEF) [%s] P=esmtpsa A=plain:bobol@x.com S=1 T="She sent a hello"' % (i, ip)))
L.append(baris(800, 'H=(q6tt) [1.1.1.2] X=TLS1.3 F=<limit@x.com> A=plain:limit@x.com rejected RCPT <t@c.cc>: User account (x) is not allowed'))
L.append(baris(799, 'H=(q6tu) [2.2.2.3] X=TLS1.3 F=<limit@x.com> A=plain:limit@x.com rejected RCPT <t@c.cc>: User account (x) is not allowed'))
L.append(baris(798, 'H=(q6tv) [3.3.3.4] X=TLS1.3 F=<limit@x.com> A=plain:limit@x.com rejected RCPT <t@c.cc>: User account (x) is not allowed'))
L.append(baris(700, '1xU0-000000aaa-AA <= uji@x.com H=(h) [2.2.2.9] P=esmtpsa A=login:uji@x.com S=1 T="biLLY #1952643310"'))
for i in range(5):  # klien asli Prancis + Indonesia: 2 negara, 1 luar → tidak tertandai
    L.append(baris(600 - i, '1xF%d-000000aaa-AA <= asli@x.com H=(pc) [5.5.5.%d] P=esmtpsa A=login:asli@x.com S=1 T="RE: PO 123"' % (i, i)))
    L.append(baris(590 - i, '1xI%d-000000aaa-AA <= asli@x.com H=(pc) [36.1.1.%d] P=esmtpsa A=login:asli@x.com S=1 T="Invoice"' % (i, i)))
for i in range(25):  # semburan 1 IP luar ≥20/jam → bahaya (akun asli maks 11/jam di uji mundur Nov)
    L.append(baris(300 - i, '1xS%d-000000aaa-AA <= sembur@x.com H=(h) [3.3.3.3] P=esmtpsa A=login:sembur@x.com S=1 T="Hi"' % i))
for ip in ('1.9.9.9', '2.9.9.9', '3.9.9.9'):  # relay Gmail (PTR google) & webmail dilewati
    L.append(baris(200, '1xG0-000000aaa-AA <= gm@x.com H=mail-qk1-f171.google.com (helo) [%s] P=esmtpsa A=login:gm@x.com S=1 T="x"' % ip))
for i in range(25):  # new Outlook klien: HELO exchangelabs + IP Exchange Online → dilewati; HELO sama dari IP lain → tetap dihitung
    L.append(baris(250 - i, '1xX%d-000000aaa-AA <= exo@x.com H=(KL1PR01MB4704.apcprd01.prod.exchangelabs.com) [40.99.48.29] P=esmtpsa A=login:exo@x.com S=1 T="Japanese Products"' % i))
    L.append(baris(250 - i, '1xY%d-000000aaa-AA <= exopalsu@x.com H=(KL1PR01MB4704.apcprd01.prod.exchangelabs.com) [3.3.3.5] P=esmtpsa A=login:exopalsu@x.com S=1 T="Hi"' % i))
L.append(baris(150, '1xP0-000000aaa-AA <= pancas@x.com H=(h) [2.2.2.7] P=esmtpsa A=login:pancas@x.com S=1 T="SPAMMERS STORE TEST"'))
L.append(baris(140, '1xK0-000000aaa-AA <= kecuali@x.com H=(h) [5.5.5.9] P=esmtpsa A=login:kecuali@x.com S=1 T="lemlist SMTP Test"'))
L.append(baris(130, '1xD0-000000aaa-AA <= dua@x.com H=(h) [5.5.5.8] P=esmtpsa A=login:dua@x.com S=1 T="Halo"'))
L.append(baris(129, '1xD1-000000aaa-AA <= dua@x.com H=(h) [3.3.3.8] P=esmtpsa A=login:dua@x.com S=1 T="Halo"'))
for i, akun in enumerate(('fin@a.co.id', 'info@b.com')):  # 1 IP luar, 2 domain, pelan (phishing shiro 10 Des) → bahaya
    L.append(baris(120 - i, '1xL%d-000000aaa-AA <= %s H=([2.6.6.6]) [2.6.6.6] P=esmtpsa A=plain:%s S=1 T="ING Kundendaten"' % (i, akun, akun)))
for i, akun in enumerate(('kantor@c.com', 'kantor@d.com')):  # IP Indonesia lintas domain (kantor/agensi) → tidak tertandai
    L.append(baris(110 - i, '1xM%d-000000aaa-AA <= %s H=(pc) [36.2.2.2] P=esmtpsa A=login:%s S=1 T="Tagihan"' % (i, akun, akun)))
for i in range(22):  # 1 IP luar, pelan, penerima .de (bukan negara IP JP) → bahaya; asli JP ke .jp/.com → tidak
    L.append(baris(20000 - i * 400, '1xT%02d-000000aaa-AA <= phish@e.com H=(h) [3.7.7.7] P=esmtpsa A=plain:phish@e.com S=1 T="Hinweis"' % i))
    L.append(baris(19999 - i * 400, '1xT%02d-000000aaa-AA => kunde%d@web.de R=lookuphost T=remote_smtp' % (i, i)))
    L.append(baris(20000 - i * 400, '1xJ%02d-000000aaa-AA <= jp@f.com H=(h) [3.8.8.8] P=esmtpsa A=plain:jp@f.com S=1 T="Order"' % i))
    L.append(baris(19999 - i * 400, '1xJ%02d-000000aaa-AA => mitra%d@toyo.jp R=lookuphost T=remote_smtp' % (i, i)))
for i in range(41):  # 41 pesan subjek beda dari IP luar, ke .com, <20/jam → bahaya
    L.append(baris(80000 - i * 600, '1xV%02d-000000aaa-AA <= acak@g.com H=(h) [3.9.9.9] P=esmtpsa A=plain:acak@g.com S=1 T="Rechnung %d"' % (i, i)))
L.append(baris(100, '1xW0-000000aaa-AA <= web@x.com H=(x.com) [::1] P=esmtpa A=login:web@x.com S=1 T="Invoice"'))
L.append(baris(30 * 3600, '1xO0-000000aaa-AA <= lama@x.com H=(h) [1.1.1.1] P=esmtpsa A=login:lama@x.com S=1 T="NB1108"'))
with open(log, 'w') as f:
    f.write('\n'.join(sorted(L)) + '\n')

a.GEO_CSV = geo
a.RIWAYAT_NEGARA = os.path.join(d, 'vg', 'akun-negara.json')  # jangan tulis /var/lib di mesin uji
os.makedirs(os.path.dirname(a.RIWAYAT_NEGARA))
with open(a.RIWAYAT_NEGARA, 'w') as f:  # asli@ sudah biasa dari FR (10 hari lalu); usang@ >30 hari → dibuang
    json.dump({'asli@x.com': {'FR': [time.time() - 10 * 86400, time.time() - 9 * 86400]},
               'usang@x.com': {'US': [time.time() - 40 * 86400, time.time() - 35 * 86400]}}, f)
a.TAHAN = os.path.join(d, 'tahan')
with open(a.TAHAN, 'w') as f:
    f.write('# komentar\ntertahan@x.com: t=1795900000 kiriman uji\n')
a.jalan = lambda cmd, *x, **k: (0, '10.0.0.1')  # hostname -I
a.sandi_diganti = lambda akun: time.time() if akun == 'limit@x.com' else None
asli_open, asli_ada = open, os.path.exists
a.os.path.exists = lambda p: True if p == '/var/log/exim/mainlog' else asli_ada(p)
builtins.open = lambda p, *x, **k: asli_open(log if p == '/var/log/exim/mainlog' else p, *x, **k)
try:
    r = a.akun_bobol({'jam': 24, 'kecuali': ['Kecuali@x.com']})
finally:
    builtins.open, a.os.path.exists = asli_open, asli_ada
k = {x['akun']: x for x in r['akun']}
assert set(k) == {'bobol@x.com', 'limit@x.com', 'uji@x.com', 'sembur@x.com', 'pancas@x.com', 'dua@x.com', 'exopalsu@x.com', 'fin@a.co.id', 'info@b.com', 'phish@e.com', 'acak@g.com'}, sorted(k)
assert k['phish@e.com']['status'] == 'bahaya' and '22/22 penerima ke negara asing' in k['phish@e.com']['alasan'], k['phish@e.com']
assert k['acak@g.com']['status'] == 'bahaya' and 'subjek hampir semua beda' in k['acak@g.com']['alasan'], k['acak@g.com']
for akun in ('fin@a.co.id', 'info@b.com'):
    assert k[akun]['status'] == 'bahaya' and '2 domain berbeda' in k[akun]['alasan'] and k[akun]['ip_luar'] == ['2.6.6.6'], k[akun]
assert k['bobol@x.com']['status'] == 'bahaya' and '3 negara' in k['bobol@x.com']['alasan'], k['bobol@x.com']
assert k['limit@x.com']['status'] == 'bahaya' and k['limit@x.com']['ditangani'], k['limit@x.com']
assert k['uji@x.com']['status'] == 'bahaya' and 'biLLY' in k['uji@x.com']['alasan'], k['uji@x.com']
assert k['pancas@x.com']['status'] == 'bahaya' and k['pancas@x.com']['ip_luar'] == ['2.2.2.7'], k['pancas@x.com']
assert k['dua@x.com']['status'] == 'waspada' and '2 negara luar' in k['dua@x.com']['alasan'], k['dua@x.com']
assert r['tahan'] == [{'akun': 'tertahan@x.com', 't': 1795900000, 'alasan': 'kiriman uji', 'sandi_diganti': None}], r['tahan']
assert k['sembur@x.com']['status'] == 'bahaya' and '25 pesan/jam' in k['sembur@x.com']['alasan'], k['sembur@x.com']
nb = {x['akun']: x for x in r['negara_baru']}
assert 'asli@x.com' not in nb and 'kantor@c.com' not in nb, nb  # FR sudah dikenal; ID tak pernah baru
assert nb['jp@f.com']['negara'] == {'JP': 22} and nb['jp@f.com']['ip_luar'] == ['3.8.8.8'], nb['jp@f.com']
assert 'dua@x.com' not in nb  # 2 pesan < NEGARA_BARU_MIN
riw = json.load(open(a.RIWAYAT_NEGARA))
assert 'usang@x.com' not in riw and set(riw['asli@x.com']) == {'FR', 'ID'} and 'JP' in riw['jp@f.com'], riw.get('asli@x.com')
assert r['akun'][-1]['akun'] == 'limit@x.com'  # yang sudah ditangani paling bawah
assert a.UJI_RE.match('NB1108') and a.UJI_RE.match('35vegzwzstxc5fsm') and not a.UJI_RE.match('Invoice Oktober 2026')
for s in ('SMTP 8743134', 'SMTP Test - Credential Verified', 'SMTP Test Mail', 'Valid SMTP', 'SMTP Server All', 'Worked -1',
          'Hello # 661875940', 'A quick info # 513313378', 'SAMMY_SMTP2SMs', 'Delivering : true 14521448', 'dArlinE #773246767'):
    assert a.UJI_RE.match(s), s
for s in ('test', 'TES', 'test outlook mail', 'Tes Email...', 'INV 160- DHOST', 'Invoice #2026-11', 'PO 050-Fortindo',
          'Reminder Pembayaran Invoice', 'RE: Workload 1-8 November 2026', 'Panggilan Interview'):
    assert not a.UJI_RE.match(s), s

# tahan_akun / lepas_akun: berkas lsearch ditulis ulang utuh, antrean dibekukan/dilepas lewat tahan_pengirim
dipanggil = []
a.tahan_pengirim = lambda p, opsi='-Mf': dipanggil.append((p['pengirim'], opsi)) or {'ok': True, 'jumlah': 2}
assert a.tahan_akun({'akun': 'Bobol@X.com', 'alasan': 'uji\nbaris'})['ok']
assert a.tahan_akun({'akun': 'bad akun'})['error'] == 'akun_tidak_sah'
isi = open(a.TAHAN).read()
assert 'bobol@x.com: t=' in isi and 'uji baris' in isi and 'tertahan@x.com: t=1795900000' in isi, isi
assert not a.tahan_akun({'akun': 'tertahan@x.com'}, True)['sudah'] and 'tertahan@x.com' not in open(a.TAHAN).read()
assert dipanggil == [('bobol@x.com', '-Mf'), ('tertahan@x.com', '-Mt')], dipanggil
print('ok', [(x['akun'], x['status']) for x in r['akun']])
