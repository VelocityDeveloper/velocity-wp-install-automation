"""Pemeriksa kesiapan PHP 8.3 (scripts/cek_php83.php). Butuh `php` 8.3+. python3 tests/test_cek_php83.py"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

AKAR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(AKAR / 'services'))
import server_cms as c  # noqa: E402

W = Path(tempfile.mkdtemp())
T, P = W / 'wp-content/themes/t', W / 'wp-content/plugins'
T.mkdir(parents=True), (P / 'p').mkdir(parents=True), (W / 'wp-includes').mkdir()
(W / 'wp-includes/a.php').write_text("<?php define('WPINC_X', 1);")


def cek(tema, plugin='<?php', kini='7.4'):
    (T / 'functions.php').write_text(tema)
    (P / 'p/p.php').write_text(plugin)
    r = subprocess.run(['php', '--', json.dumps({'akar': str(W), 'plugin': ['p', 'satu-berkas'], 'tema': ['t'], 'kini': kini})],
                       input=(AKAR / 'scripts/cek_php83.php').read_text(), capture_output=True, text=True, check=True)
    r = json.loads(r.stdout)
    assert r['ok'], r
    return [(x['pasti'], x['baris'], x['masalah'].split(',')[0].split(' tanpa')[0]) for x in r['temuan']]


# Yang harus ketemu (bentuk asli dari tema klien, 26 Des)
assert cek('<?php\nif($a==ya){echo selected;}') == [(True, 2, 'Kata ya'), (True, 2, 'Kata selected')]
assert cek('<?php echo $r[url]; echo "$r[url] {$r[stok]}";') == [(True, 1, 'Kata url'), (True, 1, 'Kata stok')]  # "$r[url]" sah
assert cek('<?php $h=h2; f(AKMOD_DIR . "/x");') == [(True, 1, 'Kata h2'), (False, 1, 'Kata AKMOD_DIR')]
assert cek('<?php class W extends WP_Widget {\n function W(){ if(1){} } }') == [(True, 2, 'Konstruktor gaya lama W()')]
assert cek('<?php class W {\n function W(){} }') == [(False, 2, 'Konstruktor gaya lama W()')]
assert cek('<?php $f = create_function("", ""); each($a);') == [(True, 1, 'Fungsi create_function() sudah dihapus dari PHP 8'), (True, 1, 'Fungsi each() sudah dihapus dari PHP 8')]
assert cek('<?php\necho $a{0};')[0][:2] == (True, 2)

# Yang tidak boleh dilaporkan
assert cek("""<?php
namespace A; use B\\C\\{ D, E, F }; use G, H; const LOKAL = 1;
abstract class X extends Y implements I, J, K { use Q, R; const Z = 1; private ?Foo $a; function X() {} function __construct(Foo $a, ?Bar $b = null, Foo|Bar $c = null) {}
  function g(): ?Foo { return $this->each() ?? self::Z; } }
try { x(PHP_EOL, WPINC_X, LOKAL, true, NULL); } catch (Foo | Bar $e) {}
foreach (['DINAMIS' => 1] as $k => $v) define($k, $v);
echo DINAMIS, $a instanceof Foo, Foo::class; x(nama: 1); $z = $q ? WPINC_X : LOKAL; if (defined('OPSI')) echo OPSI;
if (!function_exists('split')) { function split() {} } split();
""", "<?php if (class_exists('EDD')) echo EDD_VERSI;") == []

# Kode tidak boleh dijalankan
cek(f"<?php file_put_contents('{W}/JALAN', 1);")
assert not (W / 'JALAN').exists()

# Sudah PHP 8: yang fatal sejak 8.0 bukan akibat kenaikan
assert cek('<?php if($a==ya){}', kini='8.2') == []

r = {'aktif_diketahui': True, 'temuan': []}
assert [c.php83_status(x) for x in (r, {**r, 'aktif_diketahui': False}, {**r, 'temuan': [{'pasti': False}]}, {**r, 'temuan': [{'pasti': False}, {'pasti': True}]})] \
    == ['siap', 'ragu', 'ragu', 'perlu']
print('ok')
