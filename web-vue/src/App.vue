<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useRoute } from 'vue-router'
import Ikon from './components/Ikon.vue'
import KonfirmasiHost from './components/KonfirmasiHost.vue'
import { pakaiPolling } from './api.js'
import { tema, gantiTema } from './tema.js'
import { akun, muatAkun, inisial, URL_KELUAR } from './akun.js'

const route = useRoute()
const sekarang = ref(new Date())
let jam = null
onMounted(() => { jam = setInterval(() => { sekarang.value = new Date() }, 1000) })
onBeforeUnmount(() => clearInterval(jam))
onMounted(muatAkun)

const tanggal = computed(() => sekarang.value.toLocaleDateString('id-ID', { weekday: 'long', day: 'numeric', month: 'long' }))
const pukul = computed(() => sekarang.value.toLocaleTimeString('id-ID', { hour: '2-digit', minute: '2-digit', second: '2-digit' }))
const labelTema = computed(() => (tema.value === 'light' ? 'Ganti ke mode gelap' : 'Ganti ke mode terang'))

// Status server untuk kartu sambutan: ONLINE selama /api/stats menjawab
const stats = pakaiPolling('/api/stats', 5000)
const online = computed(() => !!stats.data.value && !stats.galat.value)
const ipLokal = computed(() => stats.data.value?.lan_ip || '')

const backup = pakaiPolling('/api/backup', 30000)
const backupBerikut = computed(() => {
  const d = backup.data.value
  if (!d) return 'Memuat…'
  if (d.state === 'running') return `Sedang berjalan · tahap ${d.phase || '-'}`
  return d.next_run ? `${new Date(d.next_run * 1000).toLocaleString('id-ID', { weekday: 'short', hour: '2-digit', minute: '2-digit' })} · PC Backup` : 'Jadwal belum diketahui'
})

const NAV = [
  { ke: '/', label: 'Dashboard', ikon: 'dashboard' },
  { grup: 'server', label: 'Server', ikon: 'server', anak: [
    { ke: '/server', label: 'Daftar Server', ikon: 'server', tepat: true },
    { ke: '/server/monitoring', label: 'Monitoring', ikon: 'pantau' },
  ] },
  // VelocityGuard = sistem keamanan server buatan sendiri pengganti cPGuard (alamat tetap /server/…)
  { grup: 'velocityguard', label: 'VelocityGuard', ikon: 'perisai', anak: [
    { ke: '/server/velocityguard', label: 'Celah & Insiden', ikon: 'perisai' },
    { ke: '/server/pantau', label: 'Pantauan Realtime', ikon: 'pantau' },
    { ke: '/server/spam', label: 'Spam', ikon: 'email' },
    { ke: '/server/proteksi', label: 'Proteksi', ikon: 'perisai' },
    { ke: '/server/antivirus', label: 'Antivirus', ikon: 'virus' },
    { ke: '/server/waf', label: 'WAF', ikon: 'waf' },
    { ke: '/server/cms', label: 'Kerentanan CMS', ikon: 'cms' },
    { ke: '/server/bruteforce', label: 'Brute Force', ikon: 'kunci' },
    { ke: '/server/reputasi', label: 'Reputasi IP', ikon: 'daftar' },
    { ke: '/server/limit', label: 'Limit Resource', ikon: 'server' },
    { ke: '/server/log', label: 'Log', ikon: 'dokumen' },
  ] },
  { ke: '/security', label: 'Security', ikon: 'perisai' },
  { grup: 'installer', label: 'Installer', ikon: 'installer', anak: [
    { ke: '/installer/wordpress', label: 'WordPress', ikon: 'wordpress' },
    { ke: '/installer/laravel', label: 'Aplikasi Custom', ikon: 'laravel' },
    { ke: '/paket', label: 'Paket', ikon: 'paket' },
  ] },
  // Grup bersub-menu: induknya tombol buka-tutup, bukan tautan
  { grup: 'claude', label: 'AI & Claude', ikon: 'claude', anak: [
    { ke: '/ai', label: 'AI Model', ikon: 'ai' },
    { ke: '/token', label: 'Token Usage', ikon: 'token', tepat: true },
    { ke: '/token/proyek', label: 'Token per Project', ikon: 'proyek' },
    { ke: '/token/bot-velocity', label: 'Token bot-velocity', ikon: 'token' },
  ] },
  { grup: 'pc', label: 'PC Lokal', ikon: 'komputer', anak: [
    { ke: '/berkas', label: 'File Manager', ikon: 'berkas' },
    { ke: '/projects', label: 'Project Lokal', ikon: 'proyek' },
    { ke: '/staging', label: 'Staging', ikon: 'wordpress' },
  ] },
  { grup: 'pcbackup', label: 'PC Backup', ikon: 'nas', anak: [
    { ke: '/pc-backup/status', label: 'Status Backup', ikon: 'cadangan' },
    { ke: '/pc-backup/backup', label: 'Backup', ikon: 'nas' },
    { ke: '/pc-backup/berkas', label: 'File Manager', ikon: 'berkas' },
    { ke: '/pc-backup/nextcloud', label: 'Nextcloud', ikon: 'awan' },
  ] },
  { grup: 'pantau', label: 'Pemantauan', ikon: 'pantau', anak: [
    { ke: '/notif-email', label: 'Notif Email', ikon: 'email' },
    { ke: '/tutorial', label: 'Statistik Tutorial', ikon: 'tutorial' },
    { ke: '/report', label: 'Report', ikon: 'laporan', tepat: true },
    { ke: '/report-bot-security', label: 'Report Bot Security', ikon: 'perisai' },
    { ke: '/object-storage', label: 'Object Storage', ikon: 'awan' },
    { ke: '/migrasi', label: 'Migrasi Farnaz', ikon: 'server', tepat: true },
  ] },
]
// tepat: hanya path itu sendiri (induk seperti /server tidak ikut aktif di /server/monitoring)
const aktif = (ke, tepat) => (ke === '/' || tepat ? route.path === ke : route.path.startsWith(ke))
// Grup terbuka bila dibuka manual atau salah satu anaknya sedang aktif
const grupBuka = ref({})
const grupTerbuka = (n) => grupBuka.value[n.grup] ?? n.anak.some((a) => aktif(a.ke))
const LAYANAN = [
  { url: '/n8n/', label: 'n8n', ikon: 'n8n' },
  { url: 'https://dash.velocity.ai.id/phpmyadmin', label: 'phpMyAdmin', ikon: 'database' },
  { url: '/newvdnet/', label: 'New VDNet', ikon: 'crm', dev: true },
]

