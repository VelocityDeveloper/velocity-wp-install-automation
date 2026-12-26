<script setup>
// Pantauan Realtime (VelocityGuard): antrean email, spam, percobaan peretasan, DDoS, dan kesehatan sistem semua server
// dalam satu panel. Data: GET /api/servers/pantau (services/server_pantau.py; agen scripts/server_pantau_agent.py
// diperiksa tiap 30 dtk, jendela bergulir 5 menit). Tindakan terukur: POST /api/servers/pantau/aksi {server, id}
// — hanya usulan yang masih berlaku di snapshot terakhir; nilai metrik sebelum & sesudah dicatat di riwayat.
import { ref, computed, reactive, watch } from 'vue'
import Ikon from '../components/Ikon.vue'
import PelakuAkun from '../components/PelakuAkun.vue'
import { namaAkun } from '../akun.js'
import { konfirmasi } from '../konfirmasi.js'
import { kirim, minta, pakaiPolling, waktuLalu } from '../api.js'
import { tabUrl } from '../laravel.js'

const pan = pakaiPolling('/api/servers/pantau', 10000)
// Ringkasan kerentanan CMS (hasil scan terakhir per server, tanpa SSH); rincian & perbaikan di /server/cms
const cms = pakaiPolling('/api/servers/cms', 300000)
const cmsSrv = computed(() => (cms.data.value?.servers || []).filter((s) => s.ringkas))
const cmsTotal = computed(() => cmsSrv.value.reduce((t, s) => {
  for (const k of ['situs', 'rentan', 'kritis', 'tinggi', 'sedang', 'inti_usang', 'php_usang', 'php_segera']) t[k] += s.ringkas[k] || 0
  return t
}, { situs: 0, rentan: 0, kritis: 0, tinggi: 0, sedang: 0, inti_usang: 0, php_usang: 0, php_segera: 0 }))
const d = computed(() => pan.data.value || {})
const servers = computed(() => d.value.server || [])
const KAT = [
  { k: 'email', label: 'Antrean Email', ikon: 'email' },
  { k: 'spam', label: 'Spam', ikon: 'peringatan' },
  { k: 'retas', label: 'Percobaan Peretasan', ikon: 'kunci' },
  { k: 'ddos', label: 'DDoS & Koneksi', ikon: 'waf' },
  { k: 'sistem', label: 'Sistem', ikon: 'server' },
]
const WARNA = { normal: 'hijau', waspada: 'kuning', bahaya: 'merah' }
const LABEL = { normal: 'Normal', waspada: 'Waspada', bahaya: 'Bahaya' }
const nilaiRapi = (v) => (typeof v === 'number' ? Number(v.toFixed(1)).toLocaleString('id-ID') : v)
const judulRapi = (t) => String(t).replace(/(\d+)\.0(?=%|\s|$)/g, '$1')
const AKSI = {
  blokir_ip: 'Blokir IP 1 jam', hapus_frozen: 'Hapus email frozen', tahan_pengirim: 'Bekukan antrean pengirim',
  lepas_pengirim: 'Lepas antrean pengirim', jalankan_antrean: 'Proses antrean',
  tahan_akun: 'Tahan akun email', lepas_akun: 'Lepas akun email', ganti_sandi: 'Ganti sandi email',
  pengamanan_akun: 'Amankan akun dibobol (sandi diganti, info Support)',
  karantina_masuk: 'Masuk IP karantina spam', karantina_keluar: 'Keluar IP karantina spam',
  login_asing: 'Login luar negeri ke akun yang diserang (kabar Support)',
}
const PESAN = {
  invalid_oleh: 'Masuk dulu lewat tombol "Masuk dengan VD.net" — setiap tindakan dicatat atas nama akun Anda.',
  login_diperlukan: 'Sesi login habis. Klik "Masuk dengan VD.net" di kanan atas.',
  usulan_kedaluwarsa: 'Kondisi sudah berubah — usulan ini tidak berlaku lagi di pemeriksaan terakhir.',
  ip_dilindungi: 'IP ini dilindungi (kantor, Cloudflare, atau crawler resmi).',
  ip_kantor: 'IP kantor tidak boleh diblokir.', ada_di_whitelist: 'IP ada di whitelist server.',
  salin_cadangan_gagal: 'Salinan cadangan gagal dibuat — tidak ada email yang dihapus.',
  forbidden: 'Ditolak: hanya bisa dijalankan dari halaman dashboard ini.', timeout: 'Server tidak menjawab (timeout).',
  akun_tidak_ada: 'Akun email tidak ada di server ini.', domain_tidak_dikenal: 'Domain akun tidak ada di server ini.',
  kunci_tidak_sah: 'Baris email ini tidak dikenali server — muat ulang halaman.',
  da_menolak: 'DirectAdmin menolak ganti sandi.', hash_tidak_cocok: 'DirectAdmin menerima, tapi sandi baru belum terbaca di passwd — cek manual.',
}
const pesan = reactive({ teks: '', galat: false })
const lapor = (teks, galat = false) => Object.assign(pesan, { teks, galat })
const angka = (n) => (n == null ? '—' : Number(n).toLocaleString('id-ID'))

