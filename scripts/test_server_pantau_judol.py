"""Uji Penjaga Email Judol di services/server_pantau.py (agen tiruan): python3 scripts/test_server_pantau_judol.py"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'services'))
import server_pantau as sp  # noqa: E402

d = Path(tempfile.mkdtemp())
sp.DIR, sp.SETELAN, sp.RIWAYAT, sp.NOTIF = d, d / 'setelan.json', d / 'tindakan.jsonl', d / 'notif.json'
sp.judol_nilai.SIDIK = d / 'judol-sidik.json'
srv = {'name': 'sanke', 'host': '10.0.0.1'}
KINI = 1_800_000_000
panggil, data = [], {}


def agen(s, key, perintah, batas=90):
    panggil.append(perintah)
    if perintah['aksi'] == 'judol':
        return data
    return {'ok': True, 'jumlah': 2}


sp.pasang(lambda: [srv], None, lambda: 'kunci', lambda p: ({'ok': True}, 200))
sp._agen = agen


def pesan(i, tingkat, pengirim, umur=60):
    return {'id': f'id{i}', 't': KINI - umur, 'tingkat': tingkat, 'pengirim': pengirim, 'dari': pengirim, 'istilah': ['maxwin']}


def notif():
    return sp.notif_daftar()['item']


# 1. mode catat: 1 kuat + 1 lemah baru → 1 notif (hanya kuat dihitung); diulang tanpa email baru → tidak dobel; tak ada aksi tahan
data = {'ok': True, 'ada': True, 'mode': 'catat', 'pengirim_tahan': [], 'pesan': [pesan(1, 'kuat', 'a@x.com'), pesan(2, 'lemah', 'a@x.com')]}
sp.judol_periksa(srv, 'k', KINI)
sp.judol_periksa(srv, 'k', KINI + 300)
assert len(notif()) == 1 and '1 email kuat baru' in notif()[0]['isi'] and 'tab=judol' in notif()[0]['tautan'], notif()
assert [p['aksi'] for p in panggil] == ['judol', 'judol'], panggil

# 2. mode catat, 5 kuat dalam 1 jam → notif "akan ditahan" sekali per 24 jam, tanpa judol_atur
data['pesan'] = [pesan(i, 'kuat', 'b@x.com') for i in range(10, 15)]
sp.judol_periksa(srv, 'k', KINI)
sp.judol_periksa(srv, 'k', KINI + 600)
assert sum('akan ditahan' in x['isi'] for x in notif()) == 1, notif()
assert not any(p['aksi'] == 'judol_atur' for p in panggil), panggil

# 3. mode tahan: 5 kuat → judol_atur tambah + tahan_pengirim antrean + riwayat; 4 kuat (pengirim lain) atau kuat lama → tidak
panggil.clear()
data = {'ok': True, 'ada': True, 'mode': 'tahan', 'pengirim_tahan': [],
        'pesan': [pesan(i, 'kuat', 'c@x.com') for i in range(20, 25)] + [pesan(i, 'kuat', 'skripuser') for i in range(30, 34)]
        + [pesan(i, 'kuat', 'lama@x.com', umur=4000) for i in range(40, 46)]}
sp.judol_periksa(srv, 'k', KINI)
aksi = [(p['aksi'], p.get('tambah') or p.get('pengirim')) for p in panggil if p['aksi'] != 'judol']
assert aksi == [('judol_atur', 'c@x.com'), ('tahan_pengirim', 'c@x.com')], aksi
riw = [json.loads(b) for b in sp.RIWAYAT.read_text().splitlines()]
assert riw[-1]['aksi'] == 'tahan_judol' and riw[-1]['oleh'] == 'otomatis' and riw[-1]['jumlah'] == 2, riw
assert 'ditahan' in notif()[0]['judul'], notif()[0]

# 4. pengirim sudah di daftar tahan → tidak ditahan ulang; login skrip (tanpa @) tidak memanggil tahan_pengirim antrean
panggil.clear()
data['pengirim_tahan'] = ['c@x.com']
data['pesan'] += [pesan(35, 'kuat', 'skripuser')]
sp.judol_periksa(srv, 'k', KINI)
aksi = [(p['aksi'], p.get('tambah') or p.get('pengirim')) for p in panggil if p['aksi'] != 'judol']
assert aksi == [('judol_atur', 'skripuser')], aksi

# 5. tombol: tanpa oleh ditolak; mode tidak sah ditolak; lepas → judol_atur lepas + lepas_pengirim
assert sp.judol_aksi({'server': '10.0.0.1', 'mode': 'tahan'})[1] == 400
assert sp.judol_aksi({'server': '10.0.0.1', 'oleh': 'uji', 'mode': 'hapus'})[1] == 400
panggil.clear()
assert sp.judol_aksi({'server': '10.0.0.1', 'oleh': 'uji', 'lepas': 'c@x.com'})[1] == 200
assert [p['aksi'] for p in panggil] == ['judol_atur', 'lepas_pengirim'], panggil

# 6. server tanpa Penjaga Email Judol → tanpa notif
n = len(notif())
data = {'ok': True, 'ada': False}
sp.judol_periksa(srv, 'k', KINI)
assert len(notif()) == n

# 7. kategori (7 Des sore): notif menyebut kategori; baris tanpa `kategori` dihitung judol
data = {'ok': True, 'ada': True, 'mode': 'catat', 'pengirim_tahan': [],
        'pesan': [{**pesan(50, 'kuat', 'd@x.com'), 'kategori': ['phishing']}, {**pesan(51, 'kuat', 'd@x.com'), 'kategori': ['phishing', 'uji']},
                  pesan(52, 'kuat', 'd@x.com')]}
sp.judol_periksa(srv, 'k', KINI)
assert '(judol, phishing, uji)' in notif()[0]['judul'] and 'judol 1, phishing 2, uji 1' in notif()[0]['isi'], notif()[0]

# 8. isi lengkap (agen): id tidak sah ditolak (cegah ../), berkas ada dibaca, bersihkan >30 hari & tandai ada_isi
import importlib.util, os, tempfile  # noqa: E402
spec = importlib.util.spec_from_file_location('agen_uji', os.path.join(os.path.dirname(__file__), 'server_pantau_agent.py'))
ag = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ag)
ag.JUDOL_ISI = tempfile.mkdtemp()
open(os.path.join(ag.JUDOL_ISI, 'ABC-123.json'), 'w').write('{"subjek": "x"}')
open(os.path.join(ag.JUDOL_ISI, 'LAMA-123.json'), 'w').write('{}')
# 8. spam_form kuat ≥5/jam (formulir situs diserang) → tidak ditahan per pengirim, juga dalam mode tahan (10 Des)
panggil.clear()
data = {'ok': True, 'ada': True, 'mode': 'tahan', 'pengirim_tahan': [],
        'pesan': [{**pesan(i, 'kuat', 'situsform'), 'kategori': ['spam_form']} for i in range(60, 66)]
        + [{**pesan(i, 'kuat', 'situsform2'), 'kategori': ['judol', 'spam_form']} for i in range(70, 76)]
        + [{**pesan(i, 'kuat', 'situsform3'), 'kategori': ['judol'], 'formulir': True} for i in range(90, 96)]}
sp.judol_periksa(srv, 'k', KINI)
assert [p for p in panggil if p['aksi'] != 'judol'] == [], panggil

# 9. lonceng diam untuk deteksi lemah & spam formulir (12 Des), email tetap ditandai sudah dilihat
n = len(notif())
data['pesan'] = [pesan(80, 'lemah', 'e@x.com'), {**pesan(81, 'kuat', 'situsform'), 'kategori': ['judol'], 'formulir': True}]
sp.judol_periksa(srv, 'k', KINI)
assert len(notif()) == n and 'id80' in json.loads(sp.NOTIF.read_text())['lihat']['10.0.0.1'], notif()[0]

os.utime(os.path.join(ag.JUDOL_ISI, 'LAMA-123.json'), (0, 0))
assert ag.judol_isi({'id': '../../etc/passwd'})['error'] == 'id_tidak_sah'
assert ag.judol_isi({'id': 'ABC-123'}) == {'ok': True, 'isi': {'subjek': 'x'}}
assert ag.judol_isi_bersihkan() == {'ABC-123'} and not os.path.exists(os.path.join(ag.JUDOL_ISI, 'LAMA-123.json'))
# 10. spam formulir dipisah dari email berbahaya; phishing/uji & email biasa tetap email berbahaya
def fm(kat, cuplikan, subjek='x', i='TAK-ADA-1'):
    return ag.judol_formulir({'id': i, 'kategori': kat, 'cuplikan': cuplikan, 'subjek': subjek})


open(os.path.join(ag.JUDOL_ISI, 'EKOR-123.json'), 'w').write('{"bagian": [{"isi": "casino\\n--\\nThis e-mail was sent from a contact form on X"}]}')
assert fm(['spam_form'], '') and fm(['judol'], '', '[X] Mohon moderasi: "Y"') and fm(['judol'], 'casino', i='EKOR-123')
assert fm(['judol'], 'Nama : craybet Email : a@b.com Mesage : casino') and fm(['judol'], 'Name A Company B Phone 1 Email a@b.ru casino')
assert not fm(['judol'], 'Daftar slot gacor maxwin, email kami a@b.com') and not fm(['judol'], 'casino', i='ABC-123')
assert not fm(['phishing', 'spam_form'], 'Message Body: x') and not fm(['uji'], 'Name A Email a@b.com')
# 11. format formulir craybet shiro 15 Des: label di tengah, "new message from the contact form", "Dari: … Isi Pesan:"
assert fm(['judol'], 'Data Boking Nama: craybet_ikea Email: mk@wageonn.com No Hp: 5148711 Pesan: casino')
assert fm(['judol'], 'You have received a new message from the contact form: Name: craybet Mobile Phone: 1 Email: v@wageonn.com')
assert fm(['judol'], 'Dari: craybet_oqea p@wageonn.com Subjek: craybet Isi Pesan: Hello everyone casino')
assert not fm(['judol'], 'Promo slot gacor, daftar sekarang. Nama situs: X. Hubungi email kami a@b.com')
open(os.path.join(ag.JUDOL_ISI, 'EKOR-CF7.json'), 'w').write('{"bagian": [{"isi": "casino\\n--\\nThis is a notification that a contact form was submitted on your website (X)"}]}')
assert fm(['judol'], 'casino', i='EKOR-CF7')
# 12. pengaman massal: ≥20 formulir kuat/jam dari satu pengirim → bukan formulir; 19 → tetap formulir
ps = [{'id': f'm{i}', 't': KINI + i * 60, 'tingkat': 'kuat', 'pengirim': 'skrip', 'formulir': True} for i in range(20)]
ps += [{'id': f'n{i}', 't': KINI + i * 60, 'tingkat': 'kuat', 'pengirim': 'situs', 'formulir': True} for i in range(19)]
ag.judol_massal(ps)
assert all(p['massal'] and not p['formulir'] for p in ps[:20]) and all(p['formulir'] and 'massal' not in p for p in ps[20:])
assert not sp._dari_formulir({'formulir': False, 'massal': True, 'kategori': ['spam_form']})
# 13. tanda "sudah dicek" tab Spam formulir: spam hanya menandai; asli melepas email beku; hanya email formulir yang diterima
sp.JUDOL_TINJAU = d / 'judol_tinjau.json'
sp._judol_cache.clear()
data = {'ok': True, 'ada': True, 'mode': 'tahan', 'pengirim_tahan': [], 'pesan': [
    {**pesan('F1', 'lemah', 'situs'), 'formulir': True, 'beku': True}, {**pesan('F2', 'lemah', 'situs'), 'formulir': True, 'beku': False},
    {**pesan('PH', 'kuat', 'situs'), 'formulir': False, 'beku': True}]}
t = {'server': '10.0.0.1', 'oleh': 'uji', 'id': 'idF1'}
panggil.clear()
assert sp.judol_tinjau_aksi({**t, 'oleh': '', 'nilai': 'spam'})[0]['error'] == 'invalid_oleh'
assert sp.judol_tinjau_aksi({**t, 'nilai': 'hapus'})[0]['error'] == 'nilai_tidak_dikenal'
assert sp.judol_tinjau_aksi({**t, 'id': 'idPH', 'nilai': 'asli'})[1] == 404  # phishing beku tak boleh lepas lewat tombol ini
assert sp.judol_tinjau_aksi({**t, 'nilai': 'spam'})[1] == 200 and not any(p['aksi'] == 'judol_lepas' for p in panggil)
tanda = {p['id']: p['tinjau'] for p in sp.judol('10.0.0.1')['pesan']}
assert tanda['idF1']['v'] == 'spam' and tanda['idF1']['oleh'] == 'uji' and tanda['idF2'] is None, tanda
assert sp.judol_tinjau_aksi({**t, 'id': 'idF2', 'nilai': 'asli'})[0]['dilepas'] is False
assert sp.judol_tinjau_aksi({**t, 'nilai': 'asli'})[0]['dilepas'] is True
assert [p['ids'] for p in panggil if p['aksi'] == 'judol_lepas'] == [['idF1']], panggil
assert sp.judol_tinjau_aksi({**t, 'nilai': 'batal'})[1] == 200 and sp.judol('10.0.0.1')['pesan'][0]['tinjau'] is None
sp._agen = lambda s, k, p, b=90: data if p['aksi'] == 'judol' else {'ok': False, 'error': 'timeout'}
assert sp.judol_tinjau_aksi({**t, 'nilai': 'asli'})[1] == 500 and sp.judol('10.0.0.1')['pesan'][0]['tinjau'] is None  # gagal lepas → tak ditandai
print('OK test_server_pantau_judol')
