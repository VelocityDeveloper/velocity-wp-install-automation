"""Uji tab "Daftar blokir" (server_pantau_agent.daftar_blokir): python3 tests/test_pantau_blokir.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
import server_pantau_agent as a  # noqa: E402

d = tempfile.mkdtemp()


def tulis(nama, isi):
    with open(os.path.join(d, nama), 'w') as f:
        f.write(isi)
    return os.path.join(d, nama)


a.BLOKIR_LOGIN = (tulis('smtp', 'cs@klien.id:1795136057\n# komentar\n\n'), tulis('user', 'akunku:5\n'))
a.BLOKIR_PENGIRIM = tulis('senders', '*@lama.com\n*@jahat.com\n*@*.jahat.com\n')
a.BLOKIR_ACL = tulis('acl', '  deny !authenticated = *\n     sender_domains = jahat.com : *.jahat.com\n')
a.BLOKIR_CACHE = os.path.join(d, 'cache.json')
log = tulis('mainlog', '''2026-12-20 00:00:01 mulai
2026-12-20 01:00:00 E-Mail account cs@klien.id is blocked via /etc/virtual/blacklist_smtp_usernames
2026-12-20 01:00:00 H=(x) [1.2.3.4] F=<cs@klien.id> A=login:cs@klien.id rejected RCPT <z@z.com>: User account is not allowed
2026-12-21 02:03:04 E-Mail account cs@klien.id is blocked via /etc/virtual/blacklist_smtp_usernames
2026-12-21 03:00:00 H=(x) [1.2.3.4] F=<b+1=q@em1.jahat.com> rejected RCPT <cs@klien.id>: Pengirim ditolak
2026-12-21 03:30:00 H=(x) [1.2.3.4] F=<b@em1.jahat.com> rejected RCPT <penuh@klien.id>: Mailbox quota exceeded
2026-12-21 04:00:00 H=(x) [1.2.3.4] F=<b@bukanjahat.com> rejected RCPT <cs@klien.id>: Pengirim ditolak
2026-12-21 05:00:00 H=(x) [1.2.3.4] F=<b@lama.com> rejected RCPT <cs@klien.id>: 554 denied. 5.7.1 Email Blocked due to SPAM
''')
h = a.daftar_blokir(log)
assert h['sejak'] == '2026-12-20 00:00'
assert [(x['k'], x['n'], x['akhir'], x['hosting']) for x in h['login']] == [('cs@klien.id', 2, '2026-12-21 02:03', False), ('akunku', 0, '', True)]
assert [(x['k'], x['n'], x['subdomain']) for x in h['domain']] == [('jahat.com', 1, True), ('lama.com', 1, False)]
# hitungan dari cache; domain baru di aturan → dihitung ulang
tulis('mainlog', '')
assert a.daftar_blokir(log)['login'][0]['n'] == 2
tulis('senders', '*@baru.com\n')
assert a.daftar_blokir(log)['login'][0]['n'] == 0
# berkas tidak ada = daftar kosong, tidak galat
a.BLOKIR_LOGIN, a.BLOKIR_PENGIRIM, a.BLOKIR_ACL = ('/tidak/ada',), '/tidak/ada', '/tidak/ada'
assert a.daftar_blokir('/tidak/ada') == {'sejak': '', 'login': [], 'domain': []}
print('ok')
