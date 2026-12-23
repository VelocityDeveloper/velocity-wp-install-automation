"""Uji otomasi Penjaga Akun SMTP di services/server_pantau.py (agen & firewall tiruan): python3 scripts/test_server_pantau_otomasi_akun.py"""
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'services'))
import server_pantau as sp  # noqa: E402

d = Path(tempfile.mkdtemp())
sp.DIR, sp.SETELAN, sp.RIWAYAT = d, d / 'setelan.json', d / 'tindakan.jsonl'
sp.AKUN_OTOMATIS, sp.SANDI, sp.KARANTINA = d / 'akun_otomatis.json', d / 'sandi.jsonl', d / 'karantina.json'
# waktu relatif: catatan otomasi dipangkas 7 hari saat disimpan, tanggal tetap membuat tes basi (gagal sejak 6 Des 2026)
T0 = int(time.time()) - 3600
srv = {'name': 'shiro', 'host': '10.0.0.2'}
panggil, notif, blokir = [], [], []


def agen(s, key, perintah, batas=90):
    panggil.append(perintah)
    return {'ok': True, 'jumlah': 3} if perintah['aksi'] != 'ganti_sandi' else {'ok': True, 'cadangan': '/root/x', 'kuota_mb': 0, 'limit': '200'}


sp.pasang(lambda: [srv], None, lambda: 'kunci', lambda p: blokir.append(p['ip']) or ({'ok': True}, 200),
          lambda teks, server, kunci: notif.append((server, kunci, teks)))
sp._agen = agen
bahaya = {'akun': 'info.pas@pancasona.id', 'status': 'bahaya', 'alasan': 'kiriman uji "SMTP 8743134"', 'pesan': 7, 'ip': 6,
          'negara': [{'k': 'US', 'n': 5}], 'terakhir': T0, 'ditangani': False, 'ip_luar': ['24.199.90.126', '202.59.194.129']}
waspada = {**bahaya, 'akun': 'dua@x.com', 'status': 'waspada'}

# 1. mode catat: tidak ada aksi agen, 1 notif + 1 riwayat; diulang pada gelombang sama → tidak dobel
sp.SETELAN.write_text(json.dumps({'akun_mode': 'catat'}))
r = sp._otomasi_akun(srv, 'k', {'akun': [bahaya, waspada], 'tahan': []})
r = sp._otomasi_akun(srv, 'k', {'akun': [{**bahaya, 'terakhir': bahaya['terakhir'] + 600}], 'tahan': []})
assert panggil == [] and len(notif) == 1 and 'Mode catat' in notif[0][2], (panggil, notif)
assert [json.loads(b)['mode'] for b in sp.RIWAYAT.read_text().splitlines() if json.loads(b)['aksi'] == 'tahan_akun'] == ['catat']

# 2. mode tahan: tahan_akun + blokir IP luar (IP kantor 202.59.194.129 dilindungi), notif DITAHAN
sp.SETELAN.write_text(json.dumps({'akun_mode': 'tahan'}))
notif.clear()
r = sp._otomasi_akun(srv, 'k', {'akun': [bahaya, waspada], 'tahan': []})
assert [p['aksi'] for p in panggil] == ['tahan_akun'] and panggil[0]['akun'] == bahaya['akun'], panggil
assert blokir == ['24.199.90.126'], blokir
assert 'DITAHAN' in notif[0][2] and [x['akun'] for x in r['tahan']] == [bahaya['akun']]

# 3. sudah ditahan → tidak ditahan ulang; sandi diganti sesudah ditahan → lepas otomatis
panggil.clear()
t = {'akun': bahaya['akun'], 't': T0 + 75, 'alasan': 'x', 'sandi_diganti': None}
r = sp._otomasi_akun(srv, 'k', {'akun': [bahaya], 'tahan': [t]})
assert panggil == [] and len(r['tahan']) == 1
r = sp._otomasi_akun(srv, 'k', {'akun': [{**bahaya, 'ditangani': True}], 'tahan': [{**t, 'sandi_diganti': T0 + 975}]})
assert [p['aksi'] for p in panggil] == ['lepas_akun'] and r['tahan'] == [] and 'dilepas' in notif[-1][2], (panggil, notif[-1])

# 4. ganti sandi manual: sandi mudah dibaca, tersimpan 600 + draf berisi sandi
panggil.clear()
obj, kode = sp.akun_aksi({'server': srv['host'], 'akun': 'Info.Pas@pancasona.id', 'aksi': 'ganti_sandi', 'oleh': 'uji'})
assert kode == 200 and re.match(r'^[A-Z][a-z]+-[A-Z][a-z]+-[A-Z][a-z]+-\d{3}$', obj['sandi']), obj
assert panggil[0] == {'aksi': 'ganti_sandi', 'akun': 'info.pas@pancasona.id', 'sandi': obj['sandi']}
assert oct(sp.SANDI.stat().st_mode & 0o777) == '0o600'
rs = sp.riwayat_sandi()['sandi']
assert rs[0]['sandi'] == obj['sandi'] and obj['sandi'] in rs[0]['draf'] and 'info.pas@pancasona.id' in rs[0]['draf']
assert sp.akun_aksi({'server': srv['host'], 'akun': 'x@y.com', 'aksi': 'hapus', 'oleh': 'uji'})[1] == 400
assert sp.akun_aksi({'server': srv['host'], 'akun': 'x@y.com', 'aksi': 'tahan', 'oleh': ''})[1] == 400
assert len(set(sp.KATA)) == len(sp.KATA) >= 180 and all(re.match(r'^[A-Z][a-z]+$', k) for k in sp.KATA)