// Laci menu di HP
const menuBuka = ref(false)
watch(() => route.fullPath, () => { menuBuka.value = false })
const tutupEsc = (e) => { if (e.key === 'Escape') menuBuka.value = false }
onMounted(() => document.addEventListener('keydown', tutupEsc))
onBeforeUnmount(() => document.removeEventListener('keydown', tutupEsc))
</script>

<template>
  <div class="kerangka">
    <header class="atas-hp">
      <button class="ikon-tombol" type="button" aria-label="Buka menu" :aria-expanded="menuBuka" aria-controls="sisi" @click="menuBuka = true"><Ikon nama="menu" /></button>
      <RouterLink to="/" class="merek"><img src="/ikon.png" alt="" width="28" height="28"><span>Local PC</span></RouterLink>
      <span class="pil" :class="online ? 'baik' : 'bahaya'">{{ online ? 'Online' : 'Offline' }}</span>
      <button class="ikon-tombol" type="button" :aria-label="labelTema" :title="labelTema" @click="gantiTema"><Ikon :nama="tema === 'light' ? 'bulan' : 'matahari'" /></button>
      <RouterLink v-if="akun" to="/profil" class="avatar" :title="`Profil ${akun.nama}`" :aria-label="`Profil ${akun.nama}`">{{ inisial(akun.nama) }}</RouterLink>
    </header>
    <div v-if="menuBuka" class="tirai" @click="menuBuka = false" />

    <aside id="sisi" class="sisi" :class="{ buka: menuBuka }" aria-label="Menu utama">
      <div class="sisi-atas">
        <RouterLink to="/" class="merek"><img src="/ikon.png" alt="" width="30" height="30"><span>Velocity <b>Local PC</b></span></RouterLink>
        <span class="sisi-aksi">
          <button class="ikon-tombol tema-desktop" type="button" :aria-label="labelTema" :title="labelTema" @click="gantiTema"><Ikon :nama="tema === 'light' ? 'bulan' : 'matahari'" /></button>
          <button class="ikon-tombol tutup" type="button" aria-label="Tutup menu" @click="menuBuka = false"><Ikon nama="tutup" /></button>
        </span>
      </div>

      <section class="sambutan">
        <div class="sambutan-baris">
          <span class="tanggal">{{ tanggal }}</span>
          <span class="pil" :class="online ? 'baik' : 'bahaya'">{{ online ? 'Online' : 'Offline' }}</span>
        </div>
        <p class="pukul"><Ikon nama="jam" :ukuran="15" /> {{ pukul }}</p>
        <p v-if="ipLokal" class="ip-lokal">IP lokal <b>{{ ipLokal }}</b></p>
      </section>

      <nav class="nav-kartu" aria-label="Halaman">
        <template v-for="n in NAV" :key="n.ke || n.grup">
          <template v-if="n.anak">
            <button
              type="button" class="nav-item nav-induk" :class="{ berisi: n.anak.some((a) => aktif(a.ke)) }"
              :aria-expanded="grupTerbuka(n)" :aria-controls="`sub-${n.grup}`"
              @click="grupBuka[n.grup] = !grupTerbuka(n)">
              <Ikon :nama="n.ikon" :ukuran="18" /><span>{{ n.label }}</span>
              <Ikon nama="bawah" :ukuran="16" class="panah" :class="{ putar: grupTerbuka(n) }" />
            </button>
            <div v-show="grupTerbuka(n)" :id="`sub-${n.grup}`" class="nav-sub">
              <RouterLink v-for="a in n.anak" :key="a.ke" :to="a.ke" class="nav-item" :class="{ aktif: aktif(a.ke, a.tepat) }">
                <Ikon :nama="a.ikon" :ukuran="16" /><span>{{ a.label }}</span>
              </RouterLink>
            </div>
          </template>
          <RouterLink v-else :to="n.ke" class="nav-item" :class="{ aktif: aktif(n.ke) }">
            <Ikon :nama="n.ikon" :ukuran="18" /><span>{{ n.label }}</span>
          </RouterLink>
        </template>
      </nav>

      <nav class="nav-kartu" aria-label="Layanan kantor">
        <p class="nav-judul">Layanan</p>
        <a v-for="l in LAYANAN" :key="l.url" :href="l.url" class="nav-item">
          <Ikon :nama="l.ikon" :ukuran="18" /><span>{{ l.label }}</span>
          <em v-if="l.dev" class="lencana">DEV</em>
        </a>
      </nav>

      <section v-if="akun" class="akun-kartu" aria-label="Akun">
        <RouterLink to="/profil" class="akun-info" :class="{ aktif: route.path === '/profil' }">
          <span class="avatar" aria-hidden="true">{{ inisial(akun.nama) }}</span>
          <span class="akun-teks"><b>{{ akun.nama }}</b><small>{{ akun.sumber === 'vdnet' ? 'VD.net' : 'Akun dashboard' }}<template v-if="akun.peran.length"> · {{ akun.peran[0] }}</template></small></span>
        </RouterLink>
        <a :href="URL_KELUAR" class="ikon-tombol" title="Keluar" aria-label="Keluar"><Ikon nama="keluar" :ukuran="18" /></a>
      </section>

      <RouterLink to="/#backup" class="kartu-bawah">
        <span class="kb-ikon"><Ikon nama="cadangan" :ukuran="18" /></span>
        <span><b>{{ backup.data.value?.state === 'running' ? 'Backup sistem berjalan' : 'Backup berikutnya' }}</b><small>{{ backupBerikut }}</small></span>
      </RouterLink>
    </aside>

    <main class="utama">
      <RouterView />
    </main>
    <KonfirmasiHost />
  </div>
