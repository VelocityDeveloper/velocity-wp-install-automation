#!/usr/bin/env python3
"""Gambar AI (ChatGPT gpt-image) untuk installer, lewat gateway yang sama dengan model teks.

Permintaan user 2026-11-24: banner Ruang Iklan, foto utama artikel, dan hero/tentang/layanan dibuat
ChatGPT. Foto kiriman klien tetap didahulukan pemanggil; modul ini hanya membuat gambar.

  buat(prompt)            -> Path JPEG di tembolok, atau None (mati, batas habis, gagal)
  pilihan(prompt, judul)  -> dict berbentuk hasil bank foto (url 'ai:<sidik>', path, license 'ai')

Model gambar: env VELOCITY_GAMBAR_AI_MODEL (bawaan cx/gpt-image-2 = akun ChatGPT di gateway;
gpt-image-1 ditolak akun ChatGPT). Endpoint & kunci = model default /var/lib/velocity/ai/models.json.
Matikan: VELOCITY_GAMBAR_AI=0. Batas per proses: VELOCITY_GAMBAR_AI_MAKS (bawaan 12).
Satu kali gagal (kuota, ditolak, putus) mematikan modul untuk sisa proses: pemanggil jatuh ke cara lama.

Uji tanpa jaringan: gambar_ai.py --uji      Coba satu gambar: gambar_ai.py "<prompt>" keluar.jpg
"""
import base64
import hashlib
import io
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

MODELS = Path('/var/lib/velocity/ai/models.json')
# shortcut: tembolok tidak pernah dibersihkan (±300 KB/gambar), pasang pembersih bila folder membengkak.
TEMBOLOK = Path(os.environ.get('VELOCITY_GAMBAR_AI_TEMBOLOK', '/var/lib/velocity/ai/gambar'))
MODEL = os.environ.get('VELOCITY_GAMBAR_AI_MODEL', 'cx/gpt-image-2')
MAKS = int(os.environ.get('VELOCITY_GAMBAR_AI_MAKS', '12'))
LARANGAN = (' Strictly no text, letters, numbers, captions, logos, watermarks or brand names anywhere in the image.'
            ' No recognizable real people or public figures.')
_keadaan = {'mati': os.environ.get('VELOCITY_GAMBAR_AI', '1') == '0', 'dibuat': 0}


def log(pesan):
    # stderr: velocity-logo memakai stdout untuk keluaran key=value.
    print(f'gambar-ai: {pesan}', file=sys.stderr, flush=True)


def sidik(prompt, ukuran):
    return hashlib.sha1(f'{MODEL}|{ukuran}|{prompt}'.encode()).hexdigest()[:20]


def _sambungan():
    data = json.loads(MODELS.read_text())
    m = next((x for x in data.get('models', []) if x.get('is_default') and x.get('endpoint')), None)
    m = m or next(x for x in data.get('models', []) if x.get('endpoint') and x.get('api_key'))
    return m['endpoint'].rstrip('/'), m['api_key']


def buat(prompt, ukuran='1536x1024', larangan=True):
    """larangan=False hanya untuk logo (velocity-logo): nama perusahaan memang harus tertulis."""
    prompt = ' '.join(str(prompt).split()) + (LARANGAN if larangan else '')
    tujuan = TEMBOLOK / f'{sidik(prompt, ukuran)}.jpg'
    if tujuan.is_file():
        return tujuan
    if _keadaan['mati'] or _keadaan['dibuat'] >= MAKS:
        return None
    _keadaan['dibuat'] += 1
    try:
        endpoint, kunci = _sambungan()
        badan = json.dumps({'model': MODEL, 'prompt': prompt, 'size': ukuran, 'n': 1}).encode()
        req = urllib.request.Request(endpoint + '/images/generations', data=badan, headers={
            'Authorization': f'Bearer {kunci}', 'Content-Type': 'application/json', 'User-Agent': 'velocity-installer'})
        with urllib.request.urlopen(req, timeout=240) as r:
            hasil = json.load(r)['data'][0]
        if hasil.get('b64_json'):
            mentah = base64.b64decode(hasil['b64_json'])
        else:
            with urllib.request.urlopen(urllib.request.Request(hasil['url'], headers={'User-Agent': 'velocity-installer'}),
                                        timeout=120) as r:
                mentah = r.read()
        from PIL import Image
        TEMBOLOK.mkdir(parents=True, exist_ok=True)
        sementara = tujuan.with_suffix('.tmp')
        Image.open(io.BytesIO(mentah)).convert('RGB').save(sementara, 'JPEG', quality=90, optimize=True)
        sementara.replace(tujuan)
        log(f'dibuat {tujuan.name} ({_keadaan["dibuat"]}/{MAKS})')
        return tujuan
    except urllib.error.HTTPError as e:
        alasan = f'HTTP {e.code} {e.read(200).decode(errors="replace")}'
    except Exception as e:
        alasan = type(e).__name__
    _keadaan['mati'] = True
    log(f'gagal ({alasan[:160]}), sisa proses memakai cara lama')
    return None


def pilihan(prompt, judul, ukuran='1536x1024'):
    """Bentuk sama dengan hasil bank foto paket-g-foto, supaya alur unggah yang ada bisa dipakai."""
    berkas = buat(prompt, ukuran)
    if not berkas:
        return None
    lebar, tinggi = (int(x) for x in ukuran.split('x'))
    return {'url': f'ai:{berkas.stem}', 'path': str(berkas), 'title': str(judul)[:90], 'creator': 'ChatGPT',
            'license': 'ai', 'width': lebar, 'height': tinggi, 'foreign_landing_url': f'ai:{berkas.stem}'}


def prompt_slot(isi, judul, kata):
    """Hero/tentang/layanan situs usaha: foto realistis sesuai bidang dari <domain>-tema.json."""
    usaha = ' — '.join(x for x in (isi.get('hero_judul'), str(isi.get('hero_teks') or '')[:220]) if x)
    return (f'Realistic professional photograph for the "{judul}" section of an Indonesian business website. '
            f'Scene: {kata}. Business context: {usaha}. Natural light, clean composition, high detail.')


def prompt_artikel(judul, rubrik):
    """Foto artikel berita: ilustrasi, bukan foto realistis, supaya tidak terbaca sebagai foto kejadian asli."""
    return (f'Editorial digital illustration for an Indonesian news article titled "{judul}"'
            + (f' (section: {rubrik})' if rubrik else '') + '. Show objects, places or atmosphere related to the topic,'
            ' semi-flat illustration style, clearly not a photograph.')


def prompt_latar_iklan(topik):
    return (f'Wide abstract background for an advertising banner on a news website, subtle theme of {topik}. '
            'Soft shapes, gentle depth, large calm empty areas, no focal subject.')


def _uji():
    global MAKS
    p = prompt_artikel('Harga cabai naik', 'Ekonomi')
    assert 'not a photograph' in p and 'Harga cabai naik' in p
    assert sidik('a', '1024x1024') == sidik('a', '1024x1024') != sidik('a', '1536x1024')
    MAKS, _keadaan['dibuat'] = 0, 0  # batas habis: tidak ada panggilan jaringan
    assert buat('uji tanpa jaringan ' + os.urandom(4).hex()) is None
    print('gambar_ai: uji lulus')


if __name__ == '__main__':
    if sys.argv[1:] == ['--uji']:
        _uji()
    elif len(sys.argv) == 3:
        b = buat(sys.argv[1])
        if not b:
            sys.exit(1)
        Path(sys.argv[2]).write_bytes(b.read_bytes())
        print(sys.argv[2])
    else:
        print(__doc__)