# 5. mode ganti_sandi (bawaan, tanpa setelan): sandi diganti + antrean dibekukan + IP luar diblokir + sandi & draf ke grup Support
sp.SETELAN.unlink()
assert sp.setelan_akun()['mode'] == 'ganti_sandi'
panggil.clear(); notif.clear(); blokir.clear()
support = []
sp._kirim_support = lambda teks: support.append(teks) or True
r = sp._otomasi_akun(srv, 'k', {'akun': [{**bahaya}, waspada], 'tahan': []})
assert [p['aksi'] for p in panggil] == ['ganti_sandi', 'tahan_pengirim'] and panggil[1]['pengirim'] == bahaya['akun'], panggil
assert blokir == ['24.199.90.126'] and r['tahan'] == []
assert r['akun'][0]['ditangani'] and r['akun'][0]['sandi_diganti']  # cache langsung "Sandi diganti", bukan "belum diganti"
sandi = panggil[0]['sandi']
assert len(support) == 1 and sandi in support[0] and '<pre>' in support[0] and 'dash.velocity.ai.id' not in support[0], support
assert 'SANDI DIGANTI' in notif[0][2] and sandi not in notif[0][2], notif  # sandi tidak bocor ke grup tim server
assert sp.riwayat_sandi()['sandi'][0]['sandi'] == sandi and sp.riwayat_sandi()['sandi'][0]['oleh'] == 'otomatis'

# 6. ganti sandi gagal → notif GAGAL, tidak dicoba ulang pada gelombang yang sama, dicoba lagi gelombang baru (>6 jam)
panggil.clear(); notif.clear(); support.clear()
sp._agen = lambda s, key, p, batas=90: panggil.append(p) or {'ok': False, 'error': 'da_menolak', 'pesan': 'x'}
b2 = {**bahaya, 'akun': 'gagal@x.com'}
sp._otomasi_akun(srv, 'k', {'akun': [b2], 'tahan': []})
sp._otomasi_akun(srv, 'k', {'akun': [{**b2, 'terakhir': b2['terakhir'] + 600}], 'tahan': []})
assert len(panggil) == 1 and support == [] and 'GAGAL ganti sandi' in notif[0][2], (panggil, notif)
sp._otomasi_akun(srv, 'k', {'akun': [{**b2, 'terakhir': b2['terakhir'] + 7 * 3600}], 'tahan': []})
assert len(panggil) == 2
print('ok', obj['sandi'])

# 7. IP karantina: akun bahaya masuk karantina server asalnya (30 hari dari login pelaku terakhir); pengecualian dilewati
sp.KARANTINA.unlink()
sanke = {'name': 'Sanke', 'host': '10.0.0.3'}
gerbang = {'name': 'Shiro', 'host': '10.0.0.2'}
sp._daftar_server = lambda: [gerbang, sanke]
sp._agen = lambda s, key, p, batas=90: {'ok': True, 'jumlah': 0} if p['aksi'] != 'ganti_sandi' else {'ok': True}
sp._kirim_support = lambda teks: True
sp._otomasi_akun(sanke, 'k', {'akun': [{**bahaya, 'akun': 'bobol@sanke.id', 'ditangani': True},
                                       {**bahaya, 'akun': 'phillip@centralautoperkasa.com'}, waspada], 'tahan': []})
kar = json.loads(sp.KARANTINA.read_text())
assert list(kar) == ['bobol@sanke.id'] and kar['bobol@sanke.id']['ip'] == '157.66.55.83', kar
assert kar['bobol@sanke.id']['terakhir'] == bahaya['terakhir']
assert sp._kunci_karantina('Domain.COM') == '*@domain.com' and sp._kunci_karantina('a b@x') is None

