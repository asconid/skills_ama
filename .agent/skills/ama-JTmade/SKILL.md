---
name: ama-JTmade
description: Spesialis pencacahan barang kemasan besar/grosir ke satuan ritel dengan kode _CCH, generator otomatis transaksi penjualan ritel/digunggung (JT02 / OP-DGG) dari data Stok Awal (JT00) dan Pembelian (JT01) pada database PPN (db_PPN / sheet trx_DTL & trx_RKP), serta generator super-cepat (Direct OOXML Streaming) dokumen bahan pemeriksaan pajak berupa Laporan Penjualan Harian Admin Toko (<PREFIX>_DataJual_B<MM><YYYY>.xlsx) dan Laporan Penjualan & PPN Keluaran Harian dilampiri Faktur/Invoice Harian (<PREFIX>_LapINV_B<MM><YYYY>.xlsx). Gunakan skill ini setiap kali pengguna memanggil /ama-JTmade atau /ama-jtmade, meminta pembuatan/rekonstruksi rincian penjualan eceran JT02 dari JT00 dan JT01, mencacah barang pack besar ke _CCH, menyamakan DPP & PPN bulanan ke SPT Masa PPN, mengunci Persediaan Akhir & HPP metode Average (Perpetual maupun Periodic HPP Satuan Bulat) ke SPT Tahunan PPh Badan / Laporan Keuangan, atau mencetak paket bulanan Laporan Penjualan Harian Admin & Lampiran Invoice Harian.
metadata:
  version: "1.3.0"
---

# AMA - Generator Penjualan Ritel JT02, Pencacahan `_CCH` & Paket Laporan/Invoice Pemeriksaan (v1.3.0)

**Versi:** 1.3.0 (Format: [Nomor Release].[Major Update].[Minor Update])

Modul spesialis akuntansi persediaan dan perpajakan PPN ritel untuk:
1. Mencacah pembelian barang kemasan besar/grosir ke satuan eceran berkode **`_CCH`** (termasuk pemecahan faktur pembelian paket/gelondongan belum dirinci).
2. Mengenerate rincian transaksi penjualan eceran/digunggung (**`JT02`** / **`OP-DGG`**) secara presisi dari data Stok Awal (**`JT00`**) dan Pembelian (**`JT01`**) pada `db_PPN` (`trx_DTL` & `trx_RKP`) yang terkunci **selisih Rp 0** ke 12 Masa SPT Masa PPN dan Persediaan Akhir SPT Tahunan PPh Badan.
3. Mencetak secara super-cepat (*Direct OOXML Streaming* `< 1 menit` untuk 1 tahun penuh / ~140.000 faktur) paket dokumen pendukung pemeriksaan pajak: **Laporan Penjualan Harian Admin Toko** (`<PREFIX>_DataJual_B<MM><YYYY>.xlsx`) dan **Laporan Penjualan & PPN Keluaran Harian beserta Lampiran Invoice Harian** (`<PREFIX>_LapINV_B<MM><YYYY>.xlsx`).

---

## 1. Aturan Wajib Keterkaitan Lintas Pajak & Pencegahan Pemeriksaan (Cross-Tax & Audit-Proof Alert)

