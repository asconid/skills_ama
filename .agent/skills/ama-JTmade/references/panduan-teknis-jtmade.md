# Panduan Teknis & Arsitektur Algoritma `ama-JTmade` (v1.3.0)

Dokumen referensi teknis untuk pencacahan barang grosir ke satuan ritel (`_CCH`), pembangkitan transaksi penjualan eceran digunggung (`JT02`), pengendalian kurva kewajaran GPM & HPP Satuan Bulat (*Periodic Weighted Average*), serta pencetakan super-cepat (*Direct OOXML Streaming*) paket dokumen pemeriksaan pajak pada ekosistem database SIAP / `db_PPN`.

## Daftar Isi
1. [Struktur Baku Kolom Sheet `trx_DTL`](#1-struktur-baku-kolom-sheet-trx_dtl)
2. [Metodologi Pencacahan `_CCH`, Pemecahan Faktur Gelondongan & HPP Awal Bulat](#2-metodologi-pencacahan-_cch-pemecahan-faktur-gelondongan--hpp-awal-bulat)
3. [Matematika Harga Harian, Periodic HPP Bulat, Kurva GPM `3%–9%` & MITM Akhir Tahun](#3-matematika-harga-harian-periodic-hpp-bulat-kurva-gpm-39--mitm-akhir-tahun)
4. [Arsitektur Direct OOXML Streaming: Paket Dokumen Pemeriksaan (`DataJual` & `LapINV`)](#4-arsitektur-direct-ooxml-streaming-paket-dokumen-pemeriksaan-datajual--lapinv)
5. [Skema Konfigurasi JSON (`config_jt02.json`)](#5-skema-konfigurasi-json-config_jt02json)
6. [Katalog Anomali Lapangan & Cara Penanganannya](#6-katalog-anomali-lapangan--cara-penanganannya)

---

## 1. Struktur Baku Kolom Sheet `trx_DTL`

Pada buku kerja `db_PPN` standar KJA/SIAP, sheet `trx_DTL` memiliki urutan kolom (1-indexed) sebagai berikut:

| Kolom | Indeks | Header Standar | Pengisian `JT00` (Stok Awal) | Pengisian `JT01` (Pembelian) | Pengisian `JT02` (Penjualan Ritel) |
| :---: | :---: | :--- | :--- | :--- | :--- |
| `A` | 1 | `LOKASI` | `00_<TAHUN>` (misal `00_2023`) | Nama lokasi/gudang/cabang | Diambil dari batch FIFO asal barang (`00_<TAHUN>` / gudang) |
| `B` | 2 | `ID_TRANS_RKP` | Kode saldo awal | Nomor Faktur / Bukti Beli | Serial urut harian: `<PREFIX><SERIAL_EXCEL>001<05d>` |
| `C` | 3 | `TGL` | `YYYY-01-01` | Tanggal Faktur Masukan | Tanggal hari kerja transaksi |
| `D` | 4 | `KD_JNS` | `JT00` | `JT01` | `JT02` |
| `E` | 5 | `SATUAN` | Satuan ritel (`PCS`, `PAK`, dll.) | Satuan setelah konversi `_CCH` | Mengikuti satuan stok barang |
| `F` | 6 | `STATUS BARANG` | `BKP` / `NON BKP` | `BKP` / `NON BKP` | `BKP` |
| `G` | 7 | `OF` | `OS` / `-` | `FM` / `OM` | `OP-DGG` (Objek Pajak Digunggung) |
| `H` | 8 | `KODE_BARANG` | Kode barang (atau `*_CCH`) | Kode barang (atau `*_CCH`) | Kode barang sesuai `masBRG` / stok |
| `I` | 9 | `NAMA_BARANG` | Nama barang eceran | Nama barang eceran | Nama barang sesuai `masBRG` / stok |
| `J` | 10 | `Harga Satuan (exclude PPN)` | HPP awal per unit (**bulat**) | `Harga_Beli / Pengali_Cacah` | Harga jual harian `J > max(HPP_Mov, H_bulat, H_exact)` |
| `K` | 11 | `JML_BRG` | Kuantitas stok awal | `Qty_Beli × Pengali_Cacah` | Kuantitas terjual pada struk |
| `L` | 12 | `TOTAL_EXPPN` | `J * K` | Nilai `TOTAL_EXPPN` asli faktur | `J * K` |
| `M` | 13 | `DISKON/ POTONGAN HARGA` | `0` | Diskon asli faktur | `0` |
| `N` | 14 | `DPP` | `L - M` | Nilai `DPP` asli faktur | `L - M` (`= J * K`) |
| `O` | 15 | `PPN` | `0` | Nilai `PPN` asli faktur | `xl_round(Tarif_PPN * DPP)` |
| `P` | 16 | `TARIF PPN_BM` | `0` | `0` | `0` |
| `Q` | 17 | `PPN_BM (Rp)` | `0` | `0` | `0` |
| `R` | 18 | `TOTAL TAGIHAN` | `N + O + Q` | `DPP + PPN` asli faktur | `DPP + PPN` (kelipatan `100` utk reguler) |
| `S` | 19 | `FP DIGANTI` / Mitra | `-` | Nomor FP diganti / kosong | `"UMUM"` |
| `T` | 20 | Kota Pelanggan *(opsional)* | - | - | Nama kota klien (misal `"BENGKULU"`) |
| `U` | 21 | NPWP Pelanggan *(opsional)* | - | - | `"00.000.000.0-000.000"` |

---

## 2. Metodologi Pencacahan `_CCH`, Pemecahan Faktur Gelondongan & HPP Awal Bulat

### 2.1 Kapan Barang Harus Dicacah (`_CCH`)?
1. **Berdasarkan Sheet Panduan / Tahun Sebelumnya**: Apabila kode barang dasar (`<KODE>`) pada tahun sebelumnya atau sheet panduan stok telah memiliki padanan `<KODE>_CCH`, maka seluruh pembelian `JT01` atas `<KODE>` tersebut wajib dikonversi mengikuti nama barang, satuan eceran, dan pengali cacahnya.
2. **Barang Baru Tahun Berjalan**: Evaluasi barang baru di `JT01` apabila deskripsi memuat indikator kemasan grosir (`@2 X 5 KG`, `DUS`, `BAL`, `KARUNG`, `IKAT`, `@1000PCS`, `@4000PCS`, `KARTON`, dsb.) atau harga per kemasannya terlalu tinggi untuk ritel langsung.
3. **Deteksi & Pemecahan Faktur Pembelian Gelondongan (*Unitemized Invoices*)**:
   - Apabila ditemukan baris `JT01` berupa 1 baris gabungan belum dirinci (misal `Qty = 1`, kode sementara seperti `UMP-TPP-01`, nilai puluhan/ratusan juta), **wajib sampaikan secara proaktif kepada pengguna** dan minta lampiran rincian faktur aslinya.
   - Pecah baris tersebut menjadi baris-baris item riil di `trx_DTL` dengan total `DPP` dan `PPN` yang sama persis sampai Rupiah terakhir, daftarkan kode-kode baru ke `masBRG` (dan hapus kode sementara dari `masBRG`), serta terapkan konversi `_CCH` (misal dari `DUS @4000PCS` ke `PAK @100PCS`, pengali `40x`) untuk item kemasan besar di dalamnya.

### 2.2 Normalisasi HPP Awal Satuan Bulat pada `JT00` (*Zero-Decimal Opening Stock*)
Apabila daftar stok awal resmi klien menggunakan harga satuan bulat namun terdapat beberapa baris `JT00` hasil pembagian `_CCH` yang memiliki angka desimal (misal `Rp 1.216,20` atau `Rp 10.045,05`):
- Bulatkan `Harga Satuan` baris-baris tersebut ke bilangan bulat sedemikian rupa sehingga selisih kombinasi linear `sum(Qty_i * (Harga_Bulat_i - Harga_Lama_i))` bernilai `0` (jika `GCD` dari kuantitas baris-baris desimal > 1, kompensasikan sisa selisih `Rp 1`–`Rp 5` pada 1 baris `JT00` yang memiliki `Qty = 1`).
- Dengan demikian: **100% baris `JT00` memiliki Harga Satuan bulat**, **Total Unit `JT00` tetap identik**, dan **Total Nilai `DPP` `JT00` tetap identik `Rp 0` selisihnya** terhadap Neraca akhir tahun sebelumnya.

---

## 3. Matematika Harga Harian, Periodic HPP Bulat, Kurva GPM `3%–9%` & MITM Akhir Tahun

### 3.1 Pembulatan Identik Excel (`xl_round`)
```python
import math
def xl_round(val: float) -> int:
    return int(math.floor(val + 0.5)) if val >= 0 else -int(math.floor(-val + 0.5))
```

### 3.2 Dua Mode Penilaian Persediaan Average yang Didukung Penuh
1. **Mode Periodic Weighted Average HPP Satuan Bulat (Rekomendasi Utama Ritel & Sinkron VBA SIAP vADO)**:
   - Rumus HPP per unit tahunan:
     `H_bulat = xl_round((DPP_JT00 + DPP_JT01) / (Unit_JT00 + Unit_JT01))`
   - Nilai Persediaan Akhir per item:
     `Nilai_Akhir_i = Unit_Akhir_i * H_bulat_i`
   - **Keunggulan Akuntansi & Audit**: Karena `H_bulat` bernilai bulat Rupiah penuh dan konsisten antara saldo akhir bulan ke-$m$ dengan saldo awal bulan ke-$(m+1)$ (ketika tidak ada pembelian baru yang mengubah rata-rata kumulatif atau ketika dihitung secara kumulatif s.d. Desember), total Persediaan Akhir per 31 Desember **100% identik sampai Rupiah terakhir** baik ditarik menggunakan mode laporan stok `TAHUNAN` maupun mode `BULANAN` Januari–Desember!
   - **Triple Anti-Loss-Sale**: Setiap transaksi penjualan harian wajib memenuhi `Harga_Jual > max(HPP_Moving_Hari_Itu, H_bulat, H_exact)`.
2. **Mode Perpetual Moving Average**:
   - Setiap stok masuk menambah `qty_saldo` dan `nilai_saldo`, dan setiap penjualan mengurangi `nilai_saldo` sebesar `q_keluar * (nilai_saldo / qty_saldo)`.

### 3.3 Pengendalian Kurva Lonceng Kewajaran Margin per Barang (`3,0% – 9,0%`) & Barang Receh `< Rp 100`
Pemeriksa pajak tidak hanya melihat rata-rata GPM total di Laporan Laba Rugi (misal `5,15%`), tetapi juga menguji kewajaran margin kotor per item barang pada Laporan Stok (`SE-65/PJ/2013`):
1. **Cegah Margin Tipis `0% – 2%`**: Tetapkan *floor* target margin per item minimal `>= 3,2%` dan *ceiling* reguler `<= 8,5%` sehingga >99% nilai omzet dan jumlah item barang terkumpul rapat pada kurva lonceng **`3,2% – 8,3%`**.
2. **Aturan Harga Pecahan Ritel Minimal untuk Barang Receh (`HPP < Rp 100/pcs`)**:
   - Untuk item stok bersatuan `PCS` yang HPP-nya di bawah `Rp 100` (misal sendok plastik/garpu kecil sisa stok awal bermodal `Rp 44/pcs` atau `Rp 83/pcs`), **jangan menurunkan harga jual ke bawah `Rp 100`**.
   - Pertahankan harga jual satuan eceran minimal **`>= Rp 100`** (misal `Rp 104–115/pcs`, dijual dalam kelipatan bundel `50` atau `100 pcs` agar `(DPP + PPN) % 100 == 0`).
   - Dokumentasikan pada catatan audit bahwa 1–2 item receh `< Rp 100/pcs` serta item yang menerima **barang bonus resmi `DPP = Rp 0` dari Faktur Pajak Masukan supplier** adalah satu-satunya pengecualian alami yang bermargin di atas `9%`.
3. **Format Tampilan `MARGIN %` Barang Belum Terjual (`Penjualan = 0`)**:
   - Gunakan rumus `=IF(M{r}=0,"-",(M{r}-L{r})/M{r})` pada `LAPSTOK_AVG_<TAHUN>` agar barang yang belum terjual menampilkan tanda **`"-"`** (bukan `0,00%`).

### 3.4 Penguncian Eksak Akhir Tahun (*Integer / Decoupled MITM*)
- Pada mode **Periodic HPP Satuan Bulat**, target akhir tahun menjadi persamaan Diophantine linear bilangan bulat eksak:
  `sum(Unit_Akhir_i * H_bulat_i) == Target_Persediaan_Akhir_SPT_Badan`
  yang diselesaikan dengan *Integer Meet-in-the-Middle (MITM)* pada hari kerja terakhir bulan Desember bersamaan dengan penutupan sisa `DPP` dan `PPN` Masa Desember pada maksimal 1 Invoice Penutup (`<= 4` item), menghasilkan **Selisih Persediaan Akhir = `Rp 0`**, **Selisih DPP = `Rp 0`**, dan **Selisih PPN = `Rp 0`**.

---

## 4. Arsitektur Direct OOXML Streaming: Paket Dokumen Pemeriksaan (`DataJual` & `LapINV`)

Mencetak ratusan ribu baris atau puluhan ribu blok faktur menggunakan loop COM/VBA Excel membutuhkan waktu **> 2 jam per bulan** (> 24 jam untuk 12 bulan) karena overhead pembuatan objek range, penyalinan template, pengaturan *page setup*, dan pemasangan `HPageBreaks` satu per satu.

Skill `ama-JTmade` menggantinya dengan **Direct OOXML Streaming** (menulis string XML lembar kerja dan `sharedStrings.xml` langsung ke dalam arsip `zipfile.ZipFile(..., ZIP_DEFLATED)`):

| Paket Dokumen | Skrip Global | Pola Nama File & Sheet | Kecepatan (12 Bulan / ~140rb Faktur) |
| :--- | :--- | :--- | :---: |
| **Laporan Penjualan Harian Admin Toko** *(Data Mentah Kasir Inklusif PPN)* | [scripts/generate_datajual_admin_harian.py](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama-JTmade/scripts/generate_datajual_admin_harian.py) | `<PREFIX>_DataJual_B01..12<YYYY>.xlsx`<br>Sheet: `trx_<DDMMYYYY>` | **`~15–20 detik`** total 12 file |
| **Laporan Penjualan & PPN Keluaran Harian + Lampiran Invoice Harian** | [scripts/generate_lap_invoice_bulanan.py](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama-JTmade/scripts/generate_lap_invoice_bulanan.py) | `<PREFIX>_LapINV_B01..12<YYYY>.xlsx`<br>Sheet: `LapJUAL_<DD-MM-YY>` & `INV_<DD-MM-YY>` | **`~2,9 detik/bulan`** (`~48–50 detik` total 12 file) |

### Fitur Teknis Kunci Kedua Generator Global:
1. **Auto-Discovery Profil Entitas dari `masCOM`**: Membaca otomatis `D4` (Nama Perusahaan), `D5` (Alamat), `D9` (NPWP), `D15` (Tahun Pajak), dan `D18` (Inisial Prefix File), sehingga langsung berfungsi untuk klien mana pun di seluruh database SIAP tanpa mengubah kode.
2. **Aset Cetak Standar SIAP Terbundel ([assets/lap_inv_ooxml/](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama-JTmade/assets/lap_inv_ooxml))**:
   - Menyimpan `styles.xml` asli (termasuk 97 `cellXfs`, border faktur, format mata uang, dan font barcode `Free 3 of 9 Extended` ukuran `4pt` pada baris ke-4 tiap faktur), `theme1.xml`, serta binary `printerSettings_lap.bin` dan `printerSettings_inv.bin` (A4 Portrait, `scale="82"`, `fitToHeight="0"`).
   - Setiap blok faktur pada sheet `INV_DD-MM-YY` menempati tepat **24 baris** (untuk `1–4` item) lengkap dengan `14` *merge cells* per faktur dan `<rowBreaks>` tepat pada baris `24, 48, 72, ...`, serta `Print_Area` dan `Print_Titles` (`$3:$5`) pada setiap sheet `LapJUAL_DD-MM-YY`.
3. **100% Lulus `validate_excel_integrity.py` (`xlNormalLoad`)**: Bebas dari `externalLinks`, `definedNames` rusak, maupun formula berpemisah titik-koma ilegal.

---

## 5. Skema Konfigurasi JSON (`config_jt02.json`)

Skrip [jt02_retail_generator.py](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama-JTmade/scripts/jt02_retail_generator.py) menerima berkas konfigurasi JSON dengan struktur berikut:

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
  "inventory_method": "periodic_rounded_hpp",
  "gpm_item_band": [0.032, 0.085],
  "min_unit_price_rp": 100,
  "max_items_per_invoice": 4,
  "target_ending_stock": 2480695756.0,
  "jt00_clear_by_month": 5,
  "special_holidays": [
    "2023-01-01",
    "2023-04-22",
    "2023-04-23",
    "2023-06-29"
  ],
  "excluded_codes": [],
  "unit_alignments": {
    "FSM-GMB-02": { "min_price_trigger": 10000, "multiplier": 2000, "new_unit": "PCS" }
  },
  "spt_targets": {
    "1":  { "dpp": 2183828181, "ppn": 240221100, "doc": "012023_SPT_PPN.pdf", "status": "Normal (0)", "note": "Sesuai SPT PPN" }
  },
  "audit_notes": [
    "Seluruh Stok Awal (JT00) memiliki Harga Satuan bulat dan habis terjual dalam Semester I (< 6 bulan).",
    "Nilai Persediaan Akhir metode Periodic Weighted Average HPP Satuan Bulat sinkron Rp 0 dengan SPT Tahunan PPh Badan."
  ]
}
```

---

## 6. Katalog Anomali Lapangan & Cara Penanganannya

1. **Selisih Nilai Stok Akhir Antara Mode `TAHUNAN` vs Mode `BULANAN` pada Prosedur VBA/ADO**:
   - *Penyebab*: Jika laporan stok bulanan membulatkan nilai saldo akhir tiap bulan atau menghitung ulang rata-rata tertimbang hanya dari sisa bulan sebelumnya + pembelian bulan berjalan menggunakan HPP desimal yang terpotong, akan timbul akumulasi drift ribuan hingga jutaan Rupiah pada akhir Desember dibanding perhitungan setahun penuh. Selain itu, menjalankan koneksi/query ADO berulang per kode barang membuat eksekusi VBA sangat lambat.
   - *Solusi*: Gunakan metode **Periodic Weighted Average HPP Satuan Bulat** (`H_bulat = ROUND((DPP_JT00 + DPP_JT01)/(Unit_JT00 + Unit_JT01), 0)` dan `Nilai_Akhir = Unit_Akhir * H_bulat`) serta agregasi memori berbasis `Scripting.Dictionary` / 3 *batch SQL queries* di ADO sehingga mode `TAHUNAN` dan `BULANAN` menghasilkan angka yang **sama persis sampai Rupiah terakhir** dalam hitungan detik.
2. **Faktur Pajak Masukan Gelondongan / Belum Dirinci**:
   - *Penyebab*: Saat input e-Faktur Masukan, faktur yang terdiri atas banyak item kadang diinput sementara sebagai 1 baris gabungan (misal *"Pembelian Barang Dagangan"*).
   - *Solusi*: Deteksi di awal, minta rincian faktur asli dari klien, pecah menjadi item-item sesungguhnya di `trx_DTL` & `masBRG`, dan cacah ke `_CCH` untuk kemasan dus/bal tanpa mengubah total DPP & PPN faktur tersebut.
3. **Dialog Konfirmasi Save Excel Misterius Saat Otomasi COM**:
   - *Penyebab*: Memanggil `wb.Close()` tanpa argumen `SaveChanges` atau tanpa `excel.DisplayAlerts = False` pada background `Excel.Application` memunculkan jendela prompt *Save* di desktop pengguna.
   - *Solusi*: Selalu pasang `excel.Visible = False`, `excel.DisplayAlerts = False`, `excel.AskToUpdateLinks = False`, dan panggil `wb.Close(SaveChanges=False)` (atau `wb.Save()` diikuti `wb.Close(SaveChanges=False)`).
4. **Peringatan *"We found a problem with some content"* Akibat Teks Template SIAP (`=INDEX(...;...)`) Tertulis Sebagai Tag Formula `<f>`**:
   - *Solusi*: Saat menyalin sel header/bantu di `openpyxl`, selalu pertahankan `if src_dtype == "s": dst.data_type = "s"` dan wajib jalankan validator `validate_excel_integrity.py --resave-native`.
