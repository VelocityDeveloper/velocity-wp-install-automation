<?php
/**
 * Cek kesiapan PHP 8.3 satu situs WordPress: kode tema & plugin AKTIF dibaca (token + `php -l`), TIDAK dijalankan.
 * Dijalankan memakai PHP 8.3 server sebagai pemilik akun, dari scripts/server_cms_agent.py (aksi php83):
 *   php -- '{"akar": "/home/u/domains/d/public_html", "plugin": ["slug"], "tema": ["slug"], "kini": "7.4"}' < cek_php83.php
 * kini = PHP situs sekarang. Sudah PHP 8 → hanya salah tulis yang baru muncul di 8.3 yang dilaporkan (sisanya sudah fatal sejak 8.0).
 * Mencetak JSON {ok, berkas, jumlah, temuan: [{pasti, bagian, berkas, baris, masalah}]}; pasti = fatal bila baris itu dijalankan.
 * Tidak bisa melihat galat yang bergantung isi data (mis. count(null)) → 'siap' tetap perlu uji halaman.
 */
error_reporting(0);
ini_set('memory_limit', '512M');
const MAKS_BERKAS = 20000, MAKS_UKURAN = 3000000, MAKS_TEMUAN = 60;
// Ada di PHP 7.4, tidak ada lagi di 8.3 (+ yang sudah hilang sejak 7.0 tetapi masih sering tertinggal di tema lama)
const FUNGSI_HILANG = ['create_function', 'each', 'get_magic_quotes_gpc', 'get_magic_quotes_runtime', 'money_format', 'is_real',
    'convert_cyr_string', 'ezmlm_hash', 'fgetss', 'gzgetss', 'hebrevc', 'image2wbmp', 'jpeg2wbmp', 'png2wbmp', 'read_exif_data',
    'restore_include_path', 'mbereg', 'mberegi', 'mbereg_replace', 'mberegi_replace', 'mbsplit', 'mysql_connect', 'mysql_query',
    'mysql_fetch_array', 'mysql_fetch_assoc', 'mysql_num_rows', 'mysql_real_escape_string', 'ereg', 'eregi', 'ereg_replace',
    'eregi_replace', 'split', 'spliti', 'set_magic_quotes_runtime', 'session_register', 'call_user_method'];

function berkas_php($jalur) {
    if (is_file($jalur)) return [$jalur];
    if (!is_dir($jalur)) return [];
    $out = [];
    $it = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($jalur, FilesystemIterator::SKIP_DOTS),
        RecursiveIteratorIterator::LEAVES_ONLY, RecursiveIteratorIterator::CATCH_GET_CHILD);
    foreach ($it as $f) {
        if ($f->isFile() && strtolower($f->getExtension()) === 'php') $out[] = $f->getPathname();
    }
    return $out;
}

/** Nama konstanta & fungsi yang didefinisikan (atau dijaga defined()/function_exists()) di teks ini. */
function kumpulkan($teks, &$konst, &$fungsi) {
    if (preg_match_all('/\b(?:define|defined|maybe_define_constant|define_constant)\s*\(\s*[\'"]\\\\?(?:\w+\\\\)*(\w+)[\'"]/i', $teks, $m)) $konst += array_flip($m[1]);
    // Nama huruf besar dalam kutip = biasanya define() lewat daftar/perulangan ('AIOSEO_DIR' => ...)
    if (preg_match_all('/[\'"]([A-Z][A-Z0-9_]{2,})[\'"]/', $teks, $m)) $konst += array_flip($m[1]);
    if (preg_match_all('/\bconst\s+(?:\w+\s+)?(\w+)\s*=/', $teks, $m)) $konst += array_flip($m[1]);
    if (preg_match_all('/\bfunction\s+&?\s*(\w+)\s*\(|\bfunction_exists\s*\(\s*[\'"](\w+)[\'"]/i', $teks, $m)) {
        $fungsi += array_flip(array_map('strtolower', array_filter(array_merge($m[1], $m[2]))));
    }
}