> [!IMPORTANT]
> **PEMBERITAHUAN KETERKAITAN 3 PILAR PAJAK & KEPATUHAN AUDIT**
> Setiap kali menjalankan `/ama-JTmade`, sampaikan di awal respons bahwa rekonstruksi/pembuatan rincian `JT02` dari `JT00` dan `JT01` beserta dokumen pendukungnya mengikat secara simultan tiga kewajiban perpajakan utama:
> 1. **PPN Keluaran Pedagang Eceran Digunggung (`OP-DGG`)**: Total DPP dan PPN per masa pada `trx_DTL` (`KD_JNS = "JT02"`), `trx_RKP` (`FK = "FP-DGG"`), Laporan Penjualan Harian Admin, dan Laporan Invoice Harian **WAJIB cocok Rp 0** dengan 12 Masa SPT Masa PPN (Pasal 13 ayat 5a UU PPN, PMK 18/2021, PER-03/PJ/2022, dan ketentuan e-Faktur Digunggung Coretax DJP).
> 2. **PPh Badan — Penilaian Persediaan & HPP (Pasal 10 ayat 6 UU PPh & PSAK 202)**: Penilaian pemakaian persediaan secara fiskal hanya memperkenankan metode **Average (Rata-Rata)** atau **FIFO**. Nilai Persediaan Akhir per 31 Desember dan Harga Pokok Penjualan (HPP) dari simulasi `JT02` **WAJIB dikunci tepat sama (`Rp 0` setelah pembulatan Rupiah penuh)** dengan Neraca dan Laporan Laba Rugi pada **SPT Tahunan PPh Badan** yang sah dilaporkan—baik menggunakan mode **Periodic Weighted Average HPP Satuan Bulat** (konsisten 100% antara mode laporan stok `TAHUNAN` dan `BULANAN` Januari–Desember) maupun **Perpetual Moving Average**.
> 3. **Kewajaran Gross Profit Margin (GPM) per Barang & Nomor Seri Kasir (Pasal 28 UU KUP & SE-65/PJ/2013)**: Distribusi margin kotor per item barang harus terkumpul secara alami pada pita kewajaran bisnis (misal `3% – 9%` mengikuti rata-rata GPM laporan keuangan `± 5%`, tanpa item bermargin tipis `0% – 2%` yang memicu kecurigaan pemeriksa), serta penomoran struk/invoice (`ID_TRANS_RKP`) berurutan harian agar tahan uji (*audit-proof*).

---

## 2. Alur Kerja Standar 4 Tahap (`ama-JTmade`)

```text
[Tahap 1: Audit Data Sumber, Pemecahan Faktur Gelondongan & Pencacahan _CCH (JT00 & JT01)]
      ↓
[Tahap 2: Simulasi & Generator Transaksi Penjualan Ritel (JT02) + Kunci MITM & Kurva GPM Wajar]
      ↓
[Tahap 3: Penulisan db_PPN (trx_DTL, trx_RKP, Sheet Rekonsiliasi) & Validasi xlNormalLoad]
      ↓
[Tahap 4: Pencetakan Cepat Paket Dokumen Pemeriksaan (DataJual Admin & LapINV Harian OOXML)]
```

### Tahap 1: Audit Data Sumber, Faktur Gelondongan & Pencacahan Kemasan Besar ke `_CCH`

Sebelum mengenerate satupun baris `JT02`, lakukan pemeriksaan menyeluruh pada data sumber:

1. **Verifikasi Acuan Angka Pajak Resmi (*Single Source of Truth*)**:
   - **Target Bulanan PPN (12 Masa)**: Ekstrak DPP Penyerahan Digunggung dan PPN Keluaran dari **SPT Masa PPN resmi terakhir** (Normal atau Pembetulan ke-$n$ tertinggi yang memiliki BPE sah). Periksa isi PDF SPT satu per satu (waspadai salah penamaan file PDF antar-masa atau selisih pembulatan e-Faktur Digunggung beberapa Rupiah dari `Tarif PPN × DPP`).
   - **Target Persediaan Akhir & HPP Tahunan**: Ambil angka Persediaan Akhir per 31 Desember dari **SPT Tahunan PPh Badan / Laporan Keuangan resmi** (bukan angka semu kertas kerja sementara seperti hasil rumus `=MAX(0, ...)`).
   - **Kesesuaian & Kebulatan Harga Satuan Stok Awal (`JT00`)**:
     - Pastikan total unit dan total nilai `DPP` `JT00` per 1 Januari sama persis dengan **Stok Akhir per 31 Desember tahun sebelumnya**.
     - **Normalisasi HPP Awal Satuan Bulat (*Zero-Decimal JT00*)**: Jika klien menggunakan daftar stok awal tanpa desimal namun terdapat beberapa baris `JT00` hasil konversi `_CCH` yang harga satuannya desimal, lakukan penyesuaian harga satuan ke bilangan bulat terdekat dengan penyeimbang (`GCD compensation`) sehingga **100% baris `JT00` memiliki Harga Satuan bulat**, sementara **Total Kuantitas Unit dan Total DPP `JT00` tetap identik `Rp 0` selisihnya** terhadap Neraca tahun sebelumnya.