# 8. sinkron per server: entri ber-IP PTR cocok ditulis ke exim server itu; sanke (.83 PTR belum cocok) → cadangan shiro .184;
#    sesudah PTR .83 cocok → pindah ke exim sanke & keluar dari shiro; entri >30 hari dibuang
kirim_isi, ptr83, berkas = [], [False], {'Sanke': [], 'Shiro': []}  # berkas = isi /etc/exim.vg-ip-karantina tiap server
def agen_kar(s, key, p, batas=90):
    assert p['aksi'] == 'karantina'
    if p.get('isi') is not None:
        kirim_isi.append((s['name'], p['isi']))
        berkas[s['name']] = p['isi']
    if s['name'] == 'Sanke':
        assert p['ips'] == ['157.66.55.83'], p
        return {'ok': True, 'isi': berkas['Sanke'], 'kirim': {'remote_smtp_karantina': {'terkirim': 2, 'gagal': 0, 'tunda': 0}},
                'pengirim': {'bobol@sanke.id': 2}, 'ip': {'157.66.55.83': {'ptr': 'k3.velocity.ai.id' if ptr83[0] else None, 'cocok': ptr83[0], 'blacklist': []}}}
    assert p['ips'] == ['103.103.175.185', '103.103.175.184'], p
    return {'ok': True, 'isi': berkas['Shiro'], 'kirim': {'remote_smtp_karantina_relay': {'terkirim': 4, 'gagal': 0, 'tunda': 1}},
            'pengirim': {'bobol@sanke.id': 4},
            'ip': {'103.103.175.184': {'ptr': 'k2.velocity.ai.id', 'cocok': True, 'blacklist': []},
                   '103.103.175.185': {'ptr': 'farnaz.hutara1.com', 'cocok': False, 'blacklist': []}}}
sp._agen = agen_kar
sp.karantina_tambah(gerbang, 'spam@shiro.id', 'uji')
kar = json.loads(sp.KARANTINA.read_text())
kar['lama@sanke.id'] = {**kar['bobol@sanke.id'], 'terakhir': 1}
sp.KARANTINA.write_text(json.dumps(kar))
sp.karantina_sinkron('k', paksa=True)
assert kirim_isi == [('Shiro', [['bobol@sanke.id', '103.103.175.184']])], kirim_isi  # .185 belum cocok; sanke lewat cadangan
assert 'lama@sanke.id' not in json.loads(sp.KARANTINA.read_text())
kk = {x['server']: x for x in sp.karantina_kartu()['server']}
assert kk['Sanke']['akun'][0]['aktif'] and kk['Sanke']['cadangan'] == '103.103.175.184' and kk['Sanke']['kirim']['terkirim'] == 6, kk['Sanke']
assert kk['Sanke']['pengirim'] == {'bobol@sanke.id': 2}
assert not kk['Shiro']['ptr_cocok'] and not kk['Shiro']['akun'][0]['aktif']
kirim_isi.clear()
ptr83[0] = True
sp.karantina_sinkron('k', paksa=True)
assert sorted(kirim_isi) == [('Sanke', [['bobol@sanke.id', '157.66.55.83']]), ('Shiro', [])], kirim_isi
kk = {x['server']: x for x in sp.karantina_kartu()['server']}
assert kk['Sanke']['akun'][0]['aktif'] and kk['Sanke']['cadangan'] is None and kk['Sanke']['ptr_cocok']

# 9. tombol: lepas, kunci tak sah, server tanpa IP karantina
assert sp.karantina_aksi({'server': sanke['host'], 'kunci': 'bobol@sanke.id', 'aksi': 'lepas', 'oleh': 'uji'})[1] == 200
assert 'bobol@sanke.id' not in json.loads(sp.KARANTINA.read_text())
assert sp.karantina_aksi({'server': sanke['host'], 'kunci': 'x y', 'aksi': 'tambah', 'oleh': 'uji'})[1] == 400
assert sp.karantina_aksi({'server': sanke['host'], 'kunci': 'toko.com', 'aksi': 'tambah', 'oleh': 'uji'})[1] == 200
assert '*@toko.com' in json.loads(sp.KARANTINA.read_text())
print('ok karantina')

# 10. pernah bahaya ≤7 hari & sandi belum diganti → waspada tetap diproses (ganti sandi); sandi sudah diganti sesudahnya → tidak
panggil.clear()
sp._agen = agen
sp.AKUN_OTOMATIS.write_text(json.dumps({f"{srv['host']}|lama@x.com": bahaya['terakhir'] - 3600}))  # catatan mode catat lama
w = {**waspada, 'akun': 'lama@x.com', 'sandi_diganti': None}
r = sp._otomasi_akun(srv, 'k', {'akun': [w, {**waspada, 'akun': 'baru@x.com'}], 'tahan': []})
assert [(p['aksi'], p.get('akun') or p.get('pengirim')) for p in panggil] == [('ganti_sandi', 'lama@x.com'), ('tahan_pengirim', 'lama@x.com')], panggil
assert r['akun'][0]['status'] == 'bahaya' and 'pernah bahaya' in r['akun'][0]['alasan'] and r['akun'][1]['status'] == 'waspada'
panggil.clear()
sp.AKUN_OTOMATIS.write_text(json.dumps({f"bahaya|{srv['host']}|lama@x.com": bahaya['terakhir'] - 3600}))
sp._otomasi_akun(srv, 'k', {'akun': [{**waspada, 'akun': 'lama@x.com', 'sandi_diganti': bahaya['terakhir'] - 60}], 'tahan': []})
assert panggil == [], panggil
print('ok bahaya diingat')
