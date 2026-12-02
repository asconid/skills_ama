# Panduan Teknis & Arsitektur Algoritma `ama-JTmade` (v1.2.0)

Dokumen referensi teknis untuk pencacahan barang grosir ke satuan ritel (`_CCH`) dan pembangkitan transaksi penjualan eceran digunggung (`JT02`) pada ekosistem database SIAP / `db_PPN`.

## Daftar Isi
1. [Struktur Baku Kolom Sheet `trx_DTL`](#1-struktur-baku-kolom-sheet-trx_dtl)
2. [Metodologi Pencacahan Kemasan Besar ke `_CCH`](#2-metodologi-pencacahan-kemasan-besar-ke-_cch)
3. [Matematika Harga Harian, Pembulatan PPN, & MITM Akhir Tahun](#3-matematika-harga-harian-pembulatan-ppn--mitm-akhir-tahun)
4. [Skema Konfigurasi JSON (`config_jt02.json`)](#4-skema-konfigurasi-json-config_jt02json)
5. [Katalog Anomali Lapangan & Cara Penanganannya](#5-katalog-anomali-lapangan--cara-penanganannya)

---

## 1. Struktur Baku Kolom Sheet `trx_DTL`

Pada buku kerja `db_PPN` standar KJA/SIAP, sheet `trx_DTL` memiliki urutan kolom (1-indexed) sebagai berikut:

| Kolom | Indeks | Header Standar | Pengisian `JT00` (Stok Awal) | Pengisian `JT01` (Pembelian) | Pengisian `JT02` (Penjualan Ritel) |
| :---: | :---: | :--- | :--- | :--- | :--- |
| `A` | 1 | `LOKASI` | `00_<TAHUN>` (misal `00_2023`) | Nama lokasi/gudang/cabang | Diambil dari batch FIFO asal barang (`00_<TAHUN>` / gudang) |
| `B` | 2 | `ID_TRANS_RKP` | Kode saldo awal | Nomor Faktur / Bukti Beli | Serial urut harian: `<PREFIX><SERIAL_EXCEL>001<05d>` |
| `C` | 3 | `TGL` | `YYYY-01-01` | Tanggal Faktur Masukan | Tanggal hari kerja transaksi |
| `D` | 4 | `KD_JNS` | `JT00` | `JT01` | `JT02` |
| `E` | 5 | `SATUAN` | Satuan ritel (`PCS`, dll.) | Satuan setelah konversi `_CCH` | Mengikuti satuan stok barang |
| `F` | 6 | `STATUS BARANG` | `BKP` / `NON BKP` | `BKP` / `NON BKP` | `BKP` |
| `G` | 7 | `OF` | `-` / kosong | `OM` (Objek Masukan) | `OP-DGG` (Objek Pajak Digunggung) |
| `H` | 8 | `KODE_BARANG` | Kode barang (atau `*_CCH`) | Kode barang (atau `*_CCH`) | Kode barang sesuai `masBRG` / stok |
| `I` | 9 | `NAMA_BARANG` | Nama barang eceran | Nama barang eceran | Nama barang sesuai `masBRG` / stok |
| `J` | 10 | `Harga Satuan (exclude PPN)` | HPP awal per unit | `Harga_Beli / Pengali_Cacah` | Harga jual harian `J > HPP_Avg` |
| `K` | 11 | `JML_BRG` | Kuantitas stok awal | `Qty_Beli × Pengali_Cacah` | Kuantitas terjual pada struk |
| `L` | 12 | `TOTAL_EXPPN` | `=J*K` | Nilai `TOTAL_EXPPN` asli faktur | `J * K` |
| `M` | 13 | `DISKON/ POTONGAN HARGA` | `0` | Diskon asli faktur | `0` |
| `N` | 14 | `DPP` | `=L-M` | Nilai `DPP` asli faktur | `L - M` (`= J * K`) |
| `O` | 15 | `PPN` | `0` | Nilai `PPN` asli faktur | `xl_round(Tarif_PPN * DPP)` |
| `P` | 16 | `TARIF PPN_BM` | `0` | `0` | `0` |
| `Q` | 17 | `PPN_BM (Rp)` | `0` | `0` | `0` |
| `R` | 18 | `TOTAL TAGIHAN` | `=N+O+P+Q` | `DPP + PPN` asli faktur | `DPP + PPN` (kelipatan `100` utk reguler) |
| `S` | 19 | `FP DIGANTI` / Mitra | `-` | Nomor FP diganti / kosong | `"UMUM"` |
| `T` | 20 | Kota Pelanggan *(opsional)* | - | - | Nama kota klien (misal `"BENGKULU"`) |
| `U` | 21 | NPWP Pelanggan *(opsional)* | - | - | `"00.000.000.0-000.000"` |

---

## 2. Metodologi Pencacahan Kemasan Besar ke `_CCH`

### 2.1 Kapan Barang Harus Dicacah (`_CCH`)?
1. **Berdasarkan Sheet Panduan / Tahun Sebelumnya**: Apabila kode barang dasar (`<KODE>`) pada tahun sebelumnya atau sheet panduan stok telah memiliki padanan `<KODE>_CCH`, maka seluruh pembelian `JT01` atas `<KODE>` tersebut wajib dikonversi mengikuti nama barang, satuan eceran, dan pengali cacahnya.
2. **Barang Baru Tahun Berjalan (Belum Ada di Stok Awal)**: Evaluasi barang baru di `JT01` apabila memenuhi kriteria:
   - Deskripsi memuat indikator kemasan grosir: `@2 X 5 KG`, `DUS`, `BAL`, `KARUNG`, `IKAT`, `ISI 24`, `ISI 12 X 20`, `KARTON`, `PAIL 20 KG`, dsb.
   - Harga beli per kemasan terlalu tinggi untuk transaksi ritel langsung padahal secara substansi dijual eceran per bungkus/botol/kg/pcs.
3. **Uji Kewajaran Fisik Pengali Kemasan (*Packaging Sanity Check*)**:
   - Selalu periksa kewajaran isi kemasan bertingkat! Contoh nyata: botol pasta 30 ml dalam 1 dus umumnya terdiri atas `12 kotak × 20 botol = 240 botol` (bukan angka ganjil seperti `75x`), kecuali dibuktikan spesifik oleh faktur rincian supplier.
   - Apabila kuantitas beli dan kuantitas jual di laporan stok sudah sama-sama dalam satuan eceran, barang tersebut **tidak perlu dicacah lagi** (`Pengali = 1x`).

### 2.2 Rumus Invariansi Nilai Faktur Masukan
Saat mengubah baris `JT01` menjadi `_CCH`:
- `KODE_BARANG` → `<KODE>_CCH`
- `JML_BRG` → `JML_BRG_Lama * Pengali`
- `Harga Satuan` → `Harga_Lama / Pengali`
- Pertahankan nilai `TOTAL_EXPPN`, `DISKON`, `DPP`, dan `PPN` asli faktur masukan agar rekonsiliasi Lampiran B2 SPT Masa PPN tidak bergeser satu Rupiah pun!

---

## 3. Matematika Harga Harian, Pembulatan PPN, & MITM Akhir Tahun

### 3.1 Pembulatan Identik Excel (`xl_round`)
Python `round()` menggunakan *round-half-to-even* (banker's rounding), sedangkan Microsoft Excel `ROUND(x, 0)` menggunakan *round-half-away-from-zero*. Selalu gunakan fungsi ini:
```python
import math
def xl_round(val: float) -> int:
    return int(math.floor(val + 0.5)) if val >= 0 else -int(math.floor(-val + 0.5))
```

### 3.2 Pencarian Harga Satuan agar `(DPP + PPN) % 100 == 0`
- Untuk barang dengan `HPP >= Rp 4.000`:
  Misalkan target tagihan inklusif per unit adalah `100 * u` Rupiah (`u` bilangan bulat positif). Maka kandidat harga eksklusif PPN adalah:
  `cand_j = xl_round(100.0 * u / (1.0 + ppn_rate))`
  Lalu saring kuantitas `k` (`1 <= k <= max_k`) yang memenuhi `(cand_j * k + xl_round(ppn_rate * cand_j * k)) % 100 == 0` serta total struk `<= Rp 490.000`.
- Untuk barang murah (`HPP < Rp 4.000`):
  Gunakan kelipatan kuantitas bundel eceran wajar (`step = 50` jika `HPP < 350`, `step = 10` jika `HPP < 1.500`, `step = 5` jika `HPP < 4.000`) dan cari `cand_j > HPP` sehingga untuk `k = m * step` berlaku `(cand_j * k + xl_round(ppn_rate * cand_j * k)) % 100 == 0`.
- **Kendali Drift PPN Bulanan (`ppn_bias`)**:
  Karena SPT Masa PPN dapat memiliki selisih pembulatan kumulatif `target_drift = PPN_SPT - ppn_rate * DPP_SPT`, pantau `cur_drift = m_ppn_done - ppn_rate * m_dpp_done`. Jika `cur_drift` tertinggal dari proporsi target, beri bonus skor (`ppn_bias = +1`) pada kandidat harga `cand_j` yang membulatkan PPN ke atas (`xl_round(ppn_rate * cand_j) > ppn_rate * cand_j`), dan sebaliknya (`ppn_bias = -1`). Dengan demikian, selisih PPN pada Invoice Penutup akhir bulan menjadi sangat kecil (sering kali `0` s.d. beberapa Rupiah saja).

### 3.3 Metode Perpetual Moving Average + Antrean Lokasi FIFO
- Setiap kali stok masuk (`JT00` di `1 Januari` atau `JT01` di tanggal `d` sebelum penjualan hari `d`):
  `qty_saldo += q_masuk`
  `nilai_saldo += dpp_masuk`
  `batches.append([lokasi, q_masuk])`
- Setiap kali stok keluar (`JT02` sebanyak `q_keluar`):
  `hpp_unit_saat_ini = nilai_saldo / qty_saldo`
  `nilai_saldo -= q_keluar * hpp_unit_saat_ini` (jika `q_keluar == qty_saldo`, nolkan `nilai_saldo = 0.0` untuk mencegah residu floating point).
  Secara paralel, kurangi kuantitas dari depan antrean `batches` (FIFO). Selama masih ada sisa `JT00` (`lokasi` berawalan `00_`), batasi `max_q_batch = jt00_qty` agar satu baris `JT02` tidak mencampur lokasi `00_<TAHUN>` dengan lokasi pembelian tahun berjalan.

### 3.4 Penguncian Eksak Akhir Tahun: *Decoupled Two-Step Exact Closure (MITM)*
Pada hari kerja terakhir bulan Desember, kita memiliki **3 persamaan simultan yang wajib tepat serentak**:
1. Sisa `DPP` Desember = `rem_dpp` (tepat hingga `Rp 1`)
2. Sisa `PPN` Desember = `rem_ppn` (tepat hingga `Rp 1`)
3. Sisa `HPP` Desember = `rem_hpp = Total_Nilai_Stok_Saat_Ini - Target_Persediaan_Akhir_SPT_Badan` (tepat hingga `< Rp 0,20`)

**Solusi 3 Langkah Terpisah (*Decoupled*):**
1. **Reservasi 7 Item MITM**: Pilih 1 *anchor item* (`HPP ~ Rp 20.000–35.000`, `Qty = 1`) dan 6 item dengan HPP bernilai pecahan desimal bervariasi serta stok cukup. Jual item-item *non-reservasi* secara normal pada hari terakhir hingga sisa HPP (`gap_hpp`) tersisa sekitar `Rp 210.000 – Rp 350.000` (tanpa mengunci harga jual `J` terlebih dahulu).
2. **Meet-in-the-Middle (MITM) untuk HPP**: Bagi 6 item pecahan menjadi Grup A (3 item) dan Grup B (3 item). Enumerasi kombinasi `sum(q_i * hpp_i)` pada Grup A dan Grup B, urutkan Grup A, lalu lakukan *binary search* (`bisect_left`) untuk menemukan kombinasi `(q_1..q_6)` ditambah `(anchor_k, 1)` yang jumlah HPP-nya menyamai `gap_hpp` dengan galat `< Rp 0,05`!
3. **Kalibrasi Harga `J` Harian & 1 Invoice Penutup**: Sesuaikan harga jual harian `J` pada item-item normal hari terakhir (tetap menjaga `(DPP+PPN)%100 == 0`, `J > HPP`, dan struk `100rb–500rb`) agar sisa `DPP` yang tersisa untuk paket MITM bernilai sekitar `1,06 × mitm_hpp`. Terakhir, masukkan seluruh item MITM ke dalam **1 Invoice Penutup**, tetapkan `j_anchor = final_dpp_need - sum(q_i * j_i)`, dan sesuaikan selisih pembulatan PPN pada baris terakhir. Hasilnya: **DPP error = 0, PPN error = 0, dan Persediaan Akhir error = 0!**

---

## 4. Skema Konfigurasi JSON (`config_jt02.json`)

Skrip [jt02_retail_generator.py](../scripts/jt02_retail_generator.py) menerima berkas konfigurasi JSON dengan struktur berikut:

```json
{
  "workbook_path": "D:/path/to/db_PPN_Klien_2023.xlsx",
  "company_name": "PT CONTOH NIAGA RITEL",
  "company_npwp": "00.000.000.0-000.000",
  "invoice_prefix": "CNR",
  "customer_city": "BENGKULU",
  "tax_year": 2023,
  "ppn_rate": 0.11,
  "seed": 20230817,
  "source_sheet": "trx_DTL",
  "remove_temp_edit_sheet": true,
  "target_ending_stock": 2480695756.0,
  "jt00_clear_by_month": 5,
  "special_holidays": [
    "2023-01-01",
    "2023-04-22",
    "2023-04-23",
    "2023-06-29"
  ],
  "excluded_codes": [
    "UMP-TPP-01"
  ],
  "unit_alignments": {
    "FSM-GMB-02": { "min_price_trigger": 10000, "multiplier": 2000, "new_unit": "PCS" }
  },
  "spt_targets": {
    "1":  { "dpp": 2183828181, "ppn": 240221100, "doc": "012023_SPT_PPN.pdf", "status": "Normal (0)", "note": "Sesuai SPT PPN" },
    "2":  { "dpp": 2359329626, "ppn": 259526278, "doc": "022023_SPT_PPN.pdf", "status": "Pembetulan 1", "note": "Sesuai SPT PPN" },
    "3":  { "dpp": 2097302837, "ppn": 230703318, "doc": "032023_SPT_PPN.pdf", "status": "Pembetulan 1", "note": "Sesuai SPT PPN" },
    "4":  { "dpp": 1201272544, "ppn": 132139972, "doc": "042023_SPT_PPN.pdf", "status": "Pembetulan 1", "note": "Sesuai SPT PPN" },
    "5":  { "dpp": 1155001348, "ppn": 127050146, "doc": "052023_SPT_PPN.pdf", "status": "Pembetulan 1", "note": "Sesuai SPT PPN" },
    "6":  { "dpp": 1918539809, "ppn": 211039379, "doc": "062023_SPT_PPN.pdf", "status": "Pembetulan 2", "note": "Sesuai SPT PPN" },
    "7":  { "dpp": 2491539281, "ppn": 274069321, "doc": "072023_SPT_PPN.pdf", "status": "Pembetulan 1", "note": "Sesuai SPT PPN" },
    "8":  { "dpp": 2149276036, "ppn": 236420364, "doc": "082023_SPT_PPN.pdf", "status": "Normal (0)", "note": "Sesuai SPT PPN" },
    "9":  { "dpp": 1892517418, "ppn": 208176916, "doc": "092023_SPT_PPN.pdf", "status": "Normal (0)", "note": "Sesuai SPT PPN" },
    "10": { "dpp": 2625789500, "ppn": 288836847, "doc": "102023_SPT_PPN.pdf", "status": "Normal (0)", "note": "Sesuai SPT PPN" },
    "11": { "dpp": 2165727280, "ppn": 238230001, "doc": "112023_SPT_PPN.pdf", "status": "Normal (0)", "note": "Sesuai SPT PPN" },
    "12": { "dpp": 2211658055, "ppn": 243282414, "doc": "122023_SPT_PPN.pdf", "status": "Normal (0)", "note": "Sesuai SPT PPN" }
  },
  "audit_notes": [
    "Seluruh Stok Awal (JT00) telah habis terjual dalam Semester I (< 6 bulan).",
    "Nilai Persediaan Akhir metode Perpetual Moving Average sinkron 100% dengan SPT Tahunan PPh Badan."
  ]
}
```

---

## 5. Katalog Anomali Lapangan & Cara Penanganannya

1. **Angka Stok Akhir Kertas Kerja Berbeda dari SPT Tahunan PPh Badan**:
   - *Penyebab*: Kertas kerja evaluasi stok awal sering memakai rumus `=MAX(0, Stok_Awal + Beli - Jual)` untuk meredam baris minus sementara sebelum barang dicacah (`_CCH`), sehingga menghasilkan total stok akhir semu yang lebih tinggi dari angka sebenarnya.
   - *Solusi*: **Selalu kunci `target_ending_stock` ke angka Persediaan Akhir pada Neraca / Laba Rugi SPT Tahunan PPh Badan yang telah dilaporkan ke DJP!**
2. **Rumus `DPP` pada Baris `JT00` Tertimpa Angka Statis Lama**:
   - *Penyebab*: Operator sebelumnya mengetik angka manual di kolom `N` (`DPP`) saat mengubah kuantitas `K` atau harga `J`.
   - *Solusi*: Audit `abs(DPP - (Harga * Qty - Diskon)) > 1` pada seluruh baris `JT00`, lalu pulihkan rumus `=L{row}-M{row}` dan cocokkan total `JT00` terhadap Stok Akhir tahun sebelumnya.
3. **Salah Nama / Duplikasi File PDF BPE SPT Masa PPN**:
   - *Penyebab*: Saat pengarsipan BPE SPT Masa, file `082023.pdf` ternyata berisi Masa `09-2023` atau dua file berisi masa yang sama.
   - *Solusi*: Ekstrak teks/halaman PDF seluruh masa, cocokkan masa pajak yang tertulis di dalam dokumen dengan `REKAP_SPTPPN` dan Laporan Keuangan, serta catat temuan tersebut secara transparan pada bagian C sheet `PERBANDINGAN_SPT_JT02`.
4. **Pembungkus `ArrayFormula` OpenPyXL Merusak Evaluasi `SUMIFS`**:
   - *Penyebab*: Sheet `REKAP_SPTPPN` dari Excel versi lama kadang dibaca oleh `openpyxl` sebagai objek `ArrayFormula`, yang bila disimpan ulang dapat menampilkan `#VALUE!` atau `0`.
   - *Solusi*: Konversi setiap sel bertipe `ArrayFormula` (`hasattr(val, "text")`) menjadi string formula biasa (`cell.value = val.text`) sebelum menyimpan workbook.