2. **Deteksi Proaktif Faktur Pajak Masukan Belum Dirinci (*Lump-Sum / Unitemized Invoices*)**:
   - **WAJIB LAPORKAN DI AWAL**: Pindai seluruh baris `JT01` untuk mendeteksi faktur pembelian bernilai besar yang masih dicatat sebagai 1 baris paket/gelondongan (misal kode generik `XXX-YYY-01`, nama barang umum, atau `Qty = 1` dengan nilai puluhan/ratusan juta Rupiah).
   - Jangan langsung membiarkannya di `excluded_codes` tanpa memberitahu pengguna! Minta rincian faktur asli dari pengguna, petakan ke kode barang di `masBRG` (atau buat kode baru yang rapi sesuai konvensi `<KODE_SUPP>-<JENIS>-<NO>` dan hapus kode gelondongan sementara dari `masBRG`), lalu cacah ke satuan ritel `_CCH` bila satuannya masih berbentuk `DUS`/`BAL`/`KARTON` dengan tetap menjaga total `DPP` dan `PPN` faktur tersebut cocok Rp 0.

3. **Pencacahan Barang Kemasan Besar/Grosir ke Satuan Eceran (`_CCH`)**:
   - **Rumus Konversi Invarian (Zero DPP & PPN Drift)**:
     - `Kode_Baru = <Kode_Asli>_CCH` *(pastikan terdaftar/sinkron pada sheet `masBRG`)*
     - `Nama_Baru = <Nama_Barang_Eceran>` *(contoh: `50 ML BENING @4000PCS` [DUS] → `CUP 50 ML BENING @100PCS` [PAK], pengali `40x`)*
     - `Satuan_Baru = <Satuan_Eceran>` (`PCS`, `PAK`, `BKS`, `BTL`, `KG`, `ROLL`)
     - `JML_BRG_Baru = JML_BRG_Lama × Pengali_Cacah` dan `Harga_Satuan_Baru = Harga_Satuan_Lama / Pengali_Cacah`
     - **WAJIB INVARIAN**: Nilai `TOTAL_EXPPN`, `DPP`, `PPN`, dan `TOTAL TAGIHAN` pada baris `JT01` **tidak boleh berubah sepeser pun** agar cocok 100% dengan Faktur Pajak Masukan.
   - **Penanganan Satuan Kembar Non-`_CCH` & Barang Bonus Pembelian (`DPP = Rp 0`)**:
     - Selaraskan baris `JT01` yang menggunakan kode eceran `JT00` tetapi tercatat dalam satuan kemasan besar tanpa `_CCH`.
     - Pertahankan baris barang bonus resmi pada Faktur Pajak Masukan (`DPP = Rp 0`, misal promosi beli sekian gratis sekian) apa adanya; catat pada kertas kerja audit bahwa barang bonus tersebut secara alami menurunkan HPP rata-rata sehingga margin kotor item terkait tampak lebih tinggi dari pita reguler.
   - Gunakan skrip bantu [scripts/cch_pack_splitter.py](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama-JTmade/scripts/cch_pack_splitter.py).

---

### Tahap 2: Sembilan Aturan Emas Generator Penjualan Ritel (`JT02`)

Saat membangkitkan rincian transaksi `JT02` dari `JT00` dan `JT01`, terapkan **9 aturan kepatuhan wajib** berikut:

1. **Penomoran `ID_TRANS_RKP` Serial Harian Berurutan (Anti-Random)**:
   - Gunakan format serial kasir 16 karakter berurutan harian mulai dari `00001` (dan pastikan baris-baris item dengan `ID_TRANS_RKP` yang sama tersusun kontigu/berdampingan):
     ```text
     <PREFIX_3_HURUF><5_DIGIT_SERIAL_TGL_EXCEL>001<5_DIGIT_URUT_INVOICE_HARIAN>
     ```
     *Contoh (`TPP` pada `2023-01-02`, serial Excel `44928`):* `TPP4492800100001`, `TPP4492800100002`, dst.

2. **Kalender Kerja & Hari Libur Toko (Zero Holiday Sales)**:
   - Tidak boleh ada transaksi penjualan `JT02` pada hari Minggu, Tahun Baru Masehi (1 Januari), Idul Fitri (2 hari), dan Idul Adha (1 hari).
   - Pembelian `JT01` pada tanggal `d` (termasuk hari libur) dibukukan masuk ke saldo persediaan sebelum penjualan `JT02` tanggal `d` dijalankan.

