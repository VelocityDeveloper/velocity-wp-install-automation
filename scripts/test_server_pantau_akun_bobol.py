"""Uji aksi `akun_bobol` agen pantau dengan mainlog + CSV negara tiruan: python3 scripts/test_server_pantau_akun_bobol.py"""
import builtins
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
for i in range(25):  # semburan 1 IP luar ≥20/jam → waspada
    L.append(baris(300 - i, '1xS%d-000000aaa-AA <= sembur@x.com H=(h) [3.3.3.3] P=esmtpsa A=login:sembur@x.com S=1 T="Hi"' % i))
for ip in ('1.9.9.9', '2.9.9.9', '3.9.9.9'):  # relay Gmail (PTR google) & webmail dilewati
    L.append(baris(200, '1xG0-000000aaa-AA <= gm@x.com H=mail-qk1-f171.google.com (helo) [%s] P=esmtpsa A=login:gm@x.com S=1 T="x"' % ip))
L.append(baris(100, '1xW0-000000aaa-AA <= web@x.com H=(x.com) [::1] P=esmtpa A=login:web@x.com S=1 T="Invoice"'))
L.append(baris(30 * 3600, '1xO0-000000aaa-AA <= lama@x.com H=(h) [1.1.1.1] P=esmtpsa A=login:lama@x.com S=1 T="NB1108"'))
with open(log, 'w') as f:
    f.write('\n'.join(sorted(L)) + '\n')

a.GEO_CSV = geo
a.jalan = lambda cmd, *x, **k: (0, '10.0.0.1')  # hostname -I
a.sandi_diganti = lambda akun: time.time() if akun == 'limit@x.com' else None
asli_open, asli_ada = open, os.path.exists
a.os.path.exists = lambda p: True if p == '/var/log/exim/mainlog' else asli_ada(p)
builtins.open = lambda p, *x, **k: asli_open(log if p == '/var/log/exim/mainlog' else p, *x, **k)
try:
    r = a.akun_bobol({'jam': 24})
finally:
    builtins.open, a.os.path.exists = asli_open, asli_ada
k = {x['akun']: x for x in r['akun']}
assert set(k) == {'bobol@x.com', 'limit@x.com', 'uji@x.com', 'sembur@x.com'}, sorted(k)
assert k['bobol@x.com']['status'] == 'bahaya' and '3 negara' in k['bobol@x.com']['alasan'], k['bobol@x.com']
assert k['limit@x.com']['status'] == 'bahaya' and k['limit@x.com']['ditangani'], k['limit@x.com']
assert k['uji@x.com']['status'] == 'bahaya' and 'biLLY' in k['uji@x.com']['alasan'], k['uji@x.com']
assert k['sembur@x.com']['status'] == 'waspada' and '25 pesan/jam' in k['sembur@x.com']['alasan'], k['sembur@x.com']
assert r['akun'][-1]['akun'] == 'limit@x.com'  # yang sudah ditangani paling bawah
assert a.UJI_RE.match('NB1108') and a.UJI_RE.match('35vegzwzstxc5fsm') and not a.UJI_RE.match('Invoice Oktober 2026')
print('ok', [(x['akun'], x['status']) for x in r['akun']])