/** Temuan [pasti, baris, masalah] satu berkas dari urutan token. */
function periksa($teks, $konst, $fungsi, $plugin) {
    static $bawaan = null;
    $bawaan ??= array_flip(['true', 'false', 'null', 'self', 'static', 'parent', 'inf', 'nan']);
    $t = [];
    $kutip = false; $kurung = 0; // "$a[nama]" sah tanpa kutip; "{$a[nama]}" tidak
    foreach (token_get_all($teks) as $x) {
        $id = is_array($x) ? $x[0] : $x;
        if ($id === T_WHITESPACE || $id === T_COMMENT || $id === T_DOC_COMMENT) continue;
        if (!$kurung && ($id === '"' || $id === '`')) $kutip = !$kutip;
        elseif ($id === T_START_HEREDOC) $kutip = true;
        elseif ($id === T_END_HEREDOC) $kutip = false;
        elseif ($id === T_CURLY_OPEN || $id === T_DOLLAR_OPEN_CURLY_BRACES) $kurung = 1;
        elseif ($kurung && $id === '{') $kurung++;
        elseif ($kurung && $id === '}') $kurung--;
        elseif ($kutip && !$kurung) continue;
        $t[] = [$id, is_array($x) ? $x[1] : $x, is_array($x) ? $x[2] : ($t ? $t[count($t) - 1][2] : 1)];
    }
    $out = [];
    $nilai = [T_IS_EQUAL, T_IS_NOT_EQUAL, T_IS_IDENTICAL, T_IS_NOT_IDENTICAL, '=', '[', '.', '!', T_ECHO, T_PRINT, T_OPEN_TAG_WITH_ECHO,
        T_RETURN, T_DOUBLE_ARROW, T_BOOLEAN_AND, T_BOOLEAN_OR, T_LOGICAL_AND, T_LOGICAL_OR, T_CASE];
    $n = count($t);
    $ns = false;
    $kelas = null; $dalam = 0; // kelas yang sedang dibaca + kedalaman kurung kurawal di dalamnya
    for ($i = 0; $i < $n; $i++) {
        [$id, $isi, $baris] = $t[$i];
        $lalu = $t[$i - 1][0] ?? null; $depan = $t[$i + 1][0] ?? null;
        if ($id === T_NAMESPACE && $depan !== T_NS_SEPARATOR) $ns = true;
        if ($id === '{' || $id === T_CURLY_OPEN || $id === T_DOLLAR_OPEN_CURLY_BRACES) $dalam += $kelas ? 1 : 0;
        if ($id === '}' && $kelas && --$dalam === 0) {
            if ($kelas['lama'] && !$kelas['baru'] && !$ns) {
                $out[] = [(bool) $kelas['induk'], $kelas['lama'], "Konstruktor gaya lama {$kelas['nama']}(), ganti jadi __construct()"];
            }
            $kelas = null;
        }
        if ($id === T_CLASS && $lalu !== T_DOUBLE_COLON && $depan === T_STRING && !$kelas) {
            $kelas = ['nama' => $t[$i + 1][1], 'induk' => ($t[$i + 2][0] ?? null) === T_EXTENDS, 'lama' => 0, 'baru' => false];
            $dalam = 0;
        }
        if ($id === T_FUNCTION && $kelas && $dalam === 1) {
            $nama = strtolower($t[$i + 1][0] === '&' ? $t[$i + 2][1] : $t[$i + 1][1]);
            if ($nama === '__construct') $kelas['baru'] = true;
            if ($nama === strtolower($kelas['nama'])) $kelas['lama'] = $baris;
        }
        // Daftar nama kelas, bukan konstanta
        if (in_array($id, [T_IMPLEMENTS, T_EXTENDS, T_USE, T_CONST, T_INSTEADOF], true)) {
            // '{' sesudah '\\' = use A\{B, C}: masih daftar nama
            while ($i + 1 < $n && !in_array($t[$i + 1][0], [';', '('], true) && !($t[$i + 1][0] === '{' && $t[$i][0] !== T_NS_SEPARATOR)) $i++;
            continue;
        }
        if ($id !== T_STRING) continue;
        $kecil = strtolower($isi);
        if ($depan === '(') {
            if (in_array($kecil, FUNGSI_HILANG, true) && !isset($fungsi[$kecil])
                && !in_array($lalu, [T_OBJECT_OPERATOR, T_NULLSAFE_OBJECT_OPERATOR, T_DOUBLE_COLON, T_FUNCTION, T_NEW, '&'], true)) {
                $out[] = [true, $baris, "Fungsi {$isi}() sudah dihapus dari PHP 8"];
            }
            continue;
        }
        if (isset($konst[$isi]) || isset($bawaan[$kecil]) || in_array($depan, [T_DOUBLE_COLON, T_NS_SEPARATOR, T_VARIABLE, '{', '|', '&', T_ELLIPSIS], true)) continue;
        $pakai = in_array($lalu, $nilai, true)
            || ($lalu === '?' && in_array($depan, [':', '.'], true))
            || (in_array($lalu, ['(', ','], true) && in_array($depan, [')', ',', '.', T_IS_EQUAL, T_IS_NOT_EQUAL], true));
        // HURUF_BESAR di plugin hampir selalu milik plugin lain yang tidak terpasang (kodenya tidak dijalankan) → tidak dilaporkan
        $besar = $isi === strtoupper($isi);
        if ($pakai && !($besar && $plugin)) $out[] = [!$besar, $baris, "Kata {$isi} tanpa tanda kutip (konstanta tidak dikenal)"];
    }
    return $out;
}