const jumlah = (f) => servers.value.reduce((a, s) => a + (s.ok ? (f(s.data) || 0) : 0), 0)
// Antrean per alasan tunda terakhir (agen: antrean.kelompok). perhatian = butuh tindakan kita; sisanya selesai sendiri.
const KEL = [
  { k: 'rate_limit', label: 'Dibatasi penerima (rate limit/reputasi)', warna: 'var(--bahaya)', perhatian: true },
  { k: 'suspend', label: 'Domain tujuan di-suspend', warna: 'var(--waspada)', perhatian: true },
  { k: 'kotak_klien', label: 'Kotak email/hosting klien kita penuh', warna: 'color-mix(in srgb, var(--bahaya) 50%, var(--waspada))', perhatian: true },
  { k: 'lain', label: 'Alasan lain', warna: 'var(--ungu)', perhatian: true },
  { k: 'tak_terjangkau', label: 'Server tujuan tak terjangkau', warna: 'var(--aksen)' },
  { k: 'alamat_salah', label: 'Alamat penerima tidak ada', warna: 'var(--ram)' },
  { k: 'penuh', label: 'Kotak penerima penuh', warna: 'var(--teal)' },
  { k: 'baru', label: 'Baru, belum dicoba', warna: 'var(--garis-kuat)' },
  { k: 'ditahan', label: 'Spam yang kita bekukan (terhapus sendiri setelah 3 hari)', warna: 'var(--teks-3)' },
  { k: 'bounce', label: 'Bounce sistem <> (terhapus sendiri)', warna: 'var(--garis)' },
]
const perhatian = (q) => (q?.kelompok ? KEL.filter((x) => x.perhatian).reduce((a, x) => a + (q.kelompok[x.k] || 0), 0) : null)
const adaKelompok = computed(() => servers.value.some((s) => s.ok && s.data.email?.antrean?.kelompok))
// Akun email yang login SMTP sukses dengan pola pelaku (24 jam) dan sandinya belum diganti sesudahnya
const bobol = (x) => (x?.retas?.akun_bobol || []).filter((a) => !a.ditangani)
const jamMenit = (t) => (t ? new Date(t * 1000).toLocaleString('id-ID', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—')
const ubin = computed(() => ({
  email: adaKelompok.value
    ? { utama: jumlah((x) => perhatian(x.email?.antrean)), sat: 'pesan antrean perlu perhatian', ket: `dari ${angka(jumlah((x) => x.email?.antrean?.total))} di antrean · ${angka(jumlah((x) => x.email?.antrean?.kotak_penuh?.filter((k) => k.masih_penuh).length))} kotak klien penuh ·${angka(jumlah((x) => x.email?.antrean?.kelompok?.ditahan))} spam dibekukan · ${angka(jumlah((x) => x.email?.antrean?.kelompok?.bounce))} bounce · ${angka(jumlah((x) => x.email?.log?.terkirim))} terkirim / 5 mnt` }
    : { utama: jumlah((x) => x.email?.antrean?.total), sat: 'pesan di antrean', ket: `${angka(jumlah((x) => x.email?.antrean?.frozen))} frozen · ${angka(jumlah((x) => x.email?.log?.terkirim))} terkirim / 5 mnt` },
  spam: { utama: jumlah((x) => (x.email?.log?.spam_ditolak || 0) + (x.email?.log?.rbl_ditolak || 0)), sat: 'spam/RBL ditolak / 5 mnt', ket: `${angka(jumlah((x) => x.email?.log?.dilarang_kirim))} kiriman akun ditahan` },
  retas: { utama: jumlah((x) => x.retas?.lfd?.blokir), sat: 'IP penyerang diblokir LFD / 5 mnt (tanpa crawler/bot)', ket: `${angka(jumlah((x) => bobol(x).length))} akun email dibobol · ${angka(jumlah((x) => x.retas?.waf?.tolak))} ditolak WAF · ${angka(jumlah((x) => x.email?.log?.auth_gagal))} login email gagal` },
  ddos: { utama: jumlah((x) => x.ddos?.syn_recv), sat: 'koneksi SYN_RECV', ket: `${angka(jumlah((x) => x.ddos?.web))} koneksi web aktif` },
  sistem: { utama: servers.value.filter((s) => s.ok && s.status?.sistem !== 'normal').length, sat: 'server perlu perhatian', ket: `${servers.value.filter((s) => !s.ok).length} server tak terjangkau` },
}))
const statusKat = (k) => {
  const t = servers.value.map((s) => (s.ok ? s.status?.[k] : 'waspada'))
  return t.includes('bahaya') ? 'bahaya' : t.includes('waspada') ? 'waspada' : 'normal'
}
const usulan = computed(() => servers.value.flatMap((s) => (s.usulan || []).map((u) => ({ ...u, server: s.name, host: s.host })))
  .sort((a, b) => (b.tingkat === 'bahaya') - (a.tingkat === 'bahaya')))
const sinyal = computed(() => servers.value.flatMap((s) => (s.sinyal || []).map((x) => ({ ...x, server: s.name })))
  .sort((a, b) => (b.tingkat === 'bahaya') - (a.tingkat === 'bahaya')))

// Status gabungan di bilah atas: server tak terjangkau dihitung bahaya
const TINGKAT_N = { normal: 0, waspada: 1, bahaya: 2 }
const umum = computed(() => {
  const per = servers.value.map((s) => {
    if (!s.ok) return { nama: s.name, t: 'bahaya', kat: ['tak terjangkau'] }
    const t = Object.values(s.status || {}).reduce((a, x) => (TINGKAT_N[x] > TINGKAT_N[a] ? x : a), 'normal')
    return { nama: s.name, t, kat: KAT.filter((k) => s.status?.[k.k] === t).map((k) => k.label.toLowerCase()) }
  })
  const t = per.reduce((a, x) => (TINGKAT_N[x.t] > TINGKAT_N[a] ? x.t : a), 'normal')
  const teks = (tk) => per.filter((x) => x.t === tk).map((x) => `${x.nama} (${x.kat.join(', ')})`).join(' · ')
  return { t, judul: { normal: 'Semua normal', waspada: 'Perlu dipantau', bahaya: 'Perlu tindakan' }[t], bahaya: teks('bahaya'), waspada: teks('waspada') }
})

const pilih = tabUrl('server', '')
const srv = computed(() => servers.value.find((s) => s.host === pilih.value) || null)
// Bagian bawah: satu tab terlihat sekaligus supaya halaman tidak memanjang
const bagian = tabUrl('bagian', 'riwayat', { boleh: ['riwayat', 'karantina', 'sandi'] })
// Panel "Keamanan email" di rincian server (19 Des 2026): satu tab terlihat, tiap tab = penjelasan + tabel
const tabSurel = tabUrl('surel', 'penuh', { boleh: ['penuh', 'ditolak', 'phishing', 'terusan', 'blokir'] })
const tabEmail = (srv) => {
  const e = srv.data.email || {}
  return [
    { k: 'penuh', label: 'Kotak klien penuh', n: kotakPenuh(srv).length, merah: true },
    { k: 'ditolak', label: 'Email ditolak filter', n: e.ditolak ? belumDicek(srv).length : undefined, merah: true },
    { k: 'phishing', label: 'Phishing masuk', n: e.terusan?.phishing_masuk },
    { k: 'terusan', label: 'Terusan berbahaya', n: e.terusan?.akan_ditahan, merah: true },
    { k: 'blokir', label: 'Daftar blokir', n: e.blokir ? e.blokir.login.length + e.blokir.domain.length : undefined },
  ]
}
// Tab "Daftar blokir" (21 Des 2026): isi dari server, alasan dari blokir_alasan.json di server dash
const alasanBlokir = (srv, x) => d.value.blokir_alasan?.[`${srv.host}|${x.k}`] || {}
const BUKTI = { log: ['hijau', 'ada bukti'], dugaan: ['kuning', 'dugaan'] }
const lencanaBukti = (srv, x) => BUKTI[alasanBlokir(srv, x).bukti] || ['abu', 'tidak tercatat']
const waktuLog = (s) => (s ? jamMenit(Date.parse(`${s.replace(' ', 'T')}:00+07:00`) / 1000) : '—')
// Tinjauan tab "Email ditolak filter" (20 Des 2026): tim menandai baris "belum pasti spam" → POST /api/servers/pantau/tinjau,
// disimpan di server dash (tolak_tinjau.json, kunci host|t|dari|rcpt). Filter spam tidak diubah oleh tombol ini.
const BATAS_TOLAK = 15 // skor tolak rspamd, sama dengan email_ditolak() di scripts/server_pantau_agent.py
const kunciTolak = (x) => `${x.t}|${x.dari}|${x.ke[0] || ''}`
// Log tolak hanya berisi email tanpa login akun, jadi pengirim berdomain penerima = memakai nama klien dari server luar.
const domainEmail = (a) => (a || '').split('@').pop().toLowerCase()
const pakaiDomainKlien = (x) => !!domainEmail(x.dari) && x.ke.some((k) => domainEmail(k) === domainEmail(x.dari))
// Email berdomain pengirim + subjek sama dengan yang sudah ditandai Spam ikut dianggap spam (21 Des 2026). Email gratisan
// (gmail dll.) harus alamat yang sama. Tidak berlaku bila subjek kosong, pengirim dikenal, atau ada yang ditandai salah blokir.
const EMAIL_GRATIS = /^(gmail|googlemail|yahoo|ymail|outlook|hotmail|live|msn|icloud|aol|proton|protonmail)\./
const kunciMirip = (dari, subjek) => {
  const s = (subjek || '').slice(0, 200).trim().toLowerCase()
  const domain = (dari || '').split('@').pop()
  return s && domain ? `${EMAIL_GRATIS.test(domain) ? dari : domain}|${s}` : ''
}
const tinjauMirip = computed(() => {
  const peta = {}
  for (const [k, v] of Object.entries(d.value.tolak_tinjau || {})) {
    const m = kunciMirip(k.split('|')[2], v.subjek)
    if (m && peta[m]?.v !== 'salah') peta[m] = v
  }
  return peta
})
const tinjauTolak = (srv, x) => {
  const tepat = d.value.tolak_tinjau?.[`${srv.host}|${kunciTolak(x)}`]
  if (tepat || x.dikenal) return tepat
  const m = tinjauMirip.value[kunciMirip(x.dari, x.subjek)]
  return m?.v === 'spam' ? { ...m, mirip: true } : undefined
}
const belumDicek = (srv) => (srv.data.email?.ditolak?.daftar || []).filter((x) => x.perlu_cek && !tinjauTolak(srv, x))
const tinjauTerakhir = (srv) => (srv.data.email?.ditolak?.daftar || []).map((x) => tinjauTolak(srv, x)).filter(Boolean).sort((a, b) => b.t - a.t)[0]
const alasanCek = (x) => (x.dikenal ? `Pengirim dikenal: ${x.dikenal}` : `Skor tipis ${x.skor} (batas tolak ${BATAS_TOLAK})`)
async function tinjau(srv, x, nilai) {
  if (nilai === 'salah' && !await konfirmasi({
    judul: 'Tandai salah blokir?',
    teks: `Email dari ${x.dari || '—'} ke ${x.ke.join(', ')} ditandai email asli. Grup Notif support diberi kabar agar pengirim dimasukkan daftar putih. Filter spam tidak berubah otomatis.`,
    tombol: 'Tandai salah blokir', kelas: 'bahaya',
  })) return
  const k = srv.host + kunciTolak(x)
  sedang[k] = true
  try {
    await kirim('/api/servers/pantau/tinjau', { server: srv.host, kunci: kunciTolak(x), nilai, oleh: namaAkun.value, dari: x.dari, ke: x.ke.join(', '), subjek: x.subjek })
    lapor({ spam: 'Ditandai spam (benar ditolak).', salah: 'Ditandai salah blokir, kabar terkirim ke grup Notif support.', batal: 'Tanda dibatalkan.' }[nilai])
    pan.muatUlang()
  } catch (e) { lapor(PESAN[e.message] || e.message, true) } finally { sedang[k] = false }
}
// nama simbol rspamd → bahasa sederhana (sisanya tampil apa adanya)
const SIMBOL = {
  RBL_SPAMHAUS_XBL: 'IP pengirim di daftar hitam Spamhaus', RBL_SPAMHAUS_CSS: 'IP pengirim di daftar hitam Spamhaus',
  RBL_SPAMHAUS_SBL: 'IP pengirim di daftar hitam Spamhaus', RBL_MAILSPIKE_WORST: 'IP pengirim berreputasi terburuk',
  DBL_PHISH: 'tautan phishing terdaftar', DBL_SPAM: 'domain spam terdaftar', PH_SURBL_MULTI: 'tautan phishing terdaftar',
  URIBL_BLACK: 'tautan di daftar hitam', SURBL_MULTI: 'tautan di daftar hitam', SPAM_FLAG: 'ditandai spam oleh pengirim',
  VIOLATED_DIRECT_SPF: 'menyamar domain lain (SPF)', R_SPF_FAIL: 'SPF gagal', DMARC_POLICY_REJECT: 'domain pengirim menolak (DMARC)',
  FORGED_OUTLOOK_HTML: 'meniru Outlook', HFILTER_HOSTNAME_UNKNOWN: 'server pengirim tanpa nama host', HFILTER_HELO_BADIP: 'HELO tidak wajar',
  RDNS_NONE: 'IP tanpa nama balik', MISSING_MID: 'tanpa Message-ID', CLAM_VIRUS: 'virus (ClamAV)', VG_LAMPIRAN_BAHAYA: 'lampiran program berbahaya',
  FUZZY_DENIED: 'mirip spam yang dikenal', BAYES_SPAM: 'dinilai spam (bayes)', HIDDEN_TEXT: 'teks tersembunyi', PHISHING: 'tautan menyamar',
}
const kotakPenuh = (srv) => (srv.data.email?.antrean?.kotak_penuh || []).filter((x) => x.masih_penuh)
const kotakBeres = (srv) => (srv.data.email?.antrean?.kotak_penuh || []).filter((x) => !x.masih_penuh)
const namaSimbol = (s) => { const k = String(s).replace(/\(.*$/, ''); return SIMBOL[k] || k }
const BATAS_RIWAYAT = 15
const riwayatSemua = ref(false)
// Akun email yang diserang tebak sandi tersebar (lfd LF_DISTATTACK 48 jam; agen login_asing, tiap 5 menit) + login BERHASIL
// dari luar negeri yang sudah dikabarkan ke Support (20 Des 2026). Akun berlogin luar negeri tampil paling atas.
const diserang = (s) => s?.data?.retas?.akun_diserang || []
const jamPendek = (w) => {
  const a = new Date(w * 1000)
  return a.toDateString() === new Date().toDateString()
    ? a.toLocaleTimeString('id-ID', { hour: '2-digit', minute: '2-digit' })
    : a.toLocaleDateString('id-ID', { day: 'numeric', month: 'short' })
}
const teksAsing = (a) => a.asing.map((x) => `${x.ip} (${x.negara}) ${jamMenit(x.t)}`).join(', ')
const tindakan = computed(() => (riwayatSemua.value ? d.value.tindakan || [] : (d.value.tindakan || []).slice(0, BATAS_RIWAYAT)))
const jumlahKar = computed(() => kar.value.server.reduce((a, k) => a + k.akun.length, 0))
const baru = computed(() => (d.value.t ? Math.max(...servers.value.map((s) => s.data?.t || 0)) : 0))
const sedang = reactive({})

async function jalankan(u) {
  const ok = await konfirmasi({
    judul: `${AKSI[u.aksi]} · ${u.server}`,
    teks: `${u.target !== 'semua' ? `Target: ${u.target}\n` : ''}Dampak: ${u.dampak}\nAlasan: ${u.alasan}\n\nNilai "${u.ukur.satuan}" dicatat sekarang dan diukur ulang otomatis sesudahnya.`,
    tombol: AKSI[u.aksi], kelas: u.tingkat === 'bahaya' ? 'bahaya' : '',
  })
  if (!ok) return
  sedang[u.host + u.id] = true
  try {
    await kirim('/api/servers/pantau/aksi', { server: u.host, id: u.id, oleh: namaAkun.value })
    lapor(`${AKSI[u.aksi]} di ${u.server} berhasil — efeknya muncul di Riwayat tindakan setelah pemeriksaan berikutnya.`)
    pan.muatUlang()
  } catch (e) { lapor(PESAN[e.message] || e.message, true) } finally { sedang[u.host + u.id] = false }
}
async function lepas(t) {
  if (!await konfirmasi({ judul: 'Lepas antrean pengirim?', teks: `${t.target} di ${t.server} — pesan yang dibekukan akan dikirim lagi.`, tombol: 'Lepas' })) return
  try { await kirim('/api/servers/pantau/lepas', { server: t.host, pengirim: t.target, oleh: namaAkun.value }); lapor('Antrean dilepas.'); pan.muatUlang() }
  catch (e) { lapor(PESAN[e.message] || e.message, true) }
}
// Penjaga Akun SMTP: akun ditahan (ACL exim, SMTP luar ditolak, webmail tetap) & ganti sandi + riwayat sandi
const ditahan = (s, akun) => (s?.data?.retas?.akun_tahan || []).find((x) => x.akun === akun)
const tahanLain = (s) => (s?.data?.retas?.akun_tahan || []).filter((x) => !(s.data.retas.akun_bobol || []).some((a) => a.akun === x.akun))
async function akunAksi(s, akun, aksi) {
  const teks = {
    tahan: `${akun} di ${s.name}: login SMTP dari luar ditolak dan antreannya dibekukan. Webmail tetap bisa dipakai.`,
    lepas: `${akun} di ${s.name}: penahanan dicabut, antrean yang dibekukan dikirim lagi. Pastikan sandinya sudah diganti.`,
    ganti_sandi: `${akun} di ${s.name}: sandi diganti ke sandi acak yang mudah dibaca. Perangkat klien (Outlook/HP) langsung putus sampai sandi baru dimasukkan. Sandi & draf pesan klien tersimpan di "Riwayat ganti sandi".`,
  }[aksi]
  if (!await konfirmasi({ judul: `${AKSI[aksi === 'tahan' ? 'tahan_akun' : aksi === 'lepas' ? 'lepas_akun' : 'ganti_sandi']}?`, teks, tombol: aksi === 'ganti_sandi' ? 'Ganti sandi' : aksi === 'tahan' ? 'Tahan' : 'Lepas', kelas: aksi === 'lepas' ? '' : 'bahaya' })) return
  sedang[s.host + akun] = true
  try {
    const r = await kirim('/api/servers/pantau/akun', { server: s.host, akun, aksi, oleh: namaAkun.value })
    if (aksi === 'ganti_sandi') { lapor(`Sandi ${akun} sudah diganti. Sandi & draf pesan klien ada di tab "Riwayat ganti sandi" di bawah.`); await muatSandi(r.akun); bagian.value = 'sandi' }
    else lapor(aksi === 'tahan' ? `${akun} ditahan.` : `${akun} dilepas.`)
    pan.muatUlang()
  } catch (e) { lapor(PESAN[e.message] || e.message, true) } finally { sedang[s.host + akun] = false }
}
// IP Karantina Spam: pengirim berriwayat spam keluar lewat IP khusus per server
const kar = computed(() => d.value.karantina || { server: [] })
const tgl = (t) => (t ? new Date(t * 1000).toLocaleDateString('id-ID', { day: 'numeric', month: 'short' }) : '—')
const karBaru = reactive({})
async function karAksi(k, kunci, aksi) {
  kunci = (kunci || '').trim()
  if (!kunci) return
  const teks = aksi === 'tambah'
    ? `Email dari ${kunci} di ${k.server} akan keluar lewat ${k.ip} selama ${kar.value.hari} hari. Isi domain saja (tanpa @) untuk semua alamat di domain itu.`
    : `${kunci} di ${k.server} kembali memakai IP biasa.`
  if (!await konfirmasi({ judul: aksi === 'tambah' ? 'Masukkan ke IP karantina?' : 'Lepas dari IP karantina?', teks, tombol: aksi === 'tambah' ? 'Masukkan' : 'Lepas' })) return
  sedang['kar' + k.host + kunci] = true
  try {
    await kirim('/api/servers/pantau/karantina', { server: k.host, kunci, aksi, oleh: namaAkun.value })
    lapor(aksi === 'tambah' ? `${kunci} masuk karantina.` : `${kunci} dilepas dari karantina.`)
    if (aksi === 'tambah') karBaru[k.host] = ''
    pan.muatUlang()
  } catch (e) { lapor(PESAN[e.message] || e.message, true) } finally { sedang['kar' + k.host + kunci] = false }
}
const sandi = reactive({ buka: false, daftar: [], lihat: {}, memuat: false })
async function muatSandi(tampil) {
  sandi.memuat = true
  try {
    sandi.daftar = (await minta('/api/servers/pantau/sandi')).sandi
    sandi.buka = true
    if (tampil) sandi.lihat[sandi.daftar.find((x) => x.akun === tampil)?.t + tampil] = true
  } catch (e) { lapor(PESAN[e.message] || e.message, true) } finally { sandi.memuat = false }
}
watch(bagian, (b) => { if (b === 'sandi' && !sandi.buka && !sandi.memuat) muatSandi() }, { immediate: true })
async function salin(teks, apa) {
  try { await navigator.clipboard.writeText(teks); lapor(`${apa} disalin.`) } catch { lapor('Gagal menyalin — pilih teksnya lalu salin manual.', true) }
}

async function periksaSekarang() {
  try { await kirim('/api/servers/pantau/aksi', { server: servers.value[0]?.host, aksi: 'periksa', oleh: namaAkun.value }); lapor('Pemeriksaan dimulai, data diperbarui dalam ±10 detik.') }
  catch (e) { lapor(PESAN[e.message] || e.message, true) }
}

// Garis tren 1 jam dari titik [t, antrean, frozen, auth_gagal, spam, lfd, waf, syn_recv, web, load]
function garis(titik, kol) {
  const i = (d.value.kolom_titik || []).indexOf(kol)
  const v = (titik || []).map((x) => x[i]).filter((x) => x != null)
  if (v.length < 2) return ''
  const maks = Math.max(...v, 1)
  return v.map((x, j) => `${((j / (v.length - 1)) * 100).toFixed(1)},${(28 - (x / maks) * 26).toFixed(1)}`).join(' ')
}
const TREN = [
  { kol: 'antrean', label: 'Antrean email' }, { kol: 'spam', label: 'Spam ditolak' }, { kol: 'auth_gagal', label: 'Login email gagal' },
  { kol: 'lfd', label: 'Blokir LFD' }, { kol: 'waf', label: 'Tolak WAF' }, { kol: 'syn_recv', label: 'SYN_RECV' },
  { kol: 'web', label: 'Koneksi web' }, { kol: 'load', label: 'Load' },
]
const akhir = (titik, kol) => { const i = (d.value.kolom_titik || []).indexOf(kol); return titik?.length ? titik[titik.length - 1][i] : null }
const selisih = (t) => (t.sebelum == null || t.sesudah == null ? null : t.sesudah - t.sebelum)
</script>

<template>
  <div class="halaman">
    <header class="kepala-halaman">
      <div>
        <h1>Pantauan Realtime</h1>
        <p class="redup">Email, spam, peretasan, DDoS, dan kesehatan semua server. Diperiksa tiap {{ d.interval || 30 }} dtk · angka = {{ (d.jendela || 300) / 60 }} menit terakhir.</p>
      </div>
      <div class="kepala-aksi">
        <span class="langsung" :class="{ basi: baru && Date.now() / 1000 - baru > 120 }"><i></i>{{ baru ? `diperbarui ${waktuLalu(baru)}` : 'menunggu data…' }}</span>
        <button type="button" class="tombol kecil garis" @click="periksaSekarang"><Ikon nama="ulang" :ukuran="16" /> Periksa sekarang</button>
        <div class="nama-saya"><span class="redup">Dicatat sebagai</span><PelakuAkun id="nama-pantau" /></div>
      </div>
    </header>
    <p v-if="pesan.teks" class="pesan-status" :class="pesan.galat ? 'bahaya' : 'baik'" role="status">{{ pesan.teks }}</p>
    <p v-if="pan.memuat.value && !servers.length" class="redup">Memuat…</p>
    <p v-else-if="!servers.length" class="redup">Belum ada data — pemeriksaan pertama berjalan sesudah layanan dashboard dimulai (±30 dtk).</p>

    <template v-else>
      <!-- Status gabungan -->
      <div class="status-umum" :class="umum.t">
        <Ikon :nama="umum.t === 'normal' ? 'centang' : 'peringatan'" :ukuran="20" />
        <div>
          <b>{{ umum.judul }}</b>
          <span v-if="umum.bahaya" class="su-baris"><span class="lencana merah">Bahaya</span> {{ umum.bahaya }}</span>
          <span v-if="umum.waspada" class="su-baris"><span class="lencana kuning">Waspada</span> {{ umum.waspada }}</span>
          <span v-if="umum.t === 'normal'" class="su-baris redup">{{ servers.length }} server, semua metrik di bawah ambang.</span>
        </div>
        <a v-if="usulan.length" href="#judul-usulan" class="su-hitung">{{ usulan.length }} tindakan menunggu</a>
      </div>

      <!-- Ubin ringkasan per kategori -->
      <div class="ubin-baris">
        <div v-for="k in KAT" :key="k.k" class="ubin" :class="statusKat(k.k)">
          <div class="ubin-kepala"><Ikon :nama="k.ikon" :ukuran="16" /> <span class="ubin-label" :title="k.label">{{ k.label }}</span> <span class="lencana" :class="WARNA[statusKat(k.k)]">{{ LABEL[statusKat(k.k)] }}</span></div>
          <b class="ubin-angka">{{ angka(ubin[k.k].utama) }}</b>
          <span class="redup">{{ ubin[k.k].sat }}</span>
          <small class="redup blok">{{ ubin[k.k].ket }}</small>
        </div>
      </div>

      <div class="dua-kolom">
        <!-- Tindakan terukur -->
        <section class="kartu" aria-labelledby="judul-usulan">
          <div class="kartu-judul"><h2 id="judul-usulan"><Ikon nama="perisai" :ukuran="16" /> Tindakan terukur <span v-if="usulan.length" class="hitung">{{ usulan.length }}</span></h2>
            <span class="redup kecil-teks">Tidak otomatis: tiap tombol menyebut dampaknya, efeknya diukur ulang.</span></div>
          <p v-if="!usulan.length" class="bersih"><Ikon nama="centang" :ukuran="16" /> Tidak ada tindakan yang perlu diambil sekarang.</p>
          <ul class="daftar">
            <li v-for="u in usulan" :key="u.host + u.id" class="usulan" :class="u.tingkat">
              <div class="usulan-isi">
                <div class="baris-atas">
                  <span class="lencana" :class="WARNA[u.tingkat]">{{ LABEL[u.tingkat] }}</span>
                  <b>{{ u.server }}</b>
                  <span class="redup">·</span>
                  <span>{{ AKSI[u.aksi] }}</span>
                  <code v-if="u.aksi !== 'hapus_frozen' && u.target !== 'semua'" class="putus target">{{ u.target }}</code>
                </div>
                <p class="redup kecil-teks">{{ u.alasan }}</p>
                <p class="dampak"><Ikon nama="peringatan" :ukuran="14" /> <span>{{ u.dampak }}</span></p>
              </div>
              <button type="button" class="tombol kecil" :class="u.tingkat === 'bahaya' ? 'bahaya' : 'waspada'" :disabled="sedang[u.host + u.id]" @click="jalankan(u)">
                {{ sedang[u.host + u.id] ? 'Menjalankan…' : 'Jalankan' }}</button>
            </li>
          </ul>
        </section>

        <!-- Sinyal -->
        <section class="kartu" aria-labelledby="judul-sinyal">
          <div class="kartu-judul"><h2 id="judul-sinyal"><Ikon nama="peringatan" :ukuran="16" /> Sinyal aktif <span v-if="sinyal.length" class="hitung">{{ sinyal.length }}</span></h2></div>
          <p v-if="!sinyal.length" class="bersih"><Ikon nama="centang" :ukuran="16" /> Semua metrik di bawah ambang.</p>
          <ul class="sinyal">
            <li v-for="(x, i) in sinyal" :key="i">
              <span class="lencana" :class="WARNA[x.tingkat]">{{ LABEL[x.tingkat] }}</span>
              <b>{{ x.server }}</b>
              <span class="sinyal-judul">{{ judulRapi(x.judul) }}<small v-if="Array.isArray(x.ambang)" class="redup"> · ambang {{ x.ambang.map(nilaiRapi).join(' / ') }}</small></span>
              <span class="kat redup"><Ikon :nama="KAT.find((k) => k.k === x.kat)?.ikon" :ukuran="13" /> {{ KAT.find((k) => k.k === x.kat)?.label }}</span>
            </li>
          </ul>
        </section>
      </div>

      <!-- Kerentanan CMS: ringkasan scan WordPress terakhir per server -->
      <section v-if="cmsSrv.length" class="kartu" aria-labelledby="judul-cms">
        <div class="kartu-judul"><h2 id="judul-cms"><Ikon nama="virus" :ukuran="16" /> Kerentanan CMS <span v-if="cmsTotal.rentan" class="hitung">{{ angka(cmsTotal.rentan) }}</span></h2>
          <RouterLink to="/server/cms" class="kecil-teks">Rincian &amp; perbaiki →</RouterLink></div>
        <div class="tabel-wadah">
          <table class="tabel">
            <thead><tr><th scope="col">Server</th><th scope="col">Situs WP</th><th scope="col">Situs rentan</th><th scope="col">Kritis</th><th scope="col">Tinggi</th><th scope="col">Sedang</th><th scope="col">Inti WP usang</th><th scope="col">PHP usang</th><th scope="col">Scan terakhir</th></tr></thead>
            <tbody>
              <tr v-for="s in cmsSrv" :key="s.host">
                <td><RouterLink :to="{ path: '/server/cms', query: { s: s.name } }"><b>{{ s.name }}</b></RouterLink></td>
                <td>{{ angka(s.ringkas.situs) }}</td>
                <td><b>{{ angka(s.ringkas.rentan) }}</b></td>
                <td><span v-if="s.ringkas.kritis" class="lencana merah">{{ angka(s.ringkas.kritis) }}</span><span v-else class="redup">0</span></td>
                <td><span v-if="s.ringkas.tinggi" class="lencana kuning">{{ angka(s.ringkas.tinggi) }}</span><span v-else class="redup">0</span></td>
                <td>{{ angka(s.ringkas.sedang) }}</td>
                <td>{{ angka(s.ringkas.inti_usang) }}<span class="kecil">terbaru {{ s.wp_terbaru || '-' }}</span></td>
                <td v-if="s.ringkas.php_usang === undefined" class="redup">-<span class="kecil">belum dicek</span></td>
                <td v-else><span v-if="s.ringkas.php_usang" class="lencana merah">{{ angka(s.ringkas.php_usang) }}</span><span v-else class="redup">0</span><span class="kecil">{{ angka(s.ringkas.php_segera) }} segera habis</span></td>
                <td>{{ waktuLalu(s.diambil) }}<span class="kecil">{{ s.oleh || '' }}</span></td>
              </tr>
            </tbody>
            <tfoot v-if="cmsSrv.length > 1"><tr><th scope="row">Total</th><td>{{ angka(cmsTotal.situs) }}</td><td><b>{{ angka(cmsTotal.rentan) }}</b></td><td>{{ angka(cmsTotal.kritis) }}</td><td>{{ angka(cmsTotal.tinggi) }}</td><td>{{ angka(cmsTotal.sedang) }}</td><td>{{ angka(cmsTotal.inti_usang) }}</td><td>{{ cmsSrv.some((s) => s.ringkas.php_usang !== undefined) ? angka(cmsTotal.php_usang) : '-' }}</td><td></td></tr></tfoot>
          </table>
        </div>
      </section>

      <!-- Matriks server + rincian server terpilih tepat di bawahnya -->
      <section class="kartu" aria-labelledby="judul-matriks">
        <div class="kartu-judul"><h2 id="judul-matriks"><Ikon nama="server" :ukuran="16" /> Semua server</h2><span class="redup kecil-teks">Klik baris untuk rincian &amp; tren 1 jam</span></div>
        <div class="tabel-wadah">
          <table class="tabel matriks">
            <thead><tr><th scope="col">Server</th><th scope="col">Antrean</th><th scope="col">Spam</th><th scope="col">Peretasan</th><th scope="col">DDoS</th><th scope="col">Sistem</th></tr></thead>
            <tbody>
              <tr v-for="s in servers" :key="s.host" class="bisa-klik" :class="{ terpilih: pilih === s.host }" tabindex="0"
                  @click="pilih = pilih === s.host ? '' : s.host" @keydown.enter="pilih = pilih === s.host ? '' : s.host">
                <td><b>{{ s.name }}</b><span class="kecil">{{ s.ok ? waktuLalu(s.data.t) : `gagal: ${s.error}` }}</span></td>
                <template v-if="s.ok">
                  <td><span class="titik" :class="WARNA[s.status.email]"></span><template v-if="s.data.email?.antrean?.ada">{{ angka(s.data.email.antrean.total) }} pesan</template><span v-else class="redup">tanpa email</span><span class="kecil">{{ !s.data.email?.antrean?.ada ? '' : s.data.email.antrean.kelompok ? `${angka(perhatian(s.data.email.antrean))} perlu perhatian · ${angka(s.data.email.antrean.kelompok.ditahan || 0)} dibekukan · ${angka(s.data.email.antrean.kelompok.bounce || 0)} bounce` : `${angka(s.data.email.antrean.frozen)} frozen` }}</span></td>
                  <td><span class="titik" :class="WARNA[s.status.spam]"></span>{{ angka((s.data.email?.log?.spam_ditolak || 0) + (s.data.email?.log?.rbl_ditolak || 0)) }} ditolak<span class="kecil">{{ angka(s.data.email?.log?.dilarang_kirim || 0) }} kiriman ditahan</span></td>
                  <td><span class="titik" :class="WARNA[s.status.retas]"></span>{{ angka(s.data.retas.lfd.blokir) }} penyerang diblokir<span class="kecil">{{ angka(s.data.retas.waf.tolak) }} WAF{{ s.data.email?.log ? ` · ${angka(s.data.email.log.auth_gagal)} login gagal` : '' }}{{ bobol(s.data).length ? ` · ${bobol(s.data).length} akun email dibobol` : '' }}</span></td>
                  <td><span class="titik" :class="WARNA[s.status.ddos]"></span>{{ angka(s.data.ddos.syn_recv) }} SYN<span class="kecil">{{ angka(s.data.ddos.web) }} koneksi web{{ s.lonjakan?.length ? ` · ${s.lonjakan.length} lonjakan` : '' }}</span></td>
                  <td><span class="titik" :class="WARNA[s.status.sistem]"></span>load {{ nilaiRapi(s.data.sistem.load?.[0]) }} / {{ s.data.sistem.cpu }} CPU<span class="kecil">RAM {{ nilaiRapi(s.data.sistem.ram_persen) }}% · disk {{ nilaiRapi(Math.max(0, ...Object.values(s.data.sistem.disk || {}))) }}%</span></td>
                </template>
                <td v-else colspan="5" class="redup">Server tidak terjangkau</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="srv?.ok" class="rinci" aria-labelledby="judul-rinci">
          <div class="kartu-judul"><h3 id="judul-rinci"><Ikon nama="pantau" :ukuran="16" /> Rincian {{ srv.name }}</h3><button type="button" class="tombol kecil garis" @click="pilih = ''">Tutup</button></div>
          <div class="tren">
            <figure v-for="t in TREN" :key="t.kol">
              <figcaption>{{ t.label }} <b>{{ angka(akhir(srv.titik, t.kol)) }}</b></figcaption>
              <svg viewBox="0 0 100 30" preserveAspectRatio="none" role="img" :aria-label="`Tren ${t.label} 1 jam`"><polyline :points="garis(srv.titik, t.kol)" /></svg>
            </figure>
          </div>
          <div class="rinci-kisi">
            <div v-if="srv.data.email?.antrean?.ada">
              <h3>Email</h3>
              <dl>
                <dt>Antrean</dt><dd>{{ angka(srv.data.email.antrean.total) }} · tertua {{ srv.data.email.antrean.tertua_jam ?? '—' }} jam</dd>
                <dt>Frozen</dt><dd>{{ angka(srv.data.email.antrean.frozen) }} ({{ angka(srv.data.email.antrean.frozen_24j) }} ≥24 jam)</dd>
                <dt>5 menit</dt><dd>{{ angka(srv.data.email.log?.masuk) }} masuk · {{ angka(srv.data.email.log?.terkirim) }} terkirim · {{ angka(srv.data.email.log?.bounce) }} bounce · {{ angka(srv.data.email.log?.tunda) }} tunda</dd>
              </dl>
              <template v-if="srv.data.email.antrean.kelompok">
                <h4>Antrean per alasan tunda</h4>
                <div class="bar-kel" role="img" :aria-label="KEL.filter((x) => srv.data.email.antrean.kelompok[x.k]).map((x) => `${x.label} ${srv.data.email.antrean.kelompok[x.k]}`).join(', ')">
                  <span v-for="x in KEL.filter((x) => srv.data.email.antrean.kelompok[x.k])" :key="x.k"
                        :style="{ flex: srv.data.email.antrean.kelompok[x.k], background: x.warna }"></span>
                </div>
                <ul class="top kel">
                  <li v-for="x in KEL.filter((x) => srv.data.email.antrean.kelompok[x.k])" :key="x.k">
                    <details>
                      <summary><span class="swatch" :style="{ background: x.warna }"></span>
                        <span :class="{ 'merah-teks': x.perhatian }">{{ x.label }}</span> <b>{{ angka(srv.data.email.antrean.kelompok[x.k]) }}</b></summary>
                      <ul class="contoh">
                        <li v-for="(c, i) in srv.data.email.antrean.kelompok_contoh?.[x.k] || []" :key="i">
                          <code class="putus">{{ c.dari }}</code> → <code class="putus">{{ c.ke || '—' }}</code> · {{ c.jam }} jam
                          <span class="kecil">{{ c.alasan || 'belum ada percobaan kirim' }}</span></li>
                      </ul>
                    </details>
                  </li>
                </ul>
              </template>
              <h4>Akun pengirim / 5 mnt</h4>
              <ul class="top"><li v-for="p in srv.data.email.pengirim_akun" :key="p.k"><code class="putus">{{ p.k }}</code> <b>{{ p.n }}</b></li><li v-if="!srv.data.email.pengirim_akun?.length" class="redup">—</li></ul>
              <p class="kecil"><RouterLink :to="{ path: '/server/spam', query: { s: srv.name } }">Antrean per pengirim &amp; IP login gagal →</RouterLink></p>
            </div>
            <div>
              <h3>Peretasan</h3>
              <dl>
                <dt>LFD</dt><dd>{{ angka(srv.data.retas.lfd.blokir) }} blokir</dd>
                <dt>WAF</dt><dd>{{ angka(srv.data.retas.waf.tolak) }} ditolak</dd>
                <dt>SSH</dt><dd>{{ angka(srv.data.retas.ssh.gagal) }} gagal</dd>
                <dt>Email</dt><dd>{{ angka(srv.data.email?.log?.auth_gagal) }} login gagal</dd>
              </dl>
              <h4>Pemicu LFD</h4>
              <ul class="top"><li v-for="p in srv.data.retas.lfd.pemicu" :key="p.k">{{ p.k }} <b>{{ p.n }}</b></li><li v-if="!srv.data.retas.lfd.pemicu.length" class="redup">—</li></ul>
              <h4>Aturan WAF teratas</h4>
              <ul class="top"><li v-for="p in srv.data.retas.waf.aturan" :key="p.k"><code>{{ p.k }}</code> <b>{{ p.n }}</b></li><li v-if="!srv.data.retas.waf.aturan.length" class="redup">—</li></ul>
              <h4>Akun email dibobol · 24 jam <span class="lencana" :class="srv.data.retas.akun_mode === 'catat' ? 'abu' : 'hijau'" :title="{ ganti_sandi: 'Akun bahaya: sandi diganti otomatis, antrean dibekukan, IP diblokir 24 jam; sandi baru dikirim ke grup Notif support', tahan: 'Akun bahaya ditahan otomatis, dilepas otomatis begitu sandi diganti', catat: 'Akun bahaya hanya dicatat & dinotif Telegram, belum ditahan otomatis' }[srv.data.retas.akun_mode]">{{ { ganti_sandi: 'ganti sandi otomatis', tahan: 'tahan otomatis', catat: 'mode catat' }[srv.data.retas.akun_mode] }}</span></h4>
              <ul class="top bobol">
                <li v-for="a in srv.data.retas.akun_bobol || []" :key="a.akun">
                  <span class="titik" :class="a.ditangani ? 'hijau' : WARNA[a.status]"></span><code class="putus">{{ a.akun }}</code>
                  <span class="kecil">{{ a.alasan }} · {{ angka(a.pesan) }} login dari {{ angka(a.ip) }} IP ({{ a.negara.map((n) => n.k).join(', ') }}) · terakhir {{ jamMenit(a.terakhir) }}</span>
                  <span class="kecil" :class="a.ditangani ? '' : 'merah-teks'">{{ a.ditangani ? `Sandi diganti ${jamMenit(a.sandi_diganti)}` : 'Sandi belum diganti sesudah login terakhir' }}{{ ditahan(srv, a.akun) ? ` · DITAHAN sejak ${jamMenit(ditahan(srv, a.akun).t)}` : '' }}</span>
                  <span class="tombol-akun">
                    <button v-if="!a.ditangani" type="button" class="tombol kecil bahaya" :disabled="sedang[srv.host + a.akun]" @click="akunAksi(srv, a.akun, 'ganti_sandi')">Ganti sandi</button>
                    <button v-if="ditahan(srv, a.akun)" type="button" class="tombol kecil garis" :disabled="sedang[srv.host + a.akun]" @click="akunAksi(srv, a.akun, 'lepas')">Lepas</button>
                    <button v-else-if="!a.ditangani" type="button" class="tombol kecil garis" :disabled="sedang[srv.host + a.akun]" @click="akunAksi(srv, a.akun, 'tahan')">Tahan</button>
                  </span>
                </li>
                <li v-for="x in tahanLain(srv)" :key="'t' + x.akun">
                  <span class="titik merah"></span><code class="putus">{{ x.akun }}</code>
                  <span class="kecil">DITAHAN sejak {{ jamMenit(x.t) }} · {{ x.alasan }}</span>
                  <span class="tombol-akun">
                    <button type="button" class="tombol kecil bahaya" :disabled="sedang[srv.host + x.akun]" @click="akunAksi(srv, x.akun, 'ganti_sandi')">Ganti sandi</button>
                    <button type="button" class="tombol kecil garis" :disabled="sedang[srv.host + x.akun]" @click="akunAksi(srv, x.akun, 'lepas')">Lepas</button>
                  </span>
                </li>
                <li v-if="!srv.data.retas.akun_bobol?.length && !tahanLain(srv).length" class="redup">— (diperbarui tiap 5 menit)</li>
              </ul>
            </div>
            <div>
              <h3>DDoS & koneksi</h3>
              <dl>
                <dt>SYN_RECV</dt><dd>{{ angka(srv.data.ddos.syn_recv) }}</dd>
                <dt>Aktif</dt><dd>{{ angka(srv.data.ddos.established) }} ({{ angka(srv.data.ddos.web) }} web, {{ angka(srv.data.ddos.ip_unik_web) }} IP)</dd>
                <dt>Conntrack</dt><dd>{{ angka(srv.data.ddos.conntrack) }} / {{ angka(srv.data.ddos.conntrack_maks) }}</dd>
              </dl>
              <h4>Koneksi web per IP</h4>
              <ul class="top"><li v-for="p in srv.data.ddos.ip_web" :key="p.k"><code>{{ p.k }}</code> <b>{{ p.n }}</b></li></ul>
              <h4>Lonjakan aktif</h4>
              <ul class="top"><li v-for="l in srv.lonjakan" :key="l.domain">{{ l.domain }} <b>{{ l.puncak }}/mnt</b></li><li v-if="!srv.lonjakan?.length" class="redup">—</li></ul>
            </div>
            <div>
              <h3>Sistem</h3>
              <dl>
                <dt>Load</dt><dd>{{ srv.data.sistem.load?.join(' · ') }} ({{ srv.data.sistem.cpu }} CPU)</dd>
                <dt>RAM</dt><dd>{{ srv.data.sistem.ram_persen }}% · swap {{ srv.data.sistem.swap_persen }}%</dd>
                <template v-for="(v, m) in srv.data.sistem.disk" :key="m"><dt>Disk {{ m }}</dt><dd>{{ v }}%</dd></template>
              </dl>
              <h4>Layanan</h4>
              <ul class="top"><li v-for="(st, nm) in srv.data.sistem.layanan" :key="nm">{{ nm }} <span class="lencana" :class="st === 'active' ? 'hijau' : 'merah'">{{ st }}</span></li></ul>
            </div>
            <div class="serang-lebar">
              <h4>Akun email diserang tebak sandi · 48 jam <span v-if="diserang(srv).length" class="lencana abu">{{ angka(diserang(srv).length) }} akun</span>
                <span v-if="diserang(srv).length" class="ket-serang">Angka = IP penyerang diblok · jam = serangan terakhir · <span class="titik merah"></span> merah = ada login dari luar negeri</span></h4>
              <ul class="top serang">
                <li v-for="a in diserang(srv)" :key="'s' + a.akun" :class="{ asing: a.asing.length }">
                  <span class="akun"><span class="titik" :class="a.asing.length ? 'merah' : 'kuning'"></span><span class="alamat" :title="a.akun">{{ a.akun }}</span></span>
                  <span class="nilai" :title="`serangan terakhir ${jamMenit(a.terakhir)}`"><b>{{ angka(a.ip_diblok) }}</b> IP · {{ jamPendek(a.terakhir) }}</span>
                  <span v-if="a.asing.length" class="info-asing">
                    <span class="merah-teks">Login dari luar negeri: {{ teksAsing(a) }}. Pastikan ke klien; bila bukan mereka, ganti sandi.</span>
                    <button type="button" class="tombol kecil bahaya" :disabled="sedang[srv.host + a.akun]" @click="akunAksi(srv, a.akun, 'ganti_sandi')">Ganti sandi</button>
                  </span>
                </li>
                <li v-if="!diserang(srv).length" class="redup">— Tidak ada akun yang diserang (diperbarui tiap 5 menit)</li>
              </ul>
            </div>
          </div>
          <section v-if="srv.data.email?.antrean?.ada" class="keamanan-email" aria-labelledby="judul-kemail">
            <h3 id="judul-kemail">Keamanan email {{ srv.name }}</h3>
            <div class="tab" role="tablist" aria-label="Keamanan email">
              <button v-for="t in tabEmail(srv)" :key="t.k" type="button" role="tab" :aria-selected="tabSurel === t.k"
                      :class="{ aktif: tabSurel === t.k }" @click="tabSurel = t.k">
                {{ t.label }}<span v-if="t.n" class="hitung-tab" :class="{ 'merah-teks': t.merah && tabSurel !== t.k }">{{ t.n }}</span>
              </button>
            </div>

            <!-- 1. kotak penuh -->
            <template v-if="tabSurel === 'penuh'">
              <p class="jelas">Email untuk klien ini <b>tidak bisa masuk</b> karena kotak email atau hosting-nya penuh. <b>Tindakan:</b> naikkan kuota kotak (bila hosting masih longgar) atau minta Support menghubungi klien.</p>
              <p v-if="!kotakPenuh(srv).length" class="redup">Tidak ada kotak penuh saat ini.</p>
              <div v-else class="tabel-wadah"><table class="tabel">
                <thead><tr><th scope="col">Kotak email</th><th scope="col">Yang penuh</th><th scope="col">Email tertahan</th><th scope="col">Tertahan sejak</th></tr></thead>
                <tbody><tr v-for="x in kotakPenuh(srv)" :key="x.kotak">
                  <td class="putus">{{ x.kotak }}</td>
                  <td><span class="lencana merah">{{ /disk quota/i.test(x.alasan) ? 'hosting penuh' : 'kuota kotak penuh' }}</span></td>
                  <td>{{ angka(x.n) }}</td><td>{{ x.jam }} jam lalu</td>
                </tr></tbody>
              </table></div>
              <p v-if="kotakBeres(srv).length" class="kecil redup">Sudah tidak penuh lagi (email lama di antrean terhapus sendiri): {{ kotakBeres(srv).map((x) => `${x.kotak} (${x.n})`).join(', ') }}</p>
            </template>

            <!-- 2. email ditolak -->
            <template v-else-if="tabSurel === 'ditolak'">
              <p class="jelas">Email masuk yang <b>ditolak filter spam</b> ({{ srv.data.email.ditolak?.hari ?? 7 }} hari). Server tidak menyimpannya; pengirim menerima surat pantulan.
                Semua email di sini datang dari luar. Alamat pengirim bisa dipalsukan, jadi ini <b>bukan tanda akun klien dibobol</b>.
                <b>Tindakan:</b> baris berlabel <span class="lencana kuning">belum dicek</span> belum pasti spam (alasannya tertulis di kolom Tinjauan). Baca subjek &amp; isinya,
                lalu tekan <b>Spam</b> bila memang sampah, atau <b>Salah blokir</b> bila email asli — grup Notif support diberi kabar agar pengirim dimasukkan daftar putih.
                Tanda tersimpan dengan nama Anda, jadi tim lain tahu baris itu sudah dicek.
                Email berikutnya dengan domain pengirim dan subjek yang sama otomatis ikut dianggap spam.</p>
              <p v-if="!srv.data.email.ditolak" class="redup">Pencatatan belum aktif di server ini.</p>
              <template v-else>
                <div class="ringkas-email">
                  <span><b>{{ angka(srv.data.email.ditolak.jumlah) }}</b> ditolak</span>
                  <span v-if="belumDicek(srv).length" class="merah-teks"><b>{{ angka(belumDicek(srv).length) }}</b> belum dicek</span>
                  <span v-else-if="tinjauTerakhir(srv)" class="hijau-teks">Semua sudah dicek (terakhir {{ tinjauTerakhir(srv).oleh }}, {{ jamMenit(tinjauTerakhir(srv).t) }})</span>
                  <span v-else class="redup">Tidak ada yang perlu dicek</span>
                  <span v-if="srv.data.email.ditolak.alasan.length" class="redup">Penyebab terbanyak: {{ srv.data.email.ditolak.alasan.map((a) => `${namaSimbol(a.k)} (${a.n})`).join(', ') }}</span>
                </div>
                <p v-if="!srv.data.email.ditolak.daftar.length" class="redup">Belum ada email ditolak sejak pencatatan dimulai.</p>
                <div v-else class="tabel-wadah"><table class="tabel">
                  <thead><tr><th scope="col">Waktu</th><th scope="col">Untuk</th><th scope="col">Dari</th><th scope="col">Subjek &amp; awal isi</th><th scope="col">Skor</th><th scope="col">Penyebab</th><th scope="col">Tinjauan</th></tr></thead>
                  <tbody><tr v-for="(x, i) in srv.data.email.ditolak.daftar" :key="i">
                    <td class="kecil">{{ jamMenit(x.t) }}
                      <template v-if="x.perlu_cek">
                        <span v-if="tinjauTolak(srv, x)?.v === 'spam'" class="lencana hijau blok-atas">spam</span>
                        <span v-else-if="tinjauTolak(srv, x)?.v === 'salah'" class="lencana merah blok-atas">salah blokir</span>
                        <span v-else class="lencana kuning blok-atas">belum dicek</span>
                      </template></td>
                    <td class="alamat">{{ x.ke.join(', ') }}</td>
                    <td>{{ x.nama || '—' }}<span class="kecil alamat">{{ x.dari }}</span><span v-if="pakaiDomainKlien(x)" class="lencana abu blok-atas">Bukan dari akun klien · dikirim dari server luar</span><span v-if="x.dikenal" class="kecil">{{ x.dikenal }}</span></td>
                    <td>{{ x.subjek || '(tanpa subjek)' }}<span class="kecil">{{ x.cuplikan }}</span></td>
                    <td>{{ x.skor }}</td>
                    <td class="kecil">{{ x.pre || [...new Set(x.simbol.map(namaSimbol))].slice(0, 3).join(', ') }}</td>
                    <td class="kecil">
                      <template v-if="x.perlu_cek">
                        {{ alasanCek(x) }}
                        <span v-if="tinjauTolak(srv, x)?.mirip" class="blok-atas">Sama dengan yang sudah dicek {{ tinjauTolak(srv, x).oleh }}
                          <button type="button" class="tombol kecil garis" :disabled="sedang[srv.host + kunciTolak(x)]" @click="tinjau(srv, x, 'salah')">Salah blokir</button></span>
                        <span v-else-if="tinjauTolak(srv, x)" class="blok-atas">Dicek {{ tinjauTolak(srv, x).oleh }} · {{ jamMenit(tinjauTolak(srv, x).t) }}
                          <button type="button" class="tombol kecil garis" :disabled="sedang[srv.host + kunciTolak(x)]" @click="tinjau(srv, x, 'batal')">Batalkan</button></span>
                        <span v-else class="tombol-akun">
                          <button type="button" class="tombol kecil garis" :disabled="sedang[srv.host + kunciTolak(x)]" @click="tinjau(srv, x, 'spam')">Spam</button>
                          <button type="button" class="tombol kecil bahaya" :disabled="sedang[srv.host + kunciTolak(x)]" @click="tinjau(srv, x, 'salah')">Salah blokir</button>
                        </span>
                      </template>
                      <span v-else class="redup">Skor tinggi, pasti spam</span>
                    </td>
                  </tr></tbody>
                </table></div>
              </template>
            </template>

            <!-- 3. phishing -->
            <template v-else-if="tabSurel === 'phishing'">
              <p class="jelas">Email <b>phishing</b> (umpan ganti sandi, menyamar admin, ancaman pajak/pengadilan palsu) yang masuk ke kotak klien, {{ srv.data.email.terusan?.hari ?? 7 }} hari. Hanya dicatat; yang skornya tinggi sudah ditolak filter.
                <b>Tindakan:</b> kampanye besar → kabari klien penerima agar tidak mengklik.</p>
              <p v-if="!srv.data.email.terusan" class="redup">Pencatatan belum aktif di server ini.</p>
              <template v-else>
                <div class="ringkas-email"><span><b>{{ angka(srv.data.email.terusan.phishing_masuk) }}</b> email phishing diterima kotak klien</span></div>
                <p v-if="!srv.data.email.terusan.kampanye.length" class="redup">Belum ada.</p>
                <div v-else class="tabel-wadah"><table class="tabel">
                  <thead><tr><th scope="col">Kampanye (subjek, angka disamakan)</th><th scope="col">Penerima</th></tr></thead>
                  <tbody><tr v-for="p in srv.data.email.terusan.kampanye" :key="p.k"><td>{{ p.k }}</td><td>{{ angka(p.n) }}</td></tr></tbody>
                </table></div>
              </template>
            </template>

            <!-- 4. terusan -->
            <template v-else-if="tabSurel === 'terusan'">
              <p class="jelas">Email berbahaya yang masuk ke kotak yang <b>diteruskan otomatis ke Gmail dll.</b> (phishing, atau arsip bersandi bersubjek tagihan dari pengirim baru). <b>Mode catat:</b> belum ada yang ditahan; nanti email seperti ini tetap masuk kotak lokal tetapi tidak diteruskan.
                <b>Tindakan:</b> bila ada email asli di daftar, masukkan pengirimnya ke <code>/etc/exim.vg-terusan-putih</code>.</p>
              <p v-if="!srv.data.email.terusan" class="redup">Pencatatan belum aktif di server ini.</p>
              <p v-else-if="!srv.data.email.terusan.daftar.length" class="redup">Belum ada.</p>
              <div v-else class="tabel-wadah"><table class="tabel">
                <thead><tr><th scope="col">Waktu</th><th scope="col">Kotak → diteruskan ke</th><th scope="col">Dari</th><th scope="col">Subjek</th><th scope="col">Nanti</th></tr></thead>
                <tbody><tr v-for="x in srv.data.email.terusan.daftar" :key="x.id + x.kotak">
                  <td class="kecil">{{ jamMenit(x.t) }}</td>
                  <td class="alamat">{{ x.kotak }}<span class="kecil">→ {{ x.ke.join(', ') }}</span></td>
                  <td>{{ x.nama || '—' }}<span class="kecil putus">{{ x.dari }}</span></td>
                  <td>{{ x.subjek }}<span class="kecil">{{ x.jenis.includes('phishing') ? 'phishing' : 'arsip bersandi' }}{{ x.arsip.length ? ` · ${x.arsip.join(', ')}` : '' }} · {{ x.alasan }}</span></td>
                  <td><span class="lencana" :class="x.status === 'akan_ditahan' ? 'merah' : 'abu'">{{ x.status === 'akan_ditahan' ? 'ditahan' : 'tetap diteruskan' }}</span></td>
                </tr></tbody>
              </table></div>
            </template>

            <!-- 5. daftar blokir -->
            <template v-else-if="tabSurel === 'blokir'">
              <p v-if="!srv.data.email.blokir" class="redup">Belum ada data dari server ini.</p>
              <template v-else>
                <p class="jelas"><b>Login klien di bawah tidak bisa mengirim email</b> (menerima tetap bisa). <b>Tindakan:</b> bila klien mengeluh tidak bisa kirim, cek di sini dulu.
                  Jangan dibuka sebelum sandinya diganti: sebagian pernah dibobol. Kolom Tertahan = percobaan kirim yang ditolak sejak {{ waktuLog(srv.data.email.blokir.sejak) }}.</p>
                <h4>Login klien yang diblokir mengirim ({{ angka(srv.data.email.blokir.login.length) }})</h4>
                <p v-if="!srv.data.email.blokir.login.length" class="redup">Tidak ada.</p>
                <div v-else class="tabel-wadah"><table class="tabel">
                  <thead><tr><th scope="col">Login</th><th scope="col">Alasan</th><th scope="col">Diblokir sejak</th><th scope="col">Tertahan</th></tr></thead>
                  <tbody><tr v-for="x in srv.data.email.blokir.login" :key="x.k">
                    <td class="alamat">{{ x.k }}<span v-if="x.hosting" class="kecil">seluruh hosting{{ x.domain.length ? ` · ${x.domain.join(', ')}` : '' }}</span></td>
                    <td>{{ alasanBlokir(srv, x).alasan || 'Alasan belum dicatat.' }} <span class="lencana" :class="lencanaBukti(srv, x)[0]">{{ lencanaBukti(srv, x)[1] }}</span></td>
                    <td class="kecil">{{ alasanBlokir(srv, x).sejak || jamMenit(x.t) }}</td>
                    <td>{{ angka(x.n) }}<span v-if="x.n" class="kecil">terakhir {{ waktuLog(x.akhir) }}</span></td>
                  </tr></tbody>
                </table></div>
                <h4>Domain luar yang ditolak masuk ({{ angka(srv.data.email.blokir.domain.length) }})</h4>
                <p v-if="!srv.data.email.blokir.domain.length" class="redup">Tidak ada.</p>
                <div v-else class="tabel-wadah"><table class="tabel">
                  <thead><tr><th scope="col">Domain</th><th scope="col">Alasan</th><th scope="col">Diblokir sejak</th><th scope="col">Tertahan</th></tr></thead>
                  <tbody><tr v-for="x in srv.data.email.blokir.domain" :key="x.k">
                    <td class="alamat">{{ x.k }}<span class="kecil">{{ x.subdomain ? 'termasuk subdomain' : 'tanpa subdomain' }}</span></td>
                    <td>{{ alasanBlokir(srv, x).alasan || 'Alasan belum dicatat.' }} <span class="lencana" :class="lencanaBukti(srv, x)[0]">{{ lencanaBukti(srv, x)[1] }}</span></td>
                    <td class="kecil">{{ alasanBlokir(srv, x).sejak || '—' }}</td>
                    <td>{{ angka(x.n) }}<span v-if="x.n" class="kecil">terakhir {{ waktuLog(x.akhir) }}</span></td>
                  </tr></tbody>
                </table></div>
              </template>
            </template>
          </section>
        </div>
      </section>

      <!-- Riwayat, karantina, sandi: satu tab terlihat -->
      <section class="kartu" aria-label="Riwayat dan daftar">
        <div class="kartu-judul">
          <div class="tab" role="tablist" aria-label="Bagian bawah Pantauan">
            <button v-for="t in [
              { k: 'riwayat', label: 'Riwayat tindakan', n: d.tindakan?.length },
              { k: 'karantina', label: 'IP karantina spam', n: jumlahKar },
              { k: 'sandi', label: 'Riwayat ganti sandi' },
            ]" :key="t.k" type="button" role="tab" :aria-selected="bagian === t.k" :class="{ aktif: bagian === t.k }" @click="bagian = t.k">
              {{ t.label }}<span v-if="t.n" class="hitung-tab">{{ t.n }}</span>
            </button>
          </div>
          <span v-if="bagian === 'riwayat'" class="redup kecil-teks">Tindakan manual &amp; otomatis beserta efek terukurnya</span>
          <span v-if="bagian === 'karantina'" class="redup kecil-teks">Akun berriwayat spam keluar lewat IP ini {{ kar.hari }} hari sejak kejadian terakhir · dicek {{ kar.t ? waktuLalu(kar.t) : '—' }}{{ kar.error ? ` · galat: ${kar.error}` : '' }}</span>
          <span v-if="bagian === 'sandi'" class="redup kecil-teks">Sandi tersembunyi sampai diklik "Lihat"</span>
        </div>
        <template v-if="bagian === 'riwayat'">
        <p v-if="!d.tindakan?.length" class="redup">Belum ada tindakan.</p>
        <div v-else class="tabel-wadah">
          <table class="tabel">
            <thead><tr><th scope="col">Waktu</th><th scope="col">Server</th><th scope="col">Tindakan</th><th scope="col">Sebelum → sesudah</th><th scope="col">Oleh</th><th scope="col"><span class="sr">Aksi</span></th></tr></thead>
            <tbody>
              <tr v-for="t in tindakan" :key="t.id">
                <td class="nowrap">{{ jamMenit(t.t) }}<span class="kecil">{{ waktuLalu(t.t) }}</span></td>
                <td>{{ t.server }}</td>
                <td><b>{{ AKSI[t.aksi] || t.aksi }}</b> <code v-if="t.target && t.target !== 'semua'" class="putus">{{ t.target }}</code>
                  <span class="kecil">{{ t.ok == null ? `belum ditahan${t.alasan ? ` · ${t.alasan}` : ''}` : t.ok ? (t.jumlah != null ? `${t.jumlah} pesan` : 'berhasil') : `gagal: ${t.error || 'tanpa keterangan'}` }}{{ t.cadangan ? ` · cadangan ${t.cadangan}` : '' }}</span></td>
                <td>
                  <template v-if="t.sebelum != null">{{ angka(t.sebelum) }} → {{ t.sesudah != null ? angka(t.sesudah) : 'mengukur…' }}
                    <span v-if="selisih(t) != null" class="lencana" :class="selisih(t) < 0 ? 'hijau' : selisih(t) > 0 ? 'merah' : 'abu'">{{ selisih(t) > 0 ? '+' : '' }}{{ angka(selisih(t)) }}</span>
                    <span class="kecil">{{ t.satuan }}</span></template>
                  <span v-else class="redup">—</span>
                </td>
                <td>{{ t.oleh }}</td>
                <td><button v-if="t.aksi === 'tahan_pengirim' && t.ok" type="button" class="tombol kecil garis" @click="lepas(t)">Lepas</button>
                  <span v-if="t.mode === 'catat'" class="kecil">mode catat</span></td>
              </tr>
            </tbody>
          </table>
        </div>
          <button v-if="(d.tindakan?.length || 0) > BATAS_RIWAYAT" type="button" class="tombol kecil garis lebih" @click="riwayatSemua = !riwayatSemua">
            {{ riwayatSemua ? 'Tampilkan 15 terbaru' : `Tampilkan semua (${d.tindakan.length})` }}</button>
        </template>
        <template v-else-if="bagian === 'karantina'">
        <div class="kar-kisi">
          <div v-for="k in kar.server" :key="k.host" class="kar">
            <h3>{{ k.server }} <code>{{ k.ip }}</code>
              <span class="lencana" :class="k.ptr_cocok ? 'hijau' : 'merah'" :title="`PTR sekarang: ${k.ptr || '—'} · seharusnya ${k.ptr_harus}`">{{ k.ptr_cocok ? `PTR ${k.ptr}` : 'PTR belum cocok' }}</span>
              <span class="lencana" :class="k.blacklist.length ? 'merah' : 'hijau'" :title="k.tak_bisa_cek.length ? `Tidak bisa dicek dari server: ${k.tak_bisa_cek.join(', ')}` : ''">{{ k.blacklist.length ? `blacklist: ${k.blacklist.join(', ')}` : 'tidak di blacklist' }}</span></h3>
            <p v-if="!k.ptr_cocok && k.cadangan" class="kecil">Sementara lewat <code>{{ k.cadangan }}</code> (relay shiro): PTR {{ k.ip }} masih {{ k.ptr || '—' }}, harus {{ k.ptr_harus }}. Pindah otomatis begitu PTR cocok.</p>
            <p v-else-if="!k.ptr_cocok" class="kecil merah-teks">Belum aktif: PTR {{ k.ip }} masih {{ k.ptr || '—' }}, harus {{ k.ptr_harus }} (minta ganti ke datacenter). Daftar tetap dikumpulkan dan langsung dipakai begitu PTR cocok.</p>
            <p class="kecil">Kirim lewat IP ini 24 jam: <b>{{ angka(k.kirim.terkirim) }}</b> terkirim · {{ angka(k.kirim.gagal) }} gagal · {{ angka(k.kirim.tunda) }} tunda</p>
            <ul class="top bobol">
              <li v-for="a in k.akun" :key="a.kunci">
                <span class="kar-akun"><span class="titik" :class="a.aktif ? 'ungu' : 'abu'"></span><code class="putus">{{ a.kunci }}</code></span>
                <span class="kecil">{{ a.alasan }} · sejak {{ tgl(a.sejak) }} · keluar {{ tgl(a.keluar) }}{{ k.pengirim[a.kunci] ? ` · ${k.pengirim[a.kunci]} terkirim 24 jam` : '' }}{{ a.aktif ? '' : ' · belum aktif' }}</span>
                <span class="tombol-akun"><button type="button" class="tombol kecil garis" :disabled="sedang['kar' + k.host + a.kunci]" @click="karAksi(k, a.kunci, 'lepas')">Lepas</button></span>
              </li>
              <li v-if="!k.akun.length" class="redup">— belum ada akun</li>
            </ul>
            <form class="kar-tambah" @submit.prevent="karAksi(k, karBaru[k.host], 'tambah')">
              <label :for="'kar-' + k.host" class="kecil">Tambah akun / domain</label>
              <input :id="'kar-' + k.host" v-model="karBaru[k.host]" type="text" placeholder="nama@domain.com atau domain.com" autocomplete="off">
              <button type="submit" class="tombol kecil garis" :disabled="!karBaru[k.host]">Tambah</button>
            </form>
          </div>
          <p v-if="!kar.server.length" class="redup">Menunggu data…</p>
        </div>
        </template>
        <template v-else>
          <p v-if="sandi.memuat && !sandi.buka" class="redup">Memuat…</p>
          <p v-else-if="!sandi.daftar.length" class="redup">Belum ada sandi yang diganti.</p>
        <div v-else class="tabel-wadah">
          <table class="tabel">
            <thead><tr><th scope="col">Waktu</th><th scope="col">Server</th><th scope="col">Akun</th><th scope="col">Sandi baru</th><th scope="col">Oleh</th><th scope="col"><span class="sr">Aksi</span></th></tr></thead>
            <tbody>
              <tr v-for="x in sandi.daftar" :key="x.t + x.akun">
                <td>{{ jamMenit(x.t) }}</td>
                <td>{{ x.server }}</td>
                <td><code class="putus">{{ x.akun }}</code><span v-if="!x.ok" class="kecil merah-teks">cek manual: {{ x.error }}</span></td>
                <td><code v-if="sandi.lihat[x.t + x.akun]" class="sandi">{{ x.sandi }}</code><button v-else type="button" class="tombol kecil garis" @click="sandi.lihat[x.t + x.akun] = true">Lihat</button></td>
                <td>{{ x.oleh }}</td>
                <td class="tombol-akun"><button type="button" class="tombol kecil garis" @click="salin(x.sandi, 'Sandi')">Salin sandi</button>
                  <button v-if="x.draf" type="button" class="tombol kecil garis" @click="salin(x.draf, 'Draf pesan klien')">Salin draf klien</button></td>
              </tr>
            </tbody>
          </table>
        </div>
        </template>
      </section>
    </template>
  </div>
</template>

<style scoped>
.halaman { display: grid; grid-template-columns: minmax(0, 1fr); gap: 18px; max-width: 1400px; }
.halaman > * { min-width: 0; }
.kepala-aksi { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.kartu-judul h2 { display: flex; align-items: center; gap: 6px; margin: 0; }
.langsung { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--teks-2); }
.langsung i { width: 8px; height: 8px; border-radius: 50%; background: var(--baik); box-shadow: 0 0 0 3px rgba(52, 199, 123, .2); animation: denyut 2s infinite; }
.langsung.basi i { background: var(--waspada); animation: none; }
@keyframes denyut { 50% { opacity: .35; } }
@media (prefers-reduced-motion: reduce) { .langsung i { animation: none; } }
.ubin-baris { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
.ubin { background: var(--kartu); border: 1px solid var(--garis); border-radius: var(--radius, 16px); padding: 14px 16px; display: flex; flex-direction: column; gap: 2px; }
.ubin.waspada { border-color: rgba(232, 181, 74, .45); }
.ubin.bahaya { border-color: rgba(255, 107, 107, .55); }
.ubin-kepala { display: flex; align-items: center; gap: 6px; font-size: 13px; color: var(--teks-2); }
.ubin-kepala .lencana { margin-left: auto; }
.kar-kisi { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr)); gap: 16px; }
.kar { min-width: 0; display: grid; gap: 6px; align-content: start; }
.kar h3 { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 0; }
.kar p { margin: 0; }
.kar-tambah { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.kar-tambah label { flex-basis: 100%; }
.kar-tambah input { flex: 1 1 200px; min-width: 0; }
.titik.ungu { background: #8b5cf6; } .titik.abu { background: #94a3b8; }
.ubin-angka { font-size: 26px; font-variant-numeric: tabular-nums; color: var(--teks-kuat); margin-top: 6px; }
.blok { display: block; }
.dua-kolom { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr)); gap: 18px; align-items: start; }
.daftar > li.usulan { grid-template-columns: minmax(0, 1fr) auto; align-items: center; justify-items: stretch; gap: 12px; border-left: 3px solid var(--waspada); }
.daftar > li.usulan.bahaya { border-left-color: var(--bahaya); }
.usulan-isi { display: grid; gap: 4px; min-width: 0; }
.usulan .tombol { white-space: nowrap; }
.target { font-size: 12px; }
.sinyal { list-style: none; margin: 0; padding: 0; display: grid; }
.sinyal li { display: grid; grid-template-columns: 74px 78px minmax(0, 1fr) auto; align-items: center; gap: 10px; padding: 9px 2px; border-bottom: 1px solid var(--garis); font-size: 13px; }
.sinyal li:last-child { border-bottom: 0; }
.sinyal .lencana { justify-self: start; }
.sinyal .kat { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; white-space: nowrap; }
@media (max-width: 640px) { .sinyal li { grid-template-columns: auto minmax(0, 1fr); } .sinyal .kat { grid-column: 2; } }
.matriks td { white-space: nowrap; font-variant-numeric: tabular-nums; }
.matriks td:first-child { width: 1%; padding-right: 28px; }
.matriks .kecil { padding-left: 14px; margin-top: 2px; }
.daftar { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.daftar > li { border: 1px solid var(--garis); border-radius: 12px; padding: 10px 12px; display: grid; gap: 6px; justify-items: start; }
.baris-atas { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.dampak { margin: 0; font-size: 13px; color: var(--waspada); display: flex; gap: 6px; align-items: flex-start; }
.kecil-teks { margin: 0; font-size: 12.5px; }
.bersih { color: var(--baik); display: flex; gap: 6px; align-items: center; margin: 0; }
.hitung { font-size: 12px; background: var(--aksen-lembut); color: var(--aksen-terang); border-radius: 99px; padding: 1px 8px; margin-left: 4px; }
.titik { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; vertical-align: middle; }
.titik.hijau { background: var(--baik); } .titik.kuning { background: var(--waspada); } .titik.merah { background: var(--bahaya); }
.bar-kel { display: flex; gap: 2px; height: 10px; border-radius: 99px; overflow: hidden; margin: 4px 0 8px; }
.bar-kel span { min-width: 3px; }
.top.kel li { display: block; }
.top.kel summary { display: flex; align-items: center; gap: 6px; cursor: pointer; }
.top.kel summary b { margin-left: auto; font-variant-numeric: tabular-nums; }
.swatch { width: 10px; height: 10px; border-radius: 3px; flex: none; }
.contoh { list-style: none; margin: 4px 0 6px; padding-left: 16px; display: grid; gap: 4px; }
.contoh .kecil { display: block; color: var(--teks-3); font-size: 12px; }
.bisa-klik { cursor: pointer; }
.bisa-klik:hover, .bisa-klik.terpilih { background: var(--sorot); }
.bisa-klik:focus-visible { outline: 2px solid var(--aksen-terang); outline-offset: -2px; }
.tren { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 16px; }
.tren figure { margin: 0; background: var(--kartu-2); border-radius: 10px; padding: 8px 10px; }
.tren figcaption { font-size: 12px; color: var(--teks-3); display: flex; justify-content: space-between; }
.tren figcaption b { color: var(--teks); font-variant-numeric: tabular-nums; }
.tren svg { width: 100%; height: 32px; display: block; margin-top: 4px; }
.tren polyline { fill: none; stroke: var(--seri-1); stroke-width: 1.5; vector-effect: non-scaling-stroke; }
.rinci-kisi { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 18px; }
.rinci-kisi h3 { font-size: 14px; margin: 0 0 8px; }
.rinci-kisi h4 { font-size: 12px; color: var(--teks-3); margin: 12px 0 4px; font-weight: 600; }
.rinci-kisi dl { display: grid; grid-template-columns: auto 1fr; gap: 4px 10px; margin: 0; font-size: 13px; }
.rinci-kisi dt { color: var(--teks-3); }
.rinci-kisi dd { margin: 0; font-variant-numeric: tabular-nums; }
.top { list-style: none; margin: 0; padding: 0; font-size: 12.5px; display: grid; gap: 3px; }
.top li { display: flex; justify-content: space-between; gap: 8px; }
.putus { overflow-wrap: anywhere; }
.top.bobol { gap: 8px; }
.top.bobol li { display: block; }
.top.bobol .kecil { display: block; padding-left: 14px; color: var(--teks-3); font-size: 12px; }
.top.bobol .merah-teks, .merah-teks { color: var(--bahaya); }
.serang-lebar { grid-column: 1 / -1; border-top: 1px solid var(--garis, rgba(127,127,127,.2)); padding-top: 4px; }
.ket-serang { font-weight: 400; margin-left: 6px; } .ket-serang .titik { vertical-align: middle; }
.top.serang { grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); column-gap: 28px; }
.top.serang li { align-items: baseline; flex-wrap: wrap; min-width: 0; }
.top.serang li.asing { grid-column: 1 / -1; }
.top.serang .akun { display: flex; align-items: center; gap: 6px; min-width: 0; flex: 1; }
.top.serang .alamat { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.top.serang .nilai { white-space: nowrap; color: var(--teks-3); font-variant-numeric: tabular-nums; }
.top.serang .nilai b { color: var(--teks); }
.top.serang .info-asing { flex-basis: 100%; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 2px 0 6px 14px; font-size: 12px; }
.hijau-teks { color: var(--baik); }
.tombol-akun { display: flex; flex-wrap: wrap; gap: 6px; padding-left: 14px; margin-top: 4px; }
td.tombol-akun { padding-left: 0; }
.sandi { font-size: 14px; letter-spacing: .02em; user-select: all; }
.sinyal-judul { overflow-wrap: break-word; word-break: normal; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
/* Bilah status gabungan */
.status-umum { display: flex; align-items: flex-start; gap: 12px; padding: 12px 16px; border-radius: 12px; border: 1px solid var(--garis); border-left: 4px solid var(--baik); background: color-mix(in srgb, var(--baik) 8%, var(--kartu)); color: var(--baik); }
.status-umum.waspada { border-left-color: var(--waspada); background: color-mix(in srgb, var(--waspada) 8%, var(--kartu)); color: var(--waspada); }
.status-umum.bahaya { border-left-color: var(--bahaya); background: color-mix(in srgb, var(--bahaya) 8%, var(--kartu)); color: var(--bahaya); }
.status-umum > div { display: grid; gap: 4px; min-width: 0; }
.status-umum b { font-size: 15px; }
.su-baris { color: var(--teks); font-size: 13px; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.su-hitung { margin-left: auto; align-self: center; white-space: nowrap; font-size: 13px; font-weight: 600; }
/* Ubin: label satu baris supaya tinggi ubin seragam */
.ubin-kepala { white-space: nowrap; min-width: 0; }
.ubin-label { overflow: hidden; text-overflow: ellipsis; min-width: 0; }
/* Rincian di dalam kartu server */
.rinci { border-top: 1px solid var(--garis); margin-top: 16px; padding-top: 16px; }
.rinci .kartu-judul h3 { display: flex; align-items: center; gap: 6px; margin: 0; font-size: 15px; }
/* Tab bagian bawah (pola sama dengan Celah & Insiden) */
.tab { display: flex; gap: 4px; padding: 3px; border-radius: 10px; background: var(--kartu-2); flex-wrap: wrap; }
.tab button { border: 0; background: transparent; color: var(--teks-2); font: inherit; font-size: 13px; font-weight: 600; padding: 6px 12px; border-radius: 8px; cursor: pointer; }
.tab button.aktif { background: var(--aksen); color: #fff; }
.tab button:focus-visible { outline: 2px solid var(--aksen-terang); outline-offset: 1px; }
.hitung-tab { opacity: .7; margin-left: 6px; font-variant-numeric: tabular-nums; }
.keamanan-email { border-top: 1px solid var(--garis); margin-top: 18px; padding-top: 14px; display: grid; gap: 10px; }
.keamanan-email h3 { font-size: 14px; margin: 0; }
.keamanan-email .jelas { margin: 0; font-size: 13px; color: var(--teks-2); max-width: 90ch; line-height: 1.55; }
.ringkas-email { display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 13px; }
.keamanan-email .alamat { min-width: 22ch; overflow-wrap: anywhere; }
.keamanan-email .blok-atas { display: block; width: fit-content; margin-top: 4px; }
.lebih { margin-top: 12px; }
.nowrap { white-space: nowrap; }
/* Karantina: akun + tombol Lepas satu baris, daftar bergulir */
.kar .top.bobol { gap: 0; max-height: 420px; overflow-y: auto; padding-right: 4px; }
.kar .top.bobol li { display: grid; grid-template-columns: minmax(0, 1fr) auto; column-gap: 10px; align-items: center; padding: 7px 0; border-bottom: 1px solid var(--garis); }
.kar .top.bobol li:last-child { border-bottom: 0; }
.kar .top.bobol .kecil { grid-column: 1; }
.kar .tombol-akun { grid-column: 2; grid-row: 1 / span 2; margin: 0; padding: 0; }
.kar-akun { display: flex; align-items: center; min-width: 0; }
</style>