</template>

<style scoped>
.kerangka { display: grid; grid-template-columns: 272px minmax(0, 1fr); gap: 20px; padding: 20px; min-height: 100vh; }
.sisi { display: flex; flex-direction: column; gap: 14px; position: sticky; top: 20px; align-self: start; height: calc(100vh - 40px); overflow-y: auto; scrollbar-width: thin; scrollbar-color: var(--garis) transparent; }
.sisi::-webkit-scrollbar { width: 4px; }
.sisi::-webkit-scrollbar-track { background: transparent; }
.sisi::-webkit-scrollbar-thumb { background: var(--garis); border-radius: 999px; }
.sisi::-webkit-scrollbar-thumb:hover { background: var(--teks-3); }
.sisi-atas { display: flex; align-items: center; justify-content: space-between; padding: 4px 6px 2px; }
.merek { display: inline-flex; align-items: center; gap: 10px; color: var(--teks); font-weight: 600; font-size: 15px; }
.merek b { font-weight: 700; color: var(--aksen-terang); }
.merek img { border-radius: 8px; }
.ikon-tombol { display: grid; place-items: center; width: 40px; height: 40px; border: 0; border-radius: 10px; background: transparent; color: var(--teks-2); cursor: pointer; }
.ikon-tombol:hover { background: var(--kartu-2); color: var(--teks-kuat); }
.tutup { display: none; }
.sisi-aksi { display: flex; gap: 2px; }

