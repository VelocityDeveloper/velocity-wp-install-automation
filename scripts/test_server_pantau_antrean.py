"""Uji pengelompokan antrean email di scripts/server_pantau_agent.py: python3 scripts/test_server_pantau_antrean.py"""
import importlib.util
import os

spec = importlib.util.spec_from_file_location('agen_uji', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'server_pantau_agent.py'))
ag = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ag)
PENUH = 'a@x.com F=<> R=virtual_mailbox T=dovecot_lmtp_udp : LMTP error after RCPT TO:<a@x.com>: 552 5.2.2 <a@x.com> Quota exceeded (mailbox for user is full)'
for dari, alasan, k in (
        ('web@x.com', 'frozen by ACL', 'ditahan'), ('web@x.com', 'frozen by root', 'ditahan'),
        ('', PENUH, 'kotak_klien'), ('', 'a@gmail.com F=<> R=lookuphost T=remote_smtp : 552 5.2.2 full', 'bounce'), ('', '', 'bounce'),
        ('web@x.com', '', 'baru'), ('web@x.com', 'a@gmail.com defer : 452-4.2.2 out of storage space', 'penuh'),
        ('web@x.com', 'a@gmail.com defer : 421-4.7.28 rate limit', 'rate_limit'), ('web@x.com', 'entah kenapa', 'lain')):
    assert ag.kelompok_alasan(dari, alasan) == k, (dari, alasan, ag.kelompok_alasan(dari, alasan))
assert ag.ringkas_alasan(PENUH).startswith('552 5.2.2'), ag.ringkas_alasan(PENUH)
DSN = ('A message that you sent could not be delivered.\n  production@b.co.id\n'
       '    LMTP error after RCPT TO:<production@b.co.id>:\n'
       '    552 5.2.2 <production@b.co.id> Quota exceeded (mailbox for user is full)\n')
k, a = ag.kelompok_pantulan(DSN, 'x 550 5.1.1 no such user')
assert k == 'kotak_klien' and ag.ringkas_alasan(a).startswith('552 5.2.2'), (k, a, ag.ringkas_alasan(a))
assert ag.kelompok_pantulan('550 5.1.1 user unknown', 'x') == ('bounce', 'x')
k, a = ag.kelompok_pantulan('    LMTP error after end of data:\n    552 5.2.2 <w@h.com> Not enough disk quota\n', 'x')
assert k == 'kotak_klien' and ag.ringkas_alasan(a) == '552 5.2.2 <w@h.com> Not enough disk quota', (k, a, ag.ringkas_alasan(a))
# masih_penuh: kotak ≥100% = penuh; kotak tanpa batas + hosting '*' = penuh; tanpa batas + hosting longgar = sudah beres
KELUAR = {'doveadm': {'a@x.id': '-  STORAGE 55675 51200  108', 'b@x.id': '-  STORAGE 512026  -  0'},
          'quota': {'': '/dev/mapper/home 11790160* 10752000 11827200 none 15487 0 0'}}
ag.jalan = lambda cmd, *_: (0, KELUAR['doveadm'][cmd[-1]] if cmd[0] == 'doveadm' else KELUAR['quota'][''])
assert ag.masih_penuh('a@x.id', {}) is True
ag.jalan = lambda cmd, *_: (0, KELUAR['doveadm'][cmd[-1]] if cmd[0] == 'doveadm' else '/dev/mapper/home 1234172  2048000 2252800  55362 0 0')
assert ag.masih_penuh('b@x.id', {}) is False  # domainowners tak ada di mesin uji → pemilik kosong → tidak penuh
print('OK test_server_pantau_antrean')
