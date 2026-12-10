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
print('ok')