.sambutan { padding: 16px 18px; border-radius: var(--radius); background: var(--kartu); border: 1px solid var(--garis); }
.sambutan-baris { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.ip-lokal { margin: 6px 0 0; font-size: 12.5px; color: var(--teks-2); }
.ip-lokal b { color: var(--teks-kuat); font-weight: 600; font-variant-numeric: tabular-nums; user-select: all; }
.tanggal { font-size: 11.5px; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; color: var(--teks-3); }
.pukul { display: flex; align-items: center; gap: 6px; margin: 8px 0 0; color: var(--teks-2); font-variant-numeric: tabular-nums; }

.nav-kartu { display: flex; flex-direction: column; gap: 2px; padding: 8px; border-radius: var(--radius); background: var(--kartu); border: 1px solid var(--garis); }
.nav-judul { margin: 6px 10px 4px; font-size: 11.5px; font-weight: 600; color: var(--teks-3); text-transform: uppercase; letter-spacing: .04em; }
.nav-item { display: flex; align-items: center; gap: 12px; min-height: 42px; padding: 0 12px; border-radius: var(--radius-kecil); color: var(--teks-2); font-weight: 500; }
.nav-item:hover { background: var(--kartu-2); color: var(--teks-kuat); }
.nav-item.aktif { background: var(--kartu-2); color: var(--teks-kuat); box-shadow: inset 3px 0 0 var(--aksen-terang); }
.nav-item.aktif :deep(svg) { color: var(--aksen-terang); }
.nav-induk { width: 100%; border: 0; background: transparent; font: inherit; text-align: left; cursor: pointer; }
.nav-induk.berisi { color: var(--teks-kuat); }
.nav-induk.berisi > :deep(svg:first-child) { color: var(--aksen-terang); }
.nav-induk:focus-visible { outline: 2px solid var(--aksen-terang); outline-offset: -2px; }
.nav-induk .panah { margin-left: auto; transition: transform .2s; }
.nav-induk .panah.putar { transform: rotate(180deg); }
.nav-sub { display: flex; flex-direction: column; gap: 2px; margin-left: 21px; padding-left: 8px; border-left: 1px solid var(--garis); }
.nav-sub .nav-item { min-height: 38px; font-size: 14px; }
@media (prefers-reduced-motion: reduce) { .nav-induk .panah { transition: none; } }
.lencana { margin-left: auto; padding: 1px 7px; border-radius: 6px; font-style: normal; font-size: 10.5px; font-weight: 700; color: var(--waspada); background: rgba(232, 181, 74, .12); }

.akun-kartu { margin-top: auto; display: flex; align-items: center; gap: 4px; padding: 6px 6px 6px 8px; border-radius: var(--radius); background: var(--kartu); border: 1px solid var(--garis); }
.akun-info { flex: 1; min-width: 0; display: flex; align-items: center; gap: 10px; padding: 4px 6px; border-radius: var(--radius-kecil); color: var(--teks); }
.akun-info:hover, .akun-info.aktif { background: var(--kartu-2); color: var(--teks-kuat); }
.akun-teks { min-width: 0; }
.akun-teks b, .akun-teks small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.akun-teks b { font-size: 13.5px; font-weight: 600; }
.akun-teks small { font-size: 12px; color: var(--teks-3); }
.akun-kartu a.ikon-tombol:hover { color: var(--bahaya); }
.akun-kartu + .kartu-bawah { margin-top: 0; }
.atas-hp .avatar { width: 34px; height: 34px; font-size: 12px; }
.kartu-bawah {
  margin-top: auto; display: flex; align-items: center; gap: 12px; padding: 14px 16px; border-radius: var(--radius);
  background: linear-gradient(135deg, #2346c9, #3d6bff 60%, #5b8cff); color: #fff;
}
.kartu-bawah:hover { color: #fff; filter: brightness(1.08); }
.kartu-bawah b { display: block; font-size: 13.5px; }
.kartu-bawah small { display: block; font-size: 12px; opacity: .85; }
.kb-ikon { display: grid; place-items: center; width: 34px; height: 34px; border-radius: 10px; background: rgba(255, 255, 255, .16); flex: none; }

.utama { min-width: 0; border-radius: 22px; background: var(--kaca); border: 1px solid var(--garis); padding: 26px 28px 32px; }
.atas-hp, .tirai { display: none; }

@media (max-width: 960px) {
  .kerangka { grid-template-columns: minmax(0, 1fr); padding: 0; gap: 0; align-content: start; }
  .atas-hp { display: flex; align-items: center; gap: 10px; position: sticky; top: 0; z-index: 20; padding: 10px 16px; background: var(--kaca-atas); border-bottom: 1px solid var(--garis); backdrop-filter: blur(8px); }
  .atas-hp .pil { margin-left: auto; }
  .sisi { position: fixed; z-index: 40; inset: 0 auto 0 0; width: min(300px, 86vw); height: 100vh; top: 0; padding: 16px; background: var(--panel); transform: translateX(-105%); transition: transform .2s ease; visibility: hidden; }
  .sisi.buka { transform: none; visibility: visible; }
  .tutup { display: grid; }
  .tema-desktop { display: none; }
  .tirai { display: block; position: fixed; inset: 0; z-index: 30; background: rgba(0, 0, 0, .55); }
  .utama { border-radius: 0; border: 0; padding: 20px 16px 32px; background: transparent; }
}
@media (prefers-reduced-motion: reduce) { .sisi { transition: none; } }
</style>