3. **Rentang Nilai Struk Ritel Wajar (`Rp 100.000 s.d. Rp 500.000`) & Maksimal 4 Baris Item per Struk**:
   - Setiap invoice `JT02` terdiri atas **1 s.d. 4 baris barang** (agar pas di dalam blok cetak Faktur Penjualan standar 24 baris tanpa menggeser halaman) dengan total tagihan `Rp 100.000 s.d. Rp 500.000` (kecuali barang yang harga 1 unitnya `> Rp 500.000` dijual `Qty = 1`).

4. **Kelipatan Rp 100,- per Baris & Isolasi Maksimal 1 Invoice Penutup per Bulan**:
   - Seluruh transaksi reguler harian wajib memenuhi `(DPP_Baris + PPN_Baris) % 100 == 0` dengan `PPN_Baris = xl_round(Tarif_PPN × DPP_Baris)`.
   - Isolasi penyesuaian satuan Rupiah ke SPT Masa PPN **hanya pada tepat 1 Invoice Penutup (*Closing Invoice*, maksimal 4 item)** di hari kerja terakhir setiap bulan.

5. **Konsistensi 1 Harga per Barang per Hari**:
   - Dilarang menjual kode barang yang sama dengan harga satuan berbeda pada tanggal yang sama (`day_prices[kode]` dikunci per hari).

6. **Triple Anti-Loss-Sale & Mode Periodic Weighted Average HPP Satuan Bulat**:
   - Untuk usaha ritel/eceran yang menggunakan pembukuan **Periodic Weighted Average** (seperti aplikasi SIAP vADO), hitung HPP Akhir Satuan Bulat tahunan:
     `H_bulat = xl_round((DPP_JT00 + DPP_JT01) / (Unit_JT00 + Unit_JT01))` dan `Nilai_Stok_Akhir = Unit_Akhir × H_bulat`
     *(formula ini menjamin hasil Nilai Persediaan Akhir 31 Desember **konsisten 100% sampai Rupiah terakhir** baik saat laporan stok dijalankan dalam mode `TAHUNAN` maupun mode berantai `BULANAN` Januari s.d. Desember!)*.
   - Terapkan batas bawah harga jual ganda-tiga (*Triple Floor*): `Harga_Jual > max(HPP_Moving_Hari_Itu, H_bulat, H_exact)` sehingga tidak pernah terjadi jual rugi baik diuji secara *Perpetual* maupun *Periodic*.

7. **Pengendalian Pita Margin Kotor per Barang (*Tight Bell-Curve GPM Band `3% – 9%`*) & Aturan Barang Receh `HPP < Rp 100`**:
   - **Hindari Margin Tipis `0% – 2%`**: Jangan membiarkan penyesuaian skala global menekan margin sebagian barang hingga `< 3%` karena pemeriksa pajak menilai kewajaran harga jual per item barang. Kendalikan target margin per item agar terkumpul alami membentuk kurva lonceng di rentang **`3,0% – 9,0%`** (mengitari target GPM tahunan laporan keuangan `± 5%`).
   - **Perlakuan Barang Bermodal Receh (`HPP < Rp 100/pcs`)**: Jangan memaksa harga jual satuan di bawah `Rp 100` hanya demi mengejar margin `3%–9%`. Pertahankan batas wajar uang pecahan ritel **`Harga_Satuan >= Rp 100`** (misal `Rp 104–115/pcs`, dengan kuantitas bundel kelipatan `50` atau `100 pcs`), dan jelaskan secara transparan bahwa hanya item sisa stok receh `< Rp 100/pcs` (atau item berbonus `DPP = 0`) yang secara bisnis wajar bermargin `> 9%`.
   - Pada sheet `LAPSTOK_AVG_<TAHUN>`, untuk barang yang **belum terjual sepanjang tahun (`Penjualan = 0 unit`)**, tampilkan tanda strip **`"-"`** pada kolom `MARGIN %` (bukan `0,00%`) agar tidak disalahartikan oleh pemeriksa sebagai penjualan bermargin `0%`.

