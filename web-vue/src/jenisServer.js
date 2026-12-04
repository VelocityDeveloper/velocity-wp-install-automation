import { computed, watch } from 'vue'
import { tabUrl } from './laravel.js'
// Tag pembeda mesin di menu Server: server hosting (servers.json, tujuan installer, CSF)
// vs mesin lain di servers-monitor.json: PC kantor (PC Lokal = dashboard ini, PC Backup; firewalld/ufw)
// dan node VPS velocity-cloud (Matsuba, Incus + nftables; hanya dipantau, tanpa Proteksi).
export const JENIS_SERVER = {
  hosting: { label: 'Hosting', kelas: 'biru', ket: 'Server hosting klien (DirectAdmin)' },
  lokal: { label: 'PC Lokal', kelas: 'ungu', ket: 'PC kantor: dashboard, installer, server dev' },
  backup: { label: 'PC Backup', kelas: 'teal', ket: 'PC kantor: tujuan backup DirectAdmin' },
  vps: { label: 'Node VPS', kelas: 'kuning', ket: 'Node Incus velocity-cloud: VPS & pod pelanggan, kelola di app /admin/node' },
}
export const jenisServer = (j) => JENIS_SERVER[j] || JENIS_SERVER.hosting
export const bukanHosting = (s) => !!s?.jenis && s.jenis !== 'hosting'

// Server terpilih di sub menu Server: ?s= di URL menang (tautan dibagikan), kalau kosong pakai pilihan
// terakhir (localStorage) supaya server tetap sama saat pindah Monitoring → Proteksi → WAF dst.
const KUNCI_SERVER = 'server-terpilih'
const bacaServer = () => { try { return localStorage.getItem(KUNCI_SERVER) || '' } catch { return '' } }
const simpanServer = (v) => { try { if (v) localStorage.setItem(KUNCI_SERVER, v) } catch { /* mode privat */ } }
export function pilihServer() {
  const s = tabUrl('s', '')
  watch(s, simpanServer, { immediate: true })
  return computed({ get: () => s.value || bacaServer(), set: (v) => { simpanServer(v); s.value = v } })
}
