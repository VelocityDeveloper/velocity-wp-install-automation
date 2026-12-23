"""Uji penilai email formulir beku (services/judol_nilai.py): python3 scripts/test_judol_nilai.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'services'))
import judol_nilai as jn  # noqa: E402

jn.SIDIK = Path(tempfile.mkdtemp()) / 'sidik.json'
KINI = 1_800_000_000
EKOR = '\n--\nThis is a notification that a contact form was submitted on your website (X https://x.com).'
CRAY = ['Hi folks, been reading this board for a while and wanted to share a few notes on the Craybet crypto casino. Before I deposit '
        'anywhere I look at who runs it and how withdrawals work, the welcome bonus terms and the live chat support quality overall.',
        'Hello everyone, been reading this board for a while and want to put down a few notes on the Craybet crypto casino. Before I sign '
        'up I look at who runs it and how withdrawals work, the welcome bonus terms and the live chat support speed overall.',
        'Hey guys, just joined after lurking for weeks and wanted to share a few notes on the Craybet crypto casino. Before I deposit I '
        'check who runs it and how withdrawals work, the welcome bonus terms and the live chat support quality overall.']
UNIK = ['Pak, kemarin barang yang saya terima ada yang retak di bagian sudut, mohon dicek dan diganti ya.',
        'Apakah bisa jadi distributor resmi untuk wilayah Kalimantan Barat? Kami punya gudang sendiri di Pontianak.',
        'Saya ingin melamar posisi staf administrasi, CV sudah saya kirim lewat email minggu lalu, mohon kabarnya.',
        'Mau tanya jadwal servis AC split dua unit di rumah daerah Ciputat, bisa hari Sabtu pagi?',
        'Tolong kirimkan katalog terbaru beserta daftar harga grosir untuk pembelian di atas seratus pcs.',
        'Kami dari sekolah dasar negeri ingin mengajukan kerja sama kunjungan edukasi untuk empat puluh siswa.',
        'Pesanan nomor yang kemarin belum sampai, ekspedisi bilang paket tertahan, bagaimana solusinya?',
        'Halo, untuk sewa tenda acara pernikahan bulan Januari di Klaten masih ada slot tanggal dua puluh?']


def unik(n):  # pesan pelanggan nyata berbeda satu sama lain
    return UNIK[n % len(UNIK)]


ASLI = 'Selamat siang, kami ingin minta penawaran peredam suara untuk ruang karaoke dan ruang meeting di kantor kami di Bekasi, ' \
       'luas sekitar 40 meter persegi. Mohon info harga dan jadwal survei minggu depan. Terima kasih.'

# 1. catatan kaki formulir dibuang: dua pesan berbeda dengan ekor sama tidak mirip; craybet spintax mirip
assert jn.mirip(jn.sidik(ASLI + EKOR), jn.sidik('Halo, apakah produk kursi rotan tersedia warna hitam? Saya butuh 12 unit untuk '
                                                'restoran baru kami di Bandung, kirim minggu ini bisa? Terima kasih banyak.' + EKOR)) < 0.05
assert jn.mirip(jn.sidik(CRAY[0] + EKOR), jn.sidik(CRAY[1])) >= jn.AMBANG_MIRIP

panggil_ai, dilepas = [], []


def ai(asli, yakin):
    def f(subjek, teks, situs):
        panggil_ai.append(situs)
        return {'asli': asli, 'yakin': yakin, 'alasan': 'uji'}
    return f


def ai_mati(*_):
    raise OSError('gateway mati')


def lepas(ids, ok=True):
    dilepas.extend(ids)
    return {'ok': ok}


def p(i, situs, tingkat='lemah', umur=60, **lain):
    return {'id': i, 't': KINI - umur, 'tingkat': tingkat, 'dari': f'a@{situs}', 'ada_isi': True, 'beku': True, 'ragu': tingkat == 'lemah',
            'formulir': True, 'kategori': ['judol'], **lain}


def teks(peta):
    return lambda ids: {i: {'from': f'a@{peta[i][0]}', 'subjek': 's', 'teks': peta[i][1] + EKOR} for i in ids if i in peta}


# 2. kampanye: c1 belum cukup situs → AI (spam); c2 mirip c1 yang sudah spam → tanpa AI; c3 (situs ke-3) → kampanye walau AI bilang asli
peta = {'c1': ('a.com', CRAY[0]), 'c2': ('b.com', CRAY[1]), 'c3': ('c.com', CRAY[2])}
h = jn.nilai('srv', [p('c1', 'a.com'), p('c2', 'b.com')], teks(peta), lepas, KINI, ai(False, 90))
assert [(x['putusan'], x['oleh']) for x in h] == [('spam', 'ai'), ('spam', 'kampanye')] and len(panggil_ai) == 1 and not dilepas, h
h = jn.nilai('srv', [p('c3', 'c.com')], teks(peta), lepas, KINI, ai(True, 99))
assert h[0]['putusan'] == 'spam' and h[0]['alasan'].startswith('kampanye: isi mirip email di 2 situs') and len(panggil_ai) == 1, h

# 3. pesan asli: ragu + AI asli → dicairkan & dikirim; sudah diputus tak dinilai ulang
peta['a1'] = ('d.com', ASLI)
h = jn.nilai('srv', [p('a1', 'd.com')], teks(peta), lepas, KINI, ai(True, 90))
assert h[0]['putusan'] == 'asli' and dilepas == ['a1'] and jn.status('srv')['a1']['oleh'] == 'ai'
assert jn.nilai('srv', [p('a1', 'd.com')], teks(peta), lepas, KINI, ai(True, 90)) == []

# 4. ragu: dilepas kecuali AI YAKIN spam; kuat: ditahan kecuali AI YAKIN asli
peta.update({'r1': ('e.com', unik(1)), 'r2': ('f.com', unik(2)), 'k1': ('g.com', unik(3)), 'k2': ('h.com', unik(4))})
assert jn.nilai('srv2', [p('r1', 'e.com')], teks(peta), lepas, KINI, ai(False, 50))[0]['putusan'] == 'asli'
assert jn.nilai('srv2', [p('r2', 'f.com')], teks(peta), lepas, KINI, ai(False, 80))[0]['putusan'] == 'spam'
assert jn.nilai('srv2', [p('k1', 'g.com', 'kuat')], teks(peta), lepas, KINI, ai(True, 60))[0]['putusan'] == 'spam'
assert jn.nilai('srv2', [p('k2', 'h.com', 'kuat')], teks(peta), lepas, KINI, ai(True, 80))[0]['putusan'] == 'asli'

# 5. AI mati: ragu ditunggu s.d. TUNGGU_LEPAS lalu dilepas; kuat tetap beku tanpa putusan
peta.update({'m1': ('i.com', unik(5)), 'm2': ('j.com', unik(6))})
assert jn.nilai('srv3', [p('m1', 'i.com', umur=600), p('m2', 'j.com', 'kuat', umur=4000)], teks(peta), lepas, KINI, ai_mati) == []
h = jn.nilai('srv3', [p('m1', 'i.com', umur=1900), p('m2', 'j.com', 'kuat', umur=4000)], teks(peta), lepas, KINI, ai_mati)
assert [(x['id'], x['oleh']) for x in h] == [('m1', 'waktu')], h

# 6. bukan calon: tidak beku, massal, phishing/uji, bukan formulir
n = len(panggil_ai)
assert jn.nilai('srv4', [p('x1', 'k.com', beku=False), p('x2', 'k.com', massal=True), p('x3', 'k.com', kategori=['phishing']),
                         p('x4', 'k.com', formulir=False, ragu=False)], teks({}), lepas, KINI, ai(True, 99)) == [] and len(panggil_ai) == n

# 7. gagal cair → putusan dibatalkan agar dicoba lagi
peta['g1'] = ('l.com', unik(7))
h = jn.nilai('srv5', [p('g1', 'l.com')], teks(peta), lambda ids: lepas(ids, False), KINI, ai(True, 90))
assert h[0].get('gagal') and 'g1' not in jn.status('srv5')
# 8. email moderasi komentar tidak masuk sidik (templat WP sama di semua situs)
jn.nilai('srv6', [{'id': 'w1', 't': KINI, 'ada_isi': True, 'dari': 'a@m.com'}],
         lambda ids: {'w1': {'from': 'a@m.com', 'subjek': '[M] Please moderate: "X"', 'teks': CRAY[0]}}, lepas, KINI)
assert jn._baca()['srv6|w1']['sid'] == []
# isi email tidak disimpan sesudah diputus
assert all('teks' not in v for k, v in jn._baca().items() if v.get('putusan'))
print('OK test_judol_nilai')
