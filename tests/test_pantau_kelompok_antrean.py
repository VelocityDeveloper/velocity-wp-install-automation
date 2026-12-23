"""Kelompok antrean exim menurut alasan tunda terakhir + status email di luar bounce. python3 tests/test_pantau_kelompok_antrean.py"""
import sys
from pathlib import Path

AKAR = Path(__file__).resolve().parent.parent
agen = {}
exec(compile((AKAR / 'scripts' / 'server_pantau_agent.py').read_text(), 'server_pantau_agent.py', 'exec'), agen)
k = agen['kelompok_alasan']
assert k('', '(Connection timed out)') == 'bounce'
assert k('a@b.id', '') == 'baru'
assert k('a@b.id', 'Received from a@b.id H=(x) [1.2.3.4] P=esmtpsa') == 'baru'
assert k('a@b.id', "x@gmail.com R=lookuphost T=remote_smtp defer H=g: 452-4.2.2 The recipient's inbox is out of storage") == 'penuh'
assert k('a@b.id', '451 The domain adilnews.com is currently suspended. Try later.') == 'suspend'
assert k('a@b.id', '421-4.7.28 Gmail has detected an unusual rate of unsolicited mail') == 'rate_limit'
assert k('a@b.id', 'x R=lookuphost T=remote_smtp defer (Connection timed out)') == 'tak_terjangkau'
assert k('a@b.id', '550-5.1.1 The email account that you tried to reach does not exist') == 'alamat_salah'
assert k('a@b.id', '451 Temporary local problem - please try later') == 'tak_terjangkau'
assert k('a@b.id', 'x@d.my.id R=lookuphost defer: host lookup did not complete') == 'tak_terjangkau'
assert k('a@b.id', '421-4.7.0 [1.2.3.4 21] Gmail has detected that this message is\\n421-4.7.0 suspicious due to the nature of the content') == 'lain'
assert k('a@b.id', '421 4.7.0 [TSS04] Messages from 1.2.3.4 temporarily deferred due to unexpected volume') == 'rate_limit'
assert k('a@b.id', '450-4.2.1 The user you are trying to contact is receiving mail at a rate that prevents') == 'penuh'
assert k('a@b.id', '451-Sender host (1.2.3.4) not yet authorized to deliver from 451-<a@b.id>') == 'tak_terjangkau'
assert k('a@b.id', '421-4.7.28 Gmail has detected an unusual rate', True) == 'ditahan'  # exim -Mf tak menulis msglog
assert k('', '(Connection timed out)', True) == 'bounce'  # bounce frozen exim sendiri
assert agen['ringkas_alasan']("x@gmail.com R=lookuphost T=remote_smtp defer H=alt4.gmail-smtp-in.l.google.com [1.2.3.4]: "
                              "SMTP error from remote mail server after RCPT TO:<x@gmail.com>: 452-4.2.2 Penuh\\n452-4.2.2 lagi") == '452-4.2.2 Penuh lagi'

sys.path.insert(0, str(AKAR / 'services'))
import server_pantau as sp  # noqa: E402

judul = lambda q: [x['judul'] for x in sp.evaluasi({'email': {'antrean': q}}, sp.AMBANG)[0]]  # noqa: E731
assert judul({'ada': True, 'total': 400, 'kelompok': {'bounce': 350, 'penuh': 50}}) == []  # bounce tak dihitung
assert len(judul({'ada': True, 'total': 50, 'kelompok': {'rate_limit': 10}})) == 1
assert judul({'ada': True, 'total': 400}) == ['Antrean email 400 pesan']  # agen lama tanpa kelompok
print('ok')