8. **Prioritas Pengurasan Stok Awal (`JT00`) Habis `< 6 Bulan`**:
   - Atribusi fisik kolom `LOKASI` (`00_<TAHUN>` untuk `JT00`) dikelola dengan antrean FIFO tanpa mencampur dua lokasi dalam satu baris transaksi, dan diprioritaskan habis `100%` paling lambat akhir Bulan ke-5.

9. **Penguncian Eksak Akhir Tahun (*Integer / Decoupled MITM Closure*)**:
   - Pada hari kerja terakhir bulan Desember, jalankan algoritma *Meet-in-the-Middle (MITM)* untuk mengunci tepat `sum(Unit_Akhir_i × H_bulat_i) == Target_Persediaan_Akhir_SPT_Badan` (atau nilai *Perpetual* sesuai mode klien) sekaligus `Selisih DPP = Rp 0` dan `Selisih PPN = Rp 0` pada seluruh 12 Masa SPT Masa PPN.

---

### Tahap 3: Penulisan `db_PPN`, Sheet Rekonsiliasi & Validasi 10 Titik (`xlNormalLoad` Gate)

1. **Backup Wajib & Eksekusi Senyap Tanpa Prompt Interaktif**:
   - Buat salinan cadangan sebelum menimpa workbook utama, dan pastikan setiap otomasi COM `Excel.Application` selalu memasang `excel.DisplayAlerts = False` serta menutup workbook dengan eksplisit (`wb.Close(SaveChanges=...)`) agar pengguna tidak pernah diganggu dialog konfirmasi *Save* misterius di layar.
2. **Penulisan Sinkron `trx_DTL`, `trx_RKP`, `PERBANDINGAN_SPT_JT02` & `LAPSTOK_AVG_<TAHUN>`**:
   - Preservasi penuh sel teks template SIAP berawalan `=` (`data_type == "s"`), *Defined Names* (`tra_DTL_*`, `tra_REKAP_*`, `master*`), dan pembersihan pembungkus `ArrayFormula` pada `REKAP_SPTPPN`.
   - Validasi wajib menggunakan [../ama/scripts/validate_excel_integrity.py](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama/scripts/validate_excel_integrity.py) dengan `--resave-native` (`PASS 1/2` OpenXML & `PASS 2/2: EXCEL_NORMAL_LOAD_AND_NATIVE_SAVE_OK`).

---

### Tahap 4: Pencetakan Super-Cepat Paket Dokumen Pemeriksaan Pajak (Direct OOXML Streaming)

Setelah `db_PPN` terkunci bersih, pemeriksa pajak umumnya meminta **2 paket dokumen pendukung bulanan (masing-masing 12 file Excel untuk 12 bulan)**. **DILARANG menggunakan loop pencetakan VBA Excel** yang memakan waktu `> 2 jam per bulan` (`> 24 jam setahun`); gunakan kedua generator *Direct OOXML Streaming* global berikut yang menuntaskan **1 bulan dalam `~2–3 detik`** dan **12 bulan penuh dalam `< 1 menit`** untuk klien mana pun (otomatis membaca profil perusahaan, alamat, NPWP, tahun pajak, dan inisial prefix dari sheet `masCOM`):

1. **Paket A — Laporan Penjualan Harian Admin Toko / Data Kasir Mentah (`<PREFIX>_DataJual_<TAHUN>/`)**:
   - **Fungsi & Karakteristik**: Merepresentasikan laporan rekap kasir harian mentah dari admin toko yang menjadi sumber pengolahan pajak:
     - **12 File Bulanan**: `<PREFIX>_DataJual_B01<YYYY>.xlsx` s.d. `<PREFIX>_DataJual_B12<YYYY>.xlsx`.
     - **Pola Nama Sheet**: `trx_<DDMMYYYY>` (contoh: `trx_02012023`), 1 hari kerja = 1 sheet.
     - **Struktur Tabel**: Tanpa kolom Tanggal (tanggal menjadi subjudul `A3`: `TANGGAL DD <BULAN> YYYY`), tanpa pemisahan DPP/PPN (langsung `HARGA JUAL PER UNIT (Rp)` inklusif PPN di kolom `E` dan `TOTAL HARGA JUAL (Rp)` di kolom `F`), nomor urut struk (`NO.`) di kolom `A` hanya dicantumkan pada baris item pertama per struk, baris 4 berisi rumus `=SUBTOTAL(9,E6:E<last>)` dan `=SUBTOTAL(9,F6:F<last>)`, lengkap dengan `AutoFilter` (`A5:F<last>`) dan `Freeze Panes` (`G6`).
   - **Perintah Eksekusi Global**:
     ```powershell
     python "C:\Users\ascon\.gemini\config\skills\ama-JTmade\scripts\generate_datajual_admin_harian.py" --db "<path_ke_db_PPN.xlsx>"
     ```

