"""Uji aksi `spam` agen pantau dengan mainlog tiruan: python3 scripts/test_server_pantau_spam.py"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server_pantau_agent as a  # noqa: E402


def baris(det, isi):
    return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time() - det)) + ' ' + isi


d = tempfile.mkdtemp()
log = os.path.join(d, 'mainlog')
with open(log + '.1', 'w') as f:  # rotasi: baris 30 jam lalu di luar jendela 24 jam
    f.write(baris(30 * 3600, '1xOld0-00000001aaa-AAAA <= x@a.com H=(h) [9.9.9.9] P=esmtpsa A=login:lama@a.com S=1 T="Lama"') + '\n')
    f.write(baris(5 * 3600, '1xMid0-00000001aaa-AAAA <= x@a.com H=(h) [9.9.9.9] P=esmtpsa A=login:spam@a.com S=1 T="Promo"') + '\n')
with open(log, 'w') as f:
    for i in range(3):
        f.write(baris(600, '1xAbc%d-00000001aaa-BBBB <= spam@a.com H=(h) [1.2.3.4] P=esmtpsa A=login:spam@a.com S=9 T="Promo"' % i) + '\n')
        f.write(baris(590, '1xAbc%d-00000001aaa-BBBB ** t@b.com R=x: 550 no' % i) + '\n')
    f.write(baris(500, '1xLoc0-00000001aaa-CCCC <= smanbeka@srv U=smanbeka P=local S=1 T="Hi \\"x\\"" from <a>') + '\n')
    f.write(baris(499, '1xLoc0-00000001aaa-CCCC => t@c.com R=lookuphost') + '\n')
    f.write(baris(400, '1xRoot-00000001aaa-DDDD <= root@srv U=root P=local S=1 T="Cron"') + '\n')
    f.write(baris(300, 'H=(x) [5.6.7.8] F=<a@b.jp> rejected RCPT <u@kosher.com>: Email blocked by zen.spamhaus.org (127.0.0.11)') + '\n')
    f.write(baris(299, 'H=(x) [5.6.7.9] F=<a@163.com> rejected RCPT <u@asaba.id>: SPF: 5.6.7.9 is not allowed to send mail from 163.com: Please see') + '\n')
    f.write(baris(298, 'H=(x) [5.6.7.9] F=<a@x.com> rejected RCPT <u@boom.com>: Sender verify failed') + '\n')
    f.write(baris(200, 'dovecot_login authenticator failed for (x) [7.7.7.7]: 535 Incorrect authentication data') + '\n')
    # per IP: baris ber-I= dan tunda tanpa I= (belum tersambung) = SATU baris IP src, bukan kembar
    f.write(baris(150, '1xOut0-00000001aaa-EEEE => t@gmail.com R=lookuphost T=remote_smtp H=g [1.1.1.1] I=[10.0.0.1] C="250 OK"') + '\n')
    f.write(baris(140, '1xOut1-00000001aaa-EEEE == t@x.com R=lookuphost T=remote_smtp defer (Connection timed out)') + '\n')
    # transport lain: tanpa I= ikut IP transport itu (m1 = 10.0.0.2), bukan IP src
    f.write(baris(130, '1xOut2-00000001aaa-EEEE => t@outlook.com R=lookuphost T=remote_smtp_m1 H=o [2.2.2.2] I=[10.0.0.2] C="250 OK"') + '\n')
    f.write(baris(120, '1xOut3-00000001aaa-EEEE == t@outlook.com R=lookuphost T=remote_smtp_m1 defer (Connection timed out)') + '\n')

a.antrean = lambda: {'ada': False}
a.ip_src_bawaan = lambda: '10.0.0.1'
os.path.exists = lambda p: p in ('/var/log/exim/mainlog', '/var/log/exim/mainlog.1')
a.os.path.exists = os.path.exists
asli_open = open
import builtins  # noqa: E402
builtins.open = lambda p, *x, **k: asli_open(log if p == '/var/log/exim/mainlog' else log + '.1' if p == '/var/log/exim/mainlog.1' else p, *x, **k)
a.os.path.getsize = lambda p: 1000
r = a.spam({'jam': 24})
builtins.open = asli_open
k = {x['pengirim']: x for x in r['keluar']}
assert set(k) == {'spam@a.com', 'smanbeka (skrip lokal)'}, k
assert k['spam@a.com']['pesan'] == 4 and k['spam@a.com']['bounce'] == 3, k['spam@a.com']
assert k['smanbeka (skrip lokal)']['terkirim'] == 1
j = {x['k']: x['n'] for x in r['tolak']['jenis']}
assert j == {'rbl': 1, 'spf': 1, 'verifikasi_pengirim': 1}, j
assert r['auth_gagal'] == 1 and r['auth_ip'][0]['k'] == '7.7.7.7'
assert sum(x[0] for x in r['per_jam']) == 5 and r['per_jam'][-1] == [4, 3], r['per_jam']
assert r['tolak']['domain'][0]['n'] == 1
pi = [(x['ip'], x['terkirim'], x['tunda'], x['tercatat']) for x in r['per_ip']]
assert sorted(pi) == [('10.0.0.1', 1, 1, True), ('10.0.0.2', 1, 1, True)], pi
print('ok', r['cakupan_jam'], r['tolak']['alasan'])
