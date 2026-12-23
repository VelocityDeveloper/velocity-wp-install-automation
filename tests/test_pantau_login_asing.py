"""Uji peringatan login luar negeri ke akun yang diserang (agen login_asing + server_pantau._otomasi_login_asing):
python3 tests/test_pantau_login_asing.py"""
import importlib.util
import os
import sys
import tempfile
import time
from pathlib import Path

akar = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
spec = importlib.util.spec_from_file_location('agen_uji', os.path.join(akar, 'scripts', 'server_pantau_agent.py'))
ag = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ag)

kini = int(time.time())
syslog = time.strftime('%b %e %H:%M:%S', time.localtime(kini - 60))
lfd = [f'{syslog} sanke lfd[1]: 1.2.3.4 (US/United States/-), 10 distributed imapd attacks on account [info@diserang.id] in the last 3600 secs - *Blocked in csf* [LF_DISTATTACK]']
dov = '\n'.join([
    f'{kini - 50}.1 sanke dovecot[1]: imap-login: Logged in: user=<info@diserang.id>, method=PLAIN, rip=70.1.1.1, lip=157.66.55.81, TLS',
    f'{kini - 40}.1 sanke dovecot[1]: imap-login: Logged in: user=<info@diserang.id>, method=PLAIN, rip=70.1.1.1, lip=157.66.55.81, TLS',
    f'{kini - 30}.1 sanke dovecot[1]: pop3-login: Logged in: user=<info@diserang.id>, method=PLAIN, rip=103.111.1.1, lip=157.66.55.81, TLS',
    f'{kini - 20}.1 sanke dovecot[1]: pop3-login: Logged in: user=<info@diserang.id>, method=PLAIN, rip=209.85.216.130, lip=157.66.55.81, TLS',
    f'{kini - 10}.1 sanke dovecot[1]: imap-login: Logged in: user=<info@diserang.id>, method=PLAIN, rip=127.0.0.1, lip=127.0.0.1, secured',
    f'{kini - 5}.1 sanke dovecot[1]: imap-login: Logged in: user=<lain@aman.id>, method=PLAIN, rip=70.2.2.2, lip=157.66.55.81, TLS',
    f'{kini - 4}.1 sanke dovecot[1]: imap-login: Login aborted: Logged out (auth failed, 2 attempts in 8 secs) (auth_failed): user=<info@diserang.id>, rip=70.3.3.3',
])
ag.baca_mundur = lambda path, batas, waktu, maks=0: iter(lfd if 'lfd' in path else [])
ag.jalan = lambda cmd, batas=30, masuk=None: (0, dov if cmd[0] == 'journalctl' else '157.66.55.81\n' if cmd[0] == 'hostname' else '')
ag.negara_ip = lambda ips: {'70.1.1.1': 'US', '103.111.1.1': 'ID', '209.85.216.130': 'US', '70.2.2.2': 'US'}
r = ag.login_asing({'jam': 2})
assert r['ok'] and r['diserang']['info@diserang.id'][0] == 1 and abs(r['diserang']['info@diserang.id'][1] - (kini - 60)) < 2, r
# hanya 70.1.1.1: ID, Gmail (209.85.128.0/17), lokal, akun tak diserang, login gagal → tidak dilaporkan
assert [(x['ip'], x['layanan'], x['n'], x['negara']) for x in r['login']] == [('70.1.1.1', 'imap', 2, 'US')], r['login']
assert ag.login_asing({'kecuali': ['info@diserang.id']})['login'] == []

sys.path.insert(0, os.path.join(akar, 'services'))
import server_pantau as sp  # noqa: E402

d = Path(tempfile.mkdtemp())
sp.DIR, sp.AKUN_OTOMATIS, sp.RIWAYAT, sp.NOTIF = d, d / 'akun.json', d / 'riwayat.jsonl', d / 'notif.json'
sp.PENGINGAT = d / 'pengingat.json'
sp.setelan_akun = lambda: {'kecuali': []}
sp._agen = lambda srv, key, p, batas=90: r
kabar = []
sp._kirim_support = lambda teks, **_: kabar.append(teks) or True
srv = {'name': 'Sanke', 'host': '157.66.55.81'}
sp._otomasi_login_asing(srv, 'kunci')
daftar = sp._otomasi_login_asing(srv, 'kunci')  # putaran berikut: IP sama tidak dikabarkan lagi
assert len(kabar) == 1 and 'info@diserang.id' in kabar[0] and '70.1.1.1 (US)' in kabar[0], kabar
assert 'asing|157.66.55.81|info@diserang.id|70.1.1.1|US' in sp._baca_json(sp.AKUN_OTOMATIS, {})
# tabel dash: akun diserang + login luar negeri yang sudah dikabarkan
assert daftar == [{'akun': 'info@diserang.id', 'ip_diblok': 1, 'terakhir': r['diserang']['info@diserang.id'][1],
                   'asing': [{'ip': '70.1.1.1', 'negara': 'US', 't': kini - 40}]}], daftar
sp._agen = lambda srv, key, p, batas=90: {'ok': False}
assert sp._otomasi_login_asing(srv, 'kunci') is None  # agen gagal → tabel lama dipakai
print('ok')
