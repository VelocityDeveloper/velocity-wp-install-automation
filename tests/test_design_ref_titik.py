"""Label template masih titik-titik = klien belum memilih. python3 tests/test_design_ref_titik.py"""
import importlib.machinery
import importlib.util
import sys
from pathlib import Path

skrip = Path(__file__).resolve().parent.parent / 'scripts'
sys.path.insert(0, str(skrip))
loader = importlib.machinery.SourceFileLoader('vct', str(skrip / 'velocity-child-theme'))
sp = importlib.util.spec_from_loader('vct', loader)
m = importlib.util.module_from_spec(sp)
loader.exec_module(m)

daftar = '\n'.join(f'https://toko{n}.velocitydeveloper.com/' for n in (1, 6, 7))
# junkapro.com 10 Des: form Toko Online langsung berisi daftar demo -> dulu terbaca toko1
assert m.design_ref('TEMPLATE YANG DIPILIH: ...........\n' + daftar) == ''
assert m.design_ref('TEMPLATE YANG DIPILIH: toko27.velocitydeveloper.com (Toko Sparepart) -\n' + daftar) == 'toko27'
# Form berita: pilihan di baris sendiri lalu langsung disusul daftar (thenewscenter.asia)
assert m.design_ref('Template yang dipilih:\nhttps://berita14.velocitydeveloper.com/\n'
                    'https://beritab1.velocitydeveloper.com/') == 'berita14'
# sembilandua-news.com 29 Des: label kosong, daftar demo berita utuh -> dulu terbaca beritab1
berita = '\n'.join(f'https://{n}.velocitydeveloper.com/' for n in ('beritab1', 'beritab2', 'berita1', 'berita2', 'berita3'))
assert m.design_ref('Template yang dipilih:\n' + berita) == ''
assert m.design_ref('Template yang dipilih:\n\nHYPERLINK "x"\n' + berita) == ''
# Pilihan ditulis sebaris label, atau di baris sendiri di atas daftar yang sama
assert m.design_ref('Template yang dipilih: berita3.velocitydeveloper.com\n' + berita) == 'berita3'
assert m.design_ref('Template yang dipilih:\nhttps://beritab1.velocitydeveloper.com/\n' + berita) == 'beritab1'
print('ok')
