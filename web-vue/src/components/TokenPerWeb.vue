<script setup>
// Token per Web (bagian bawah /token, ganti tabel per orang sejak 5 Des 2026): biaya Claude tiap web & lead
// sebelum/sesudah deal + sisa belum terlacak per tugas. Data: scripts/token-web/jalankan (timer token-web, tiap 30 menit)
// → /brain/token-web.json. Logika sama dengan skema artifact "Token per Web" (checkpoint di /root/token-per-web-skema).
import { ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { pakaiPolling } from '../api.js'

const props = defineProps({ akun: { type: String, default: '1' }, acuan: { type: Object, default: null } })
const akar = ref(null)
const { data, galat } = pakaiPolling('/brain/token-web.json', 600000)
let api = null

// shortcut: kode DOM imperatif dari mockup (innerHTML), bukan template Vue; ubah ke template bila halaman ini sering diubah.
function pasang(root) {
  const $ = r => root.querySelector(`[data-r="${r}"]`)
  const SEG = [["bot","Bot Konsep","--seri-3"],["cs","Manual sebelum deal","--seri-6"],["inst","Installer","--seri-2"],["wm","Webmaster","--seri-1"],["rev","Revisi","--seri-5"],["sup","Support","--seri-4"],["lain","Lainnya","--silang"]];
  const KET = {
    bot: ["Giliran agent di grup Konsep bot.velocity.ai.id, percakapan \"WA1 · 08…\" per nomor WA.", "Riwayat velocity-bot /var/lib/velocity/bot/riwayat/*.jsonl, entri \"selesai\". Token baru dicatat sejak 1 Des 2026.", "Nomor WA → lead belum deal (konsep_chat), atau web milik nomor itu (tb_webhost wa/hp). Beberapa web: dibagi rata."],
    cs: ["Sesi Claude Code siapa pun sebelum deal, termasuk semua sesi untuk lead yang belum deal (demo, konsep, penawaran).", "token.json, sumber yang sama dengan Token Usage.", "Judul sesi memuat domain atau nomor WA. Sesi analisis chat/lead tanpa penanda di judul dicari di isi sesinya: nomor WA, domain, slug preview, atau nama lead. Tidak ketemu: baris \"Lead & CS umum\"."],
    inst: ["Installer otomatis WordPress (per domain) dan Aplikasi Custom (per project-xxx).", "/var/lib/velocity/ai/usage.jsonl (biaya_usd), akun dari claude-akun/pilihan.jsonl. Sama dengan Token per Project.", "Domain langsung ke web; project-xxx lewat konsep_chat.proyek_slug ke web atau lead. Beberapa web: dibagi rata."],
    wm: ["Sesi Claude Code pengguna divisi Webmaster sesudah deal.", "token.json, sumber yang sama dengan Token Usage.", "Judul sesi memuat domain web atau nomor WA klien, tanggal sesudah deal."],
    rev: ["Sesi Claude Code pengguna divisi Revisi sesudah deal (revisi klien).", "token.json, sumber yang sama dengan Token Usage.", "Judul sesi memuat domain web atau nomor WA klien, tanggal sesudah deal."],
    sup: ["Sesi Claude Code pengguna divisi Support sesudah deal (panduan, perbaikan, pertanyaan klien).", "token.json, sumber yang sama dengan Token Usage.", "Judul sesi memuat domain web atau nomor WA klien, tanggal sesudah deal."],
    lain: ["Sesi sesudah deal dari divisi lain: PM, CS, Manajer, Ads, dan pengguna tanpa divisi (bot/otomasi selain installer).", "token.json, sumber yang sama dengan Token Usage.", "Judul sesi memuat domain web atau nomor WA klien, tanggal sesudah deal."],
    sisa: ["Pemakaian akun di minggu ini yang belum bisa dikaitkan ke web atau lead: server & VelocityGuard, pengembangan sistem (dash, bot, CRM), sesi tanpa domain/nomor di judul, installer Custom tanpa proyek_slug.", "Puncak mingguan akun dari limit.json / limit-2.json (angka Anthropic, sama dengan Token Usage).", "Puncak − total yang terlacak. Perkiraan, karena biaya diubah ke % dengan patokan median siklus lalu."],
  };
  const KEL = { baru: "Order baru", lama: "Web lama", lead: "Lead" };
  const KET_KEL = { "": "semua web dan lead", baru: "order deal 16 Okt – 4 Des (konsep_chat)", lama: "web lain di CRM (deal sebelum 16 Okt atau di luar konsep_chat)", lead: "lead konsep_chat yang belum deal" };
  const SIKLUS = { 1: { hari: 2, jam: 10 }, 2: { hari: 0, jam: 4 } }; // sama dengan Token.vue
  const pct = (n, d = 2) => (n > 0 && n < 0.01 ? "<0,01" : n.toLocaleString("id-ID", { minimumFractionDigits: d, maximumFractionDigits: d })) + "%";
  const jml = s => SEG.reduce((a, x) => a + (s[x[0]] || 0), 0);
  const HARI = ["Min", "Sen", "Sel", "Rab", "Kam", "Jum", "Sab"], BLN = ["Jan","Feb","Mar","Apr","Mei","Jun","Jul","Agu","Sep","Okt","Nov","Des"];
  const iso = d => `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;
  const label = (d, jam) => `${HARI[d.getUTCDay()]}, ${d.getUTCDate()} ${BLN[d.getUTCMonth()]}, ${String(jam).padStart(2, "0")}.00`;
  const tglPendek = s => { if (!s) return "–"; const d = new Date(s + "T00:00Z"); return `${d.getUTCDate()} ${BLN[d.getUTCMonth()]} ${String(d.getUTCFullYear()).slice(2)}`; };
  const bar = (s, skala) => { const t = jml(s); return `<div class="bar" style="width:${Math.max(t / skala * 100, 1)}%" title="${pct(t)}">` + SEG.map(x => s[x[0]] > 0 ? `<i style="width:${s[x[0]] / t * 100}%;background:var(${x[2]})"></i>` : "").join("") + "</div>"; };
  const kiniWIB = new Date(Date.now() + 7 * 3600e3), hariIni = new Date(Date.UTC(kiniWIB.getUTCFullYear(), kiniWIB.getUTCMonth(), kiniWIB.getUTCDate()));
  let D = { baris: [], puncak: {} }, akun = +props.akun || 1, kel = "", pel = "", batas = 100, terakhir = null;
  const sel = $("fMinggu"), tb = $("order"), cari = $("fCari");
  // Gabungan: % dari jatah kedua akun dijumlah, ditimbang USD per 1% (token-acuan.json) → 100% = kedua akun penuh.
  let ACUAN = { 1: 28.11, 2: 10.89 }, BOBOT = {};
  const aturBobot = () => { BOBOT = { 1: ACUAN[1] / (ACUAN[1] + ACUAN[2]), 2: ACUAN[2] / (ACUAN[1] + ACUAN[2]) }; };
  aturBobot();
  const namaAkun = () => akun === "gab" ? "Gabungan Claude 1 + 2" : `Claude ${akun}`;
  // rentang & bobot akun a pada minggu r (null = akun tak ikut)
  const rAkun = (r, a) => !r ? { dari: "", sampai: "9999" } : akun === "gab" ? r.per[a] : String(akun) === String(a) ? r : null;
  const bobot = (r, a) => r && akun === "gab" ? BOBOT[a] : 1;
  const pendek = x => x.teks.replace(" · berjalan", "").replace(/, \d\d\.00/g, "").replace(/,/g, "");
  function daftarMinggu(ak = akun) {
    if (ak === "gab") { // minggu Claude 1 + minggu Claude 2 yang dimulai Minggu sebelumnya (tumpang tindih 6 hari)
      const m1 = daftarMinggu(1), m2 = daftarMinggu(2);
      return m1.map((x, i) => { const y = m2.find(z => z.dari <= x.dari) || m2[i];
        return { dari: x.dari, sampai: x.sampai, per: { 1: x, 2: y }, teks: `C1 ${pendek(x)} + C2 ${pendek(y)}${i === 0 ? " · berjalan" : ""}` }; });
    }
    const { hari, jam } = SIKLUS[ak], m = [];
    let a = new Date(hariIni); a.setUTCDate(a.getUTCDate() - ((a.getUTCDay() - hari + 7) % 7));
    if (a.getTime() === hariIni.getTime() && kiniWIB.getUTCHours() < jam) a.setUTCDate(a.getUTCDate() - 7);
    for (let i = 0; i < 12; i++) {
      const b = new Date(a); b.setUTCDate(b.getUTCDate() + 7);
      m.push({ dari: iso(a), sampai: iso(b), teks: `${label(a, jam)} – ${label(b, jam)}${i === 0 ? " · berjalan" : ""}` });
      a = new Date(a); a.setUTCDate(a.getUTCDate() - 7);
    }
    return m;
  }
  function isiMinggu() {
    const m = daftarMinggu(), v = sel.value;
    sel.innerHTML = m.map((x, i) => `<option value="${i}">${x.teks}</option>`).join("") + `<option value="semua">Semua minggu, kedua akun</option>`;
    sel._m = m; if (v && [...sel.options].some(o => o.value === v)) sel.value = v;
  }
  // Satu baris web/lead → seg dalam rentang + sebelum/sesudah deal (lead selalu sebelum; hari reset ikut siklus baru).
  function rekap(o, r) {
    const seg = {}; let sbl = 0, ssd = 0;
    for (const [tg, per] of Object.entries(o.hari)) {
      for (const [a, x] of Object.entries(per)) {
        const ra = rAkun(r, a), w = bobot(r, a);
        if (!ra || tg < ra.dari || tg >= ra.sampai) continue;
        for (const k in x) { const v = x[k] * w; seg[k] = (seg[k] || 0) + v; if (o.kel === "lead" || !o.deal || tg < o.deal) sbl += v; else ssd += v; }
      }
    }
    return { ...o, seg, sbl, ssd };
  }
  function hitung() {
    const v = sel.value, r = v === "semua" ? null : sel._m[+v], q = cari.value.trim().toLowerCase();
    const O = D.baris.filter(o => !kel || o.kel === kel).map(o => rekap(o, r)).filter(o => jml(o.seg) > 0).sort((a, b) => jml(b.seg) - jml(a.seg));
    const pk1 = r && akun === "gab" ? [1, 2].map(a => D.puncak[a]?.[r.per[a].sampai]) : null;
    const puncak = !r ? null : akun === "gab" ? (pk1.every(x => x != null) ? pk1[0] * BOBOT[1] + pk1[1] * BOBOT[2] : null) : D.puncak[akun]?.[r.sampai];
    $("ketRentang").textContent = r ? `${akun === "gab" ? "Gabungan" : "Siklus Claude " + akun}: ${sel.options[sel.selectedIndex].text.replace(" · berjalan", "")}` : "Semua minggu, kedua akun dijumlah";
    const tot = Object.fromEntries(SEG.map(x => [x[0], O.reduce((a, o) => a + (o.seg[x[0]] || 0), 0)])), lacak = jml(tot);
    const sbl = O.reduce((a, o) => a + o.sbl, 0), ssd = O.reduce((a, o) => a + o.ssd, 0);
    const sisa = puncak != null && !kel ? Math.max(0, puncak - lacak) : 0;
    const hit = { baru: 0, lama: 0, lead: 0 }; O.forEach(o => hit[o.kel]++);
    $("kotak").innerHTML = [
      ["Puncak mingguan", puncak != null ? pct(puncak, 0) : "–", r ? (akun === "gab" && pk1.every(x => x != null) ? `C1 ${pct(pk1[0], 0)} × ${pct(BOBOT[1] * 100, 0)} + C2 ${pct(pk1[1], 0)} × ${pct(BOBOT[2] * 100, 0)}` : "") + `${akun === "gab" ? "" : namaAkun() + ", angka Anthropic"}${r === sel._m[0] ? " (berjalan)" : ""}` : "pilih satu minggu"],
      ["Terlacak ke " + (kel ? KEL[kel].toLowerCase() : "web & lead"), pct(lacak), puncak ? `${pct(lacak / puncak * 100, 0)} dari puncak` : "jatah, dijumlah"],
      ["Belum terlacak", puncak != null && !kel ? pct(sisa) : "–", puncak != null && !kel ? `${pct(sisa / puncak * 100, 0)} dari puncak` : (kel ? "hanya di kelompok Semua" : "perlu puncak satu minggu")],
      ["Web & lead aktif", `${O.length}`, `baru ${hit.baru} · lama ${hit.lama} · lead ${hit.lead}`],
    ].map(([a, b, c]) => `<div class="kotak"><span>${a}</span><b>${b.replace("%", "<small>%</small>")}</b><em>${c}</em></div>`).join("");
    $("ketKotak").textContent = `Kelompok: ${KET_KEL[kel]}. Sebelum deal ${pct(sbl)} · sesudah deal ${pct(ssd)}. Data per hari; hari reset masuk siklus baru (sama dengan Token Usage).`;
    totTerakhir = { ...tot, sisa }; semuaTerakhir = lacak + sisa || 1;
    $("porsi").innerHTML = SEG.map(x => tot[x[0]] > 0 ? `<i tabindex="0" data-seg="${x[0]}" aria-label="${x[1]}" style="flex:${tot[x[0]]};background:var(${x[2]})"></i>` : "").join("") + (sisa > 0 ? `<i tabindex="0" data-seg="sisa" class="sisa" aria-label="Belum terlacak" style="flex:${sisa}"></i>` : "");
    $("legend").innerHTML = SEG.map(x => `<span tabindex="0" data-seg="${x[0]}"><span class="dot" style="background:var(${x[2]})"></span>${x[1]}<b>${pct(tot[x[0]] / semuaTerakhir * 100, 0)}</b><small>${pct(tot[x[0]])}</small></span>`).join("") + (sisa > 0 ? `<span tabindex="0" data-seg="sisa"><span class="dot sisa"></span>Belum terlacak<b>${pct(sisa / semuaTerakhir * 100, 0)}</b><small>${pct(sisa)}</small></span>` : "");
    const pk = {}; for (const o of O) (pk[(o.kel === "lead" ? "Lead · " : "") + o.paket] ??= []).push(o);
    const P = Object.entries(pk).map(([paket, xs]) => ({ paket, n: xs.length, sbl: xs.reduce((a, o) => a + o.sbl, 0) / xs.length, ssd: xs.reduce((a, o) => a + o.ssd, 0) / xs.length, seg: Object.fromEntries(SEG.map(x => [x[0], xs.reduce((a, o) => a + (o.seg[x[0]] || 0), 0) / xs.length])), tot: xs.reduce((a, o) => a + jml(o.seg), 0) })).sort((a, b) => b.tot - a.tot).slice(0, 12);
    const maxP = Math.max(...P.map(p => jml(p.seg)), 0.001);
    $("paket").innerHTML = P.length ? P.map(p => `<div class="baris-alur"><span>${p.paket}</span><span class="k r">${p.n}</span><span class="k r">${pct(p.tot)}</span>${bar(p.seg, maxP)}<span class="k r">${pct(p.sbl)}</span><span class="k r">${pct(p.ssd)}</span><b class="k">${pct(jml(p.seg))}</b></div>`).join("") : `<p class="redup" style="padding:12px 4px">Tidak ada pemakaian di minggu ini.</p>`;
    const T = q ? O.filter(o => o.web.includes(q) || (o.nama || "").toLowerCase().includes(q)) : O;
    const maxO = Math.max(...T.map(o => jml(o.seg)), 0.001);
    tb.innerHTML = T.length ? T.slice(0, batas).map(o => `<tr class="order" tabindex="0" aria-expanded="false"><td><b style="font-weight:600">${o.web}</b>${o.nama ? `<small>${o.nama}</small>` : ""}</td><td><span class="lencana ${o.kel}">${KEL[o.kel]}</span></td><td>${o.paket}</td><td>${tglPendek(o.deal)}</td><td class="k">${pct(o.sbl)}</td><td class="k">${pct(o.ssd)}</td><td class="k"><b>${pct(jml(o.seg))}</b></td><td style="min-width:180px">${bar(o.seg, maxO)}</td><td>›</td></tr><tr class="rinci" hidden><td colspan="9"><div class="rinci-grid">${SEG.map(x => `<div><span><span class="dot" style="background:var(${x[2]})"></span>${x[1]}</span><b>${pct(o.seg[x[0]] || 0)}</b></div>`).join("")}</div></td></tr>`).join("") : `<tr><td colspan="9" class="redup">Tidak ada pemakaian di minggu ini.</td></tr>`;
    const lagi = $("lagi");
    lagi.hidden = T.length <= batas; lagi.textContent = `Tampilkan semua (${T.length})`;
    $("ketTabel").textContent = `${T.length} baris · klik baris untuk rincian`;
    hitungTugas(r, sisa, puncak);
  }
  // Kartu tugas: sesi Claude yang tak terlacak ke web/lead, dikelompokkan per tugas + orang (data sejak 1 Nov).
  const tambahHari = (s, n) => { const d = new Date(s + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
  function hitungTugas(r, sisa, puncak) {
    const T = D.tugas, kartu = $("kartuTugas");
    if (!T || kel) { kartu.hidden = true; return; }
    kartu.hidden = false;
    const per = {}, M = r && T.minggu?.[String(akun) === "2" ? tambahHari(r.dari, 2) : r.dari]; // kunci = awal minggu Claude 1
    for (let [k, o, a, tg, v, n, ss] of T.baris) {
      const ra = rAkun(r, a); if (!ra || tg < ra.dari || tg >= ra.sampai) continue;
      if (pel && (T.jenis?.[o] || "manusia") !== pel) continue;
      v *= bobot(r, a);
      const w = bobot(r, a), tambah = (kk, nv, nn) => { const x = per[kk] ??= { v: 0, n: 0, orang: {}, sesi: {} }; x.v += nv; x.n += nn; x.orang[o] = (x.orang[o] || 0) + nv; return x; };
      if (!M) { const x = tambah("k" + k, v, n), so = x.sesi[o] ??= {}; for (const [si, sv] of ss || []) { const z = so[si] ??= { v: 0, tg: "" }; z.v += sv * w; if (tg > z.tg) z.tg = tg; } continue; }
      let sisaV = v; // kategori dinamis per sesi; sesi belum dikelompokkan → satu baris "sesi baru"
      for (const [si, sv] of ss || []) { const kd = M.sesi[si], x = tambah(kd != null ? "d" + kd : "baru", sv * w, 1), z = (x.sesi[o] ??= {})[si] ??= { v: 0, tg: "" }; z.v += sv * w; if (tg > z.tg) z.tg = tg; sisaV -= sv * w; }
      if (sisaV > 1e-6) tambah("baru", sisaV, 0); // sesi < 0,0005% tak dirinci
    }
    const L = Object.entries(per).map(([k, x]) => ({ ...(k === "baru" ? { nama: "Sesi baru, menunggu pengelompokan berikutnya" } : k[0] === "d" ? { nama: M.kat[+k.slice(1)][0], ket: M.kat[+k.slice(1)][1] } : { nama: T.kelas[+k.slice(1)] }), ...x })).sort((a, b) => b.v - a.v);
    const tercatat = L.reduce((a, x) => a + x.v, 0);
    // selisih puncak − terlacak − tercatat: terpakai menurut Anthropic tapi tak ada sesinya (atau meleset patokan)
    if (!pel && puncak != null && L.length && sisa - tercatat > 0.005) L.push({ nama: "Terpakai menurut Anthropic, tapi tidak tercatat di sesi mana pun", v: sisa - tercatat, n: "–", orang: {}, takTercatat: true });
    const total = L.reduce((a, x) => a + x.v, 0) || 1, maks = Math.max(...L.map(x => x.v), 1e-9);
    $("ketTugas").textContent = (r && r.dari < "2026-11-01") ? "Data tugas baru tersedia sejak 1 Nov 2026." :
      pel ? `Sesi ${({ manusia: "manual manusia", bot: "bot", otomasi: "otomasi" })[pel]}: ${pct(tercatat)}${puncak != null ? ` dari puncak − terlacak ${pct(sisa)}` : ""}. Sesi dihitung per hari.` : `Tercatat di sesi ${pct(tercatat)}${puncak != null ? ` · puncak − terlacak ${pct(sisa)} · selisih ${pct(Math.abs(sisa - tercatat))} (perkiraan patokan)` : ""}. Sesi dihitung per hari, jadi satu sesi lintas hari bisa terhitung lebih dari sekali.`;
    if (r && r.dari >= "2026-11-01") $("ketTugas").textContent = (M ? `Kategori minggu ini dibentuk otomatis (Claude Haiku) dari judul + isi sesi, diperbarui ${new Date(M.dibuat * 1000).toLocaleString("id-ID", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}. ` : "Kategori kata kunci tetap (minggu ini belum dikelompokkan otomatis). ") + $("ketTugas").textContent;
    $("jmlSesi").textContent = L.reduce((a, x) => a + (+x.n || 0), 0).toLocaleString("id-ID");
    $("jmlJatah").textContent = pct(L.length ? total : 0);
    const nm = i => T.jenis?.[i] === "bot" ? `<span class="lbl-bot">${T.orang[i]}</span>` : T.orang[i], esc = t => t.replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
    $("tugas").innerHTML = L.length ? L.map((x, i) => {
      const or = Object.entries(x.orang).sort((a, b) => b[1] - a[1]);
      return `<div class="baris-alur tugas baris-tugas" tabindex="0" aria-expanded="false" data-i="${i}"><span>${esc(x.nama)}${x.ket ? `<small class="ket-kat">${esc(x.ket)}</small>` : ""}</span><span class="k r">${x.n}</span><b class="k">${pct(x.v)}</b><div style="display:flex;align-items:center;gap:8px"><div class="bar-tugas" style="width:${Math.max(x.v / maks * 100, 1)}%"></div><span class="r" style="font-size:12px">${pct(x.v / total * 100, 0)}</span></div><span class="orang">${x.takTercatat ? `<span class="redup">tak ada sesi: chat claude.ai / PC tanpa log, atau patokan konversi meleset</span>` : ""}${or.slice(0, 3).map(([o, v]) => `<b>${nm(o)}</b> ${pct(v, 1)}`).join(" · ")}${or.length > 3 ? ` · +${or.length - 3} lainnya` : ""}</span></div><div class="rinci-tugas" hidden>${or.map(([o, v]) => { const S = Object.entries(x.sesi?.[o] || {}).sort((a, b) => b[1].v - a[1].v);
        return `<button type="button" class="orang-btn" aria-expanded="false">${nm(o)}<b>${pct(v)}</b><small>${S.length} sesi</small></button><ol class="sesi-orang" hidden>${S.map(([si, z]) => { const [sid, judul] = T.sesi[si]; return `<li><span class="judul-sesi" title="${sid}">${esc(judul)}</span><span>${tglPendek(z.tg)} · <code>${sid.slice(0, 8)}</code></span><b>${pct(z.v)}</b></li>`; }).join("")}</ol>`; }).join("")}</div>`;
    }).join("") : `<p class="redup" style="padding:12px 4px">Tidak ada sesi tak terlacak di minggu ini.</p>`;
  }
  let totTerakhir = {}, semuaTerakhir = 1;
  const tip = $("tip"); document.body.appendChild(tip);
  const NAMA = Object.fromEntries([...SEG.map(x => [x[0], x]), ["sisa", ["sisa", "Belum terlacak", ""]]]);
  function tampilTip(el) {
    const k = el.dataset.seg, x = NAMA[k], [apa, sumber, cocok] = KET[k];
    tip.innerHTML = `<b><span class="dot ${k === "sisa" ? "sisa" : ""}" style="${x[2] ? `background:var(${x[2]})` : ""}"></span>${x[1]}</b><span class="tip-tahap">${pct(totTerakhir[k] || 0)} jatah · ${pct((totTerakhir[k] || 0) / semuaTerakhir * 100, 0)} dari total</span><p>${apa}</p><dl><dt>Sumber</dt><dd>${sumber}</dd><dt>${k === "sisa" ? "Hitungan" : "Ke web"}</dt><dd>${cocok}</dd></dl>`;
    tip.hidden = false;
    const a = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.min(Math.max(8, a.left + a.width / 2 - w / 2), innerWidth - w - 8) + "px";
    tip.style.top = Math.max(8, a.bottom + 8 + h < innerHeight ? a.bottom + 8 : a.top - h - 8) + "px";
  }
  const sembunyiTip = () => { tip.hidden = true; };
  for (const id of ["porsi", "legend"]) {
    const w = $(id);
    w.addEventListener("mouseover", e => { const el = e.target.closest("[data-seg]"); if (el) tampilTip(el); else sembunyiTip(); });
    w.addEventListener("mouseleave", sembunyiTip);
    w.addEventListener("focusin", e => { const el = e.target.closest("[data-seg]"); if (el) tampilTip(el); });
    w.addEventListener("focusout", sembunyiTip);
    w.addEventListener("click", e => { const el = e.target.closest("[data-seg]"); if (el) tampilTip(el); });
  }
  const tutupEsc = e => { if (e.key === "Escape") sembunyiTip(); };
  document.addEventListener("scroll", sembunyiTip, { passive: true, capture: true });
  const gerak = e => { if (!tip.hidden && !e.target.closest?.("[data-seg]")) sembunyiTip(); };
  document.addEventListener("pointermove", gerak, { passive: true });
  addEventListener("keydown", tutupEsc);
  $("tugas").addEventListener("click", e => { const ob = e.target.closest(".orang-btn"); if (ob) { const l = ob.nextElementSibling; l.hidden = !l.hidden; ob.setAttribute("aria-expanded", String(!l.hidden)); return; } const b = e.target.closest(".baris-tugas"); if (b) { const r = b.nextElementSibling; r.hidden = !r.hidden; b.setAttribute("aria-expanded", String(!r.hidden)); } });
  $("tugas").addEventListener("keydown", e => { const b = e.target.closest(".baris-tugas"); if (b && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); b.click(); } });
  const buka = tr => { const r = tr.nextElementSibling; r.hidden = !r.hidden; tr.setAttribute("aria-expanded", String(!r.hidden)); };
  tb.addEventListener("click", e => { const tr = e.target.closest("tr.order"); if (tr) buka(tr); });
  tb.addEventListener("keydown", e => { const tr = e.target.closest("tr.order"); if (tr && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); buka(tr); } });
  const pilih = (grup, b) => grup.querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", String(x === b)));
  const pilihAkun = v => { akun = v; pilih($("siklus"), $("siklus").querySelector(`[data-akun="${v}"]`)); isiMinggu(); if (D.baris.length) hitung(); };
  $("siklus").addEventListener("click", e => { const b = e.target.closest("button[data-akun]"); if (!b) return; pilihAkun(b.dataset.akun === "gab" ? "gab" : +b.dataset.akun); });
  $("fPel").addEventListener("click", e => { const b = e.target.closest("button[data-pel]"); if (!b) return; pel = b.dataset.pel; pilih(b.parentElement, b); hitung(); });
  $("fKel").addEventListener("click", e => { const b = e.target.closest("button[data-kel]"); if (!b) return; kel = b.dataset.kel; batas = 100; pilih(b.parentElement, b); hitung(); });
  $("lagi").addEventListener("click", () => { batas = Infinity; hitung(); });
  sel.addEventListener("change", () => { batas = 100; hitung(); });
  cari.addEventListener("input", hitung);
  $("kotak").innerHTML = `<p class="redup">Memuat data…</p>`;
  pilihAkun(akun);
  return {
    data(d) { const awal = !D.baris.length; D = d; isiMinggu(); if (awal) sel.value = "0"; hitung(); },
    acuan(a) { for (const k of ["1", "2"]) if (a?.akun?.[k]?.usd_per_persen) ACUAN[k] = a.akun[k].usd_per_persen; aturBobot(); if (D.baris.length) hitung(); },
    akun(v) { if (v === "1" || v === "2") pilihAkun(+v); },
    galat(e) { if (!D.baris.length) $("kotak").innerHTML = `<p class="redup">Data gagal dimuat (${e}). Muat ulang halaman.</p>`; },
    lepas() { document.removeEventListener("scroll", sembunyiTip, true); document.removeEventListener("pointermove", gerak); tip.remove(); removeEventListener("keydown", tutupEsc); },
  };
}

onMounted(() => {
  api = pasang(akar.value)
  if (props.acuan) api.acuan(props.acuan)
  if (data.value) api.data(data.value)
})
onBeforeUnmount(() => api?.lepas())
watch(data, d => d && api?.data(d))
watch(galat, e => e && api?.galat(e.message || e))
watch(() => props.akun, v => api?.akun(v))
watch(() => props.acuan, a => a && api?.acuan(a))
</script>

<template>
  <div ref="akar" class="tw">
<section class="kartu">
    <div class="kartu-judul"><h2>Token per web &amp; lead <span class="redup" data-r="ketRentang" style="font-weight:400"></span></h2>
      <div class="saring">
        <div class="segmen" role="group" aria-label="Siklus reset" data-r="siklus"><button type="button" data-akun="1" aria-pressed="true">Claude 1 · Sel 10.00</button><button type="button" data-akun="2" aria-pressed="false">Claude 2 · Min 04.00</button><button type="button" data-akun="gab" aria-pressed="false">Gabungan</button></div>
        <select data-r="fMinggu" aria-label="Pilih minggu"></select>
      </div>
    </div>
    <div class="segmen" role="group" aria-label="Kelompok" data-r="fKel" style="margin-bottom:14px"><button type="button" data-kel="" aria-pressed="true">Semua</button><button type="button" data-kel="baru" aria-pressed="false">Order baru</button><button type="button" data-kel="lama" aria-pressed="false">Web lama</button><button type="button" data-kel="lead" aria-pressed="false">Lead belum deal</button></div>
    <div class="kotak3" data-r="kotak"></div>
    <p class="redup" style="margin-top:10px" data-r="ketKotak"></p>
    <div class="garis-pisah"></div>
    <h2 style="font-size:15px">Porsi per tahap <span class="redup" style="font-weight:400">· arahkan kursor ke warna untuk sumbernya</span></h2>
    <div class="porsi" data-r="porsi"></div>
    <div class="legend" data-r="legend"></div>
  </section>

  <section class="kartu" data-r="kartuTugas">
    <div class="kartu-judul"><h2>Belum terlacak: tugas apa saja</h2><span class="redup">kategori dibentuk ulang tiap minggu dari judul + isi sesi · klik baris untuk semua orang</span></div>
    <div class="segmen" role="group" aria-label="Pelaku" data-r="fPel" style="margin-bottom:10px"><button type="button" data-pel="" aria-pressed="true">Semua</button><button type="button" data-pel="manusia" aria-pressed="false">Manual manusia</button><button type="button" data-pel="bot" aria-pressed="false">Bot</button><button type="button" data-pel="otomasi" aria-pressed="false">Otomasi</button></div>
    <p class="redup" data-r="ketTugas" style="margin-bottom:10px"></p>
    <div class="baris-alur kepala-alur tugas"><span>Tugas</span><span class="k">Sesi<small class="jml" data-r="jmlSesi"></small></span><span class="k">% jatah<small class="jml" data-r="jmlJatah"></small></span><span>Porsi dari belum terlacak<small class="jml">100%</small></span><span>Dikerjakan oleh</span></div>
    <div data-r="tugas"></div>
  </section>

  <section class="kartu">
    <div class="kartu-judul"><h2>Per paket</h2><span class="redup">12 terbesar · % jatah</span></div>
    <div class="baris-alur kepala-alur"><span>Paket</span><span class="k">Web</span><span class="k">Total</span><span>Komposisi (rata² per web)</span><span class="k">Sebelum</span><span class="k">Sesudah</span><span class="k">Rata²</span></div>
    <div data-r="paket"></div>
  </section>

  <section class="kartu">
    <div class="kartu-judul"><h2>Per web &amp; lead</h2><span class="redup" data-r="ketTabel">klik baris untuk rincian</span></div>
    <div class="saring" style="margin-bottom:12px">
      <input data-r="fCari" placeholder="Cari web…" aria-label="Cari web">
    </div>
    <div class="tabel-wadah"><table><thead><tr><th>Web / lead</th><th>Kelompok</th><th>Paket</th><th>Deal</th><th class="k">Sebelum</th><th class="k">Sesudah</th><th class="k">Total</th><th>Komposisi</th><th></th></tr></thead><tbody data-r="order"></tbody></table></div>
    <button type="button" class="tombol-garis" data-r="lagi" hidden></button>
  </section>

  <section class="kartu">
    <div class="kartu-judul"><h2>Asal data</h2></div>
    <div class="alur">
      <div class="kol"><h3>Sebelum deal</h3>
        <div class="sumber"><b><span class="dot" style="background:var(--seri-3)"></span>Bot Konsep</b><small>percakapan grup "WA1 · 08…" per nomor WA · token sejak 1 Des</small></div>
        <div class="sumber"><b><span class="dot" style="background:var(--seri-6)"></span>Sesi manual sebelum deal</b><small>CS / PM / webmaster · judul sesi memuat nomor WA atau domain</small></div>
      </div>
      <div class="panah-alur" aria-hidden="true">→</div>
      <div class="kol"><h3>Penghubung (CRM)</h3>
        <div class="sumber kunci"><b>konsep_chat</b><small><code>nomor</code> · <code>hasil = deal</code> · <code>proyek_slug</code></small></div>
        <div class="sumber kunci"><b>tb_webhost</b><small>9 digit terakhir <code>wa</code>/<code>hp</code> → <code>nama_web</code>, paket</small></div>
        <div class="sumber kunci"><b>tb_cs_main_project</b><small>Pembuatan · <code>biaya</code> · <code>tgl_masuk</code> = garis deal</small></div>
      </div>
      <div class="panah-alur" aria-hidden="true">→</div>
      <div class="kol"><h3>Sesudah deal</h3>
        <div class="sumber"><b><span class="dot" style="background:var(--seri-2)"></span>Installer otomatis</b><small>per domain / project-xxx, sama dengan Token per Project</small></div>
        <div class="sumber"><b><span class="dot" style="background:var(--seri-1)"></span>Webmaster · <span class="dot" style="background:var(--seri-5)"></span>Revisi · <span class="dot" style="background:var(--seri-4)"></span>Support</b><small>sesi manual per divisi, judul memuat domain</small></div>
        <div class="sumber"><b><span class="dot" style="background:var(--silang)"></span>Lainnya</b><small>PM, CS sesudah deal, pengguna tanpa divisi</small></div>
      </div>
    </div>
  </section>

  <div>
    <section class="kartu"><div class="kartu-judul"><h2>Cara membaca</h2></div>
      <ul>
        <li>Sesi manual terhitung bila judulnya memuat domain web di CRM atau nomor WA klien/lead. Sesi analisis chat/lead juga dicari di isi sesinya (nomor, domain, slug preview, nama lead); yang tetap tak ketemu masuk baris "Lead &amp; CS umum".</li>
        <li>Satu nomor bisa punya beberapa web, dan satu project-xxx bisa dipakai beberapa web. Sementara dibagi rata.</li>
        <li>Installer Aplikasi Custom hanya tersambung lewat proyek_slug di konsep_chat. Project tanpa slug (±74% jatah sejak Sep) belum masuk web mana pun.</li>
        <li>Bot Konsep mencatat token sejak 1 Des. Puncak mingguan = angka Anthropic; sisa = puncak − yang terlacak (perkiraan, patokan median).</li>
      </ul></section>
    
  </div>

    <div data-r="tip" class="tw-tip" role="tooltip" hidden></div>
  </div>
</template>

<style>
.tw { display: grid; gap: 18px; min-width: 0; max-width: 100%; }
.tw > *, .tw .kartu { min-width: 0; }
.tw h2 { font-size: 15px; }
.tw .judul-sesi { color: var(--teks); overflow-wrap: anywhere; }
.tw .segmen{display:inline-flex;padding:4px;gap:2px;border:1px solid var(--garis);border-radius:12px;background:var(--panel)}
.tw .segmen button{border:0;background:transparent;padding:7px 14px;border-radius:9px;font-weight:600;font-size:13px;color:var(--teks-2);cursor:pointer}
.tw .segmen button[aria-pressed="true"]{background:var(--aksen);color:#fff}
.tw .kotak3{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.tw .kotak{border:1px solid var(--garis);border-radius:12px;padding:14px 16px;background:var(--panel);display:grid;gap:4px;align-content:start}
.tw .kotak span{font-size:13px;font-weight:600;color:var(--teks-2)}
.tw .kotak b{font-size:26px;font-weight:700;font-variant-numeric:tabular-nums}
.tw .kotak b small{font-size:15px;font-weight:500;color:var(--teks-2);margin-left:2px}
.tw .kotak em{font-style:normal;font-size:12.5px;color:var(--teks-3)}
.tw .porsi{display:flex;height:14px;border-radius:4px;overflow:hidden;gap:2px;margin:10px 0 10px}
.tw .porsi i{display:block;height:100%}
.tw .legend{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:13px;color:var(--teks-2)}
.tw .legend b{color:var(--teks);font-weight:700;margin-left:4px}
.tw .legend small{color:var(--teks-3);margin-left:4px}
.tw .porsi i, .tw .legend [data-seg]{cursor:help}
.tw .porsi i:hover, .tw .porsi i:focus-visible{filter:brightness(1.15)}
.tw .legend [data-seg]:hover{color:var(--teks-kuat)}
.tw .tombol-garis{margin-top:12px;min-height:38px;padding:0 14px;border-radius:var(--radius-kecil);border:1px solid var(--garis);background:transparent;color:var(--teks);font-weight:600;cursor:pointer}
.tw .tombol-garis:hover{border-color:var(--aksen-terang)}
.tw .porsi i.sisa{background:repeating-linear-gradient(135deg,var(--garis) 0 6px,transparent 6px 12px);border:1px solid var(--garis)}
.tw .dot.sisa, .tw-tip .dot.sisa{background:repeating-linear-gradient(135deg,var(--teks-3) 0 2px,transparent 2px 4px);border:1px solid var(--teks-3)}
.tw .lencana.baru{color:var(--aksen-terang);background:var(--aksen-lembut)}
.tw .lencana.lead{color:var(--waspada);background:var(--waspada-lembut, rgba(232,181,74,.14))}
.tw-tip[hidden]{display:none}
.tw-tip{position:fixed;z-index:20;max-width:340px;padding:12px 14px;border-radius:12px;background:var(--panel);border:1px solid var(--garis);box-shadow:0 10px 30px rgba(0,0,0,.35);font-size:12.5px;line-height:1.5;color:var(--teks-2);display:grid;gap:6px;pointer-events:none}
.tw-tip b{color:var(--teks);font-size:13.5px}
.tw-tip-tahap{color:var(--teks-3);font-variant-numeric:tabular-nums}
.tw-tip p{color:var(--teks)}
.tw-tip dl{margin:0;display:grid;grid-template-columns:auto 1fr;gap:4px 10px}
.tw-tip dt{color:var(--teks-3);font-weight:600}
.tw-tip dd{margin:0}
.tw .dot, .tw-tip .dot{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.tw .garis-pisah{border-top:1px solid var(--garis);margin:16px 0}
.tw .baris-alur{display:grid;grid-template-columns:minmax(150px,1.1fr) 70px 90px minmax(160px,3fr) 64px 64px 64px;gap:12px;align-items:center;padding:7px 4px;font-size:13.5px;font-variant-numeric:tabular-nums}
.tw .baris-alur.kepala-alur{font-size:12px;font-weight:600;color:var(--teks-3);border-bottom:1px solid var(--garis)}
.tw .baris-alur .k{text-align:right}
.tw .baris-alur .r{color:var(--teks-3)}
.tw .baris-alur.tugas{grid-template-columns:minmax(200px,1.6fr) 50px 70px minmax(120px,1.4fr) minmax(200px,2fr)}
.tw .baris-tugas{cursor:pointer;border-radius:8px}
.tw .baris-tugas:hover{background:var(--kartu-2)}
.tw .baris-tugas:focus-visible{outline:2px solid var(--aksen-terang);outline-offset:-2px}
.tw .orang{color:var(--teks-2);font-size:12.5px;white-space:normal}
.tw .orang b{color:var(--teks);font-weight:600}
.tw .rinci-tugas{padding:6px 4px 12px 4px;display:flex;flex-wrap:wrap;gap:6px}
.tw .rinci-tugas[hidden]{display:none}
.tw .orang-btn{padding:4px 10px;border-radius:999px;background:var(--kartu-2);font:inherit;font-size:12.5px;color:var(--teks-2);border:1px solid transparent;cursor:pointer}
.tw .orang-btn:hover, .tw .orang-btn[aria-expanded=true]{border-color:var(--aksen-terang)}
.tw .orang-btn b{color:var(--teks);font-weight:600;margin-left:4px}
.tw .orang-btn small{margin-left:6px;color:var(--teks-3)}
.tw .sesi-orang{flex-basis:100%;list-style:none;margin:2px 0 8px;padding:6px 10px;border-left:2px solid var(--aksen-terang);max-height:320px;overflow:auto}
.tw .sesi-orang[hidden]{display:none}
.tw .sesi-orang li{display:grid;grid-template-columns:1fr auto auto;gap:4px 12px;padding:5px 0;border-bottom:1px solid var(--garis);font-size:12.5px;align-items:baseline}
.tw .sesi-orang a{color:var(--teks);text-decoration:none;overflow-wrap:anywhere}
.tw .sesi-orang a:hover{text-decoration:underline}
.tw .sesi-orang span{color:var(--teks-3);white-space:nowrap}
.tw .sesi-orang b{font-weight:600;text-align:right}
@media (max-width:640px){.tw .sesi-orang li{grid-template-columns:1fr auto}.tw .sesi-orang span{grid-column:1}}
.tw .lbl-bot{display:inline-block;padding:0 6px;border-radius:6px;background:var(--kartu-2);border:1px solid var(--garis, rgba(127,127,127,.3));font-weight:600}
.tw .ket-kat{display:block;font-size:12px;color:var(--teks-2);margin-top:2px;line-height:1.35;font-weight:400}
.tw .bar-tugas{height:10px;border-radius:3px;background:var(--seri-1)}
@media (max-width:640px){.tw .baris-alur.tugas{grid-template-columns:1fr 64px}.tw .baris-alur.tugas>:nth-child(2), .tw .baris-alur.tugas>:nth-child(4){display:none}.tw .baris-alur.tugas .orang{grid-column:1/-1}}
.tw .bar{display:flex;height:12px;border-radius:3px;overflow:hidden}
.tw .bar i{display:block;height:100%}
.tw .saring{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.tw select, .tw input{min-height:42px;padding:9px 12px;border-radius:var(--radius-kecil);border:1px solid var(--garis);background:var(--panel);color:var(--teks);font:inherit}
.tw input{flex:1;min-width:180px}
.tw .tabel-wadah{overflow-x:auto}
.tw table{width:100%;border-collapse:collapse;font-size:13.5px;font-variant-numeric:tabular-nums}
.tw th{text-align:left;font-size:12px;font-weight:600;color:var(--teks-3);padding:8px 10px;border-bottom:1px solid var(--garis);white-space:nowrap}
.tw td{padding:11px 10px;border-bottom:1px solid var(--garis);vertical-align:middle;white-space:nowrap}
.tw .k{text-align:right}
.tw td small{display:block;color:var(--teks-3);font-size:12px}
.tw .lencana{display:inline-block;padding:1px 8px;border-radius:6px;font-size:11px;font-weight:700;color:var(--teks-2);background:var(--kartu-2)}
.tw tr.order{cursor:pointer}
.tw tr.order:hover td{background:var(--kartu-2)}
.tw tr.order:focus-visible td{outline:2px solid var(--aksen-terang);outline-offset:-2px}
.tw tr.order td:last-child{color:var(--teks-3)}
.tw .rinci td{background:var(--panel);white-space:normal}
.tw .rinci-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:6px 20px}
.tw .rinci-grid div{display:flex;justify-content:space-between;gap:8px;padding:3px 0;border-bottom:1px dashed var(--garis);font-size:13px;color:var(--teks-2)}
.tw .rinci-grid b{color:var(--teks)}
.tw .alur{display:grid;grid-template-columns:1fr auto 1.1fr auto 1fr;gap:12px}
.tw .alur .kol{display:grid;gap:8px;align-content:start;min-width:0}
.tw .alur h3{font-size:12px;font-weight:600;color:var(--teks-3);text-transform:uppercase;letter-spacing:.04em}
.tw .sumber{border:1px solid var(--garis);border-radius:12px;padding:10px 12px;background:var(--panel);display:grid;gap:2px;font-size:13.5px}
.tw .sumber small{color:var(--teks-3);font-size:12px}
.tw .sumber code{font-family:ui-monospace,"SF Mono",Menlo,monospace;font-size:11.5px;color:var(--teks-2)}
.tw .sumber.kunci{border-color:var(--aksen);background:var(--aksen-lembut)}
.tw .panah-alur{align-self:center;color:var(--teks-3);font-size:18px}
.tw .dua{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.tw ul, .tw ol{margin:0;padding-left:1.2em;display:grid;gap:6px;color:var(--teks-2);font-size:13.5px}
@media (max-width:1100px){.tw .kotak3{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:900px){.tw .alur, .tw .dua{grid-template-columns:1fr}.tw .panah-alur{transform:rotate(90deg);justify-self:center}}
@media (max-width:640px){.tw .baris-alur{grid-template-columns:1fr 64px;row-gap:4px}.tw .baris-alur>:nth-child(2), .tw .baris-alur>:nth-child(3), .tw .baris-alur>:nth-child(5), .tw .baris-alur>:nth-child(6){display:none}.tw .baris-alur .bar{grid-column:1/-1}.tw .kotak3{grid-template-columns:1fr}}
.tw .jml{display:block;font-size:13px;font-weight:700;color:var(--teks);margin-top:2px}
</style>