2. **Paket B — Laporan Penjualan & PPN Keluaran Harian + Lampiran Invoice Harian (`<PREFIX>_LapINVOICE_<TAHUN>/`)**:
   - **Fungsi & Karakteristik**: Dokumen resmi rekapitulasi penjualan & PPN Keluaran harian yang langsung berdampingan dengan cetakan fisik seluruh Faktur Penjualan (Invoice) setiap hari:
     - **12 File Bulanan**: `<PREFIX>_LapINV_B01<YYYY>.xlsx` s.d. `<PREFIX>_LapINV_B12<YYYY>.xlsx`.
     - **Pola Nama Sheet Berpasangan per Hari Kerja**: `LapJUAL_<DD-MM-YY>` diikuti `INV_<DD-MM-YY>` (contoh: `LapJUAL_02-01-23` dan `INV_02-01-23`; rata-rata 48–54 sheets per file bulanan, ~620 sheets setahun).
     - **Presisi Tata Letak & Pengaturan Cetak**: Menggunakan aset OOXML baku SIAP ([assets/lap_inv_ooxml/](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama-JTmade/assets/lap_inv_ooxml)) lengkap dengan font barcode `Free 3 of 9 Extended` pada nomor faktur, blok presisi **24 baris per faktur** (4 slot item + header perusahaan/NPWP/pelanggan + kotak klaim penerimaan barang + ringkasan Harga Jual/Diskon/PPN/Total Tagihan), *manual horizontal page breaks* (`rowBreaks`) tepat di setiap batas 24 baris, `Print_Area` & `Print_Titles` (`$3:$5`) pada setiap `LapJUAL`, serta `printerSettings` A4 Portrait skala `82%`.
     - **Mode Bertahap / Uji Kecepatan**: Mendukung parameter `--months 2` bila pengguna meminta uji cetak 1 bulan terlebih dahulu beserta pelaporan waktu proses sebelum mengeksekusi bulan-bulan sisanya (`--months 3 4 5 6 7 8 9 10 11 12`).
   - **Perintah Eksekusi Global**:
     ```powershell
     python "C:\Users\ascon\.gemini\config\skills\ama-JTmade\scripts\generate_lap_invoice_bulanan.py" --db "<path_ke_db_PPN.xlsx>"
     ```

---

## 3. Referensi & Skrip Otomasi

- **Panduan Teknis, Skema JSON, Periodic HPP Bulat, Kurva GPM & Dokumen Pemeriksaan**: Baca [references/panduan-teknis-jtmade.md](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama-JTmade/references/panduan-teknis-jtmade.md)
- **Skrip Pencacahan Kemasan Besar ke `_CCH`**: Jalankan [scripts/cch_pack_splitter.py](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama-JTmade/scripts/cch_pack_splitter.py)
- **Skrip Generator Transaksi Ritel `JT02` & Rekonsiliasi Audit**: Jalankan [scripts/jt02_retail_generator.py](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama-JTmade/scripts/jt02_retail_generator.py)
- **Skrip Generator Cepat Laporan Penjualan Harian Admin (`DataJual`)**: Jalankan [scripts/generate_datajual_admin_harian.py](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama-JTmade/scripts/generate_datajual_admin_harian.py)
- **Skrip Generator Cepat Laporan Penjualan & Lampiran Invoice Harian (`LapINV`)**: Jalankan [scripts/generate_lap_invoice_bulanan.py](file:///d:/Project/Skills%20AI%20ASCON/.agent/skills/ama-JTmade/scripts/generate_lap_invoice_bulanan.py)