/** `php -l` banyak berkas sekaligus: [berkas => [baris, pesan]]. */
function salah_tulis($daftar, $php = PHP_BINARY) {
    $out = [];
    foreach (array_chunk($daftar, 300) as $c) {
        $p = proc_open(array_merge([$php, '-d', 'display_errors=stderr', '-d', 'log_errors=0', '-d', 'error_reporting=' . (E_ERROR | E_PARSE | E_COMPILE_ERROR), '-l'], $c),
            [1 => ['file', '/dev/null', 'w'], 2 => ['pipe', 'w']], $pipa);
        if (!$p) return null;
        $teks = stream_get_contents($pipa[2]);
        proc_close($p);
        if (preg_match_all('/^(?:PHP )?(?:Parse|Fatal) error:\s+(.*) in (\/.*\.php) on line (\d+)$/mi', $teks, $m, PREG_SET_ORDER)) {
            foreach ($m as $x) $out[$x[2]] ??= [(int) $x[3], $x[1]];
        }
    }
    return $out;
}

function cek($p) {
    $wpc = $p['akar'] . '/wp-content';
    $bagian = ['mu-plugin' => $wpc . '/mu-plugins'];
    foreach ($p['tema'] as $s) $bagian["tema $s"] = "$wpc/themes/$s";
    foreach ($p['plugin'] as $s) $bagian["plugin $s"] = is_dir("$wpc/plugins/$s") ? "$wpc/plugins/$s" : "$wpc/plugins/$s.php";
    $berkas = [];
    foreach ($bagian as $nama => $jalur) foreach (berkas_php($jalur) as $f) $berkas[$f] ??= $nama;
    if (count($berkas) > MAKS_BERKAS) return ['ok' => false, 'error' => 'terlalu_banyak_berkas'];
    $konst = get_defined_constants(); $fungsi = [];
    $inti = array_merge(berkas_php($p['akar'] . '/wp-includes'), berkas_php($p['akar'] . '/wp-admin'),
        glob($p['akar'] . '/*.php') ?: [], glob($wpc . '/*.php') ?: [], glob(dirname($p['akar']) . '/wp-config.php') ?: []);
    foreach (array_merge($inti, array_keys($berkas)) as $f) if (filesize($f) <= MAKS_UKURAN) kumpulkan((string) file_get_contents($f), $konst, $fungsi);
    $salah = salah_tulis(array_keys($berkas));
    $php8 = version_compare($p['kini'] ?? '7.4', '8.0', '>=');
    if ($salah && $php8) {
        $lama = '/usr/local/php' . str_replace('.', '', $p['kini']) . '/bin/php';
        // shortcut: satu berkas sekali jalan, `php -l` banyak berkas baru ada sejak 8.3
        foreach (array_keys($salah) as $f) if (is_executable($lama) && salah_tulis([$f], $lama)) unset($salah[$f]);
    }
    if ($salah === null) return ['ok' => false, 'error' => 'php_l_gagal'];
    $temuan = [];
    foreach ($berkas as $f => $nama) {
        $isi = isset($salah[$f]) ? [[true, $salah[$f][0], 'Salah tulis: ' . $salah[$f][1]]]
            : (filesize($f) > MAKS_UKURAN ? [[false, 0, 'Berkas terlalu besar, tidak diperiksa']] : ($php8 ? [] : periksa((string) file_get_contents($f), $konst, $fungsi, str_starts_with($nama, 'plugin'))));
        foreach ($isi as [$pasti, $baris, $masalah]) {
            $temuan[] = ['pasti' => $pasti, 'bagian' => $nama, 'berkas' => substr($f, strlen($wpc) + 1), 'baris' => $baris, 'masalah' => mb_substr($masalah, 0, 200)];
        }
    }
    usort($temuan, fn($a, $b) => [$b['pasti'], $a['berkas'], $a['baris']] <=> [$a['pasti'], $b['berkas'], $b['baris']]);
    return ['ok' => true, 'berkas' => count($berkas), 'jumlah' => count($temuan), 'temuan' => array_slice($temuan, 0, MAKS_TEMUAN)];
}

echo json_encode(cek(json_decode($argv[1], true)), JSON_INVALID_UTF8_SUBSTITUTE | JSON_UNESCAPED_SLASHES), "\n";
