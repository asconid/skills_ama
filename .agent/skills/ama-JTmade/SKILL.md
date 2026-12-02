---
name: ama-JTmade
description: Spesialis pencacahan barang kemasan besar/grosir ke satuan ritel dengan kode _CCH serta generator otomatis transaksi penjualan ritel/digunggung (JT02 / OP-DGG) dari data Stok Awal (JT00) dan Pembelian (JT01) pada database PPN (db_PPN / sheet trx_DTL). Gunakan skill ini setiap kali pengguna memanggil /ama-JTmade atau /ama-jtmade, meminta pembuatan/rekonstruksi rincian penjualan eceran JT02 dari JT00 dan JT01, mencacah barang pack besar ke _CCH, menyamakan DPP & PPN bulanan ke SPT Masa PPN, atau mengunci Persediaan Akhir & HPP metode Average ke SPT Tahunan PPh Badan / Laporan Keuangan.
metadata:
  version: "1.2.0"
---

# AMA - Generator Penjualan Ritel JT02 & Pencacahan Barang Grosir `_CCH` (v1.2.0)

**Versi:** 1.2.0 (Format: [Nomor Release].[Major Update].[Minor Update])

Modul spesialis akuntansi persediaan dan perpajakan PPN ritel untuk mencacah pembelian barang kemasan besar/grosir ke satuan eceran berkode **`_CCH`** serta mengenerate rincian transaksi penjualan eceran/digunggung (**`JT02`** / **`OP-DGG`**) secara presisi dari data Stok Awal (**`JT00`**) dan Pembelian (**`JT01`**) pada database PPN (`db_PPN` / `trx_DTL`).

---

## 1. Aturan Wajib Keterkaitan Lintas Pajak & Pencegahan Pemeriksaan (Cross-Tax & Audit-Proof Alert)

> [!IMPORTANT]
> **PEMBERITAHUAN KETERKAITAN 3 PILAR PAJAK & KEPATUHAN AUDIT**
> Setiap kali menjalankan `/ama-JTmade`, sampaikan di awal respons bahwa rekonstruksi/pembuatan rincian `JT02` dari `JT00` dan `JT01` mengikat secara simultan tiga kewajiban perpajakan utama:
> 1. **PPN Keluaran Pedagang Eceran Digunggung (`OP-DGG`)**: Total DPP dan PPN per masa pada `trx_DTL` (`KD_JNS = "JT02"`) **WAJIB cocok Rp 0** dengan 12 Masa SPT Masa PPN (Pasal 13 ayat 5a UU PPN, PMK 18/2021, PER-03/PJ/2022, dan ketentuan e-Faktur Digunggung Coretax DJP).
> 2. **PPh Badan — Penilaian Persediaan & HPP (Pasal 10 ayat 6 UU PPh)**: Penilaian pemakaian persediaan secara fiskal hanya memperkenankan metode **Average (Rata-Rata)** atau **FIFO**. Nilai Persediaan Akhir per 31 Desember dan Harga Pokok Penjualan (HPP) dari simulasi `JT02` **WAJIB dikunci tepat sama (selisih < Rp 1)** dengan Neraca dan Laporan Laba Rugi pada **SPT Tahunan PPh Badan** yang sah dilaporkan.
> 3. **Kewajaran Gross Profit Margin (GPM) & Nomor Seri Kasir**: Penomoran struk/invoice (`ID_TRANS_RKP`), rentang nilai transaksi ritel, serta tingkat margin per kelompok harga barang disusun wajar dan konsisten agar tahan uji (*audit-proof*) terhadap pengujian arus barang oleh pemeriksa pajak (fiskus) maupun klarifikasi SP2DK.

---

## 2. Alur Kerja Standar 3 Tahap (`ama-JTmade`)

```text
[Tahap 1: Audit Data Sumber & Pencacahan Pack Besar ke _CCH (JT00 & JT01)]
      ↓
[Tahap 2: Simulasi & Generator Transaksi Penjualan Ritel (JT02) + Kunci MITM]
      ↓
[Tahap 3: Penulisan Workbook, Sheet Rekonsiliasi Audit & Verifikasi 9 Titik]
```

### Tahap 1: Audit Data Sumber & Pencacahan Kemasan Besar ke `_CCH`

Sebelum mengenerate satupun baris `JT02`, lakukan pemeriksaan menyeluruh pada data sumber:

1. **Verifikasi Acuan Angka Pajak Resmi (*Single Source of Truth*)**:
   - **Target Bulanan PPN (12 Masa)**: Ekstrak DPP Penyerahan Digunggung dan PPN Keluaran dari **SPT Masa PPN resmi terakhir** (Normal atau Pembetulan ke-$n$ tertinggi yang memiliki BPE sah). Periksa isi PDF SPT satu per satu (waspadai salah penamaan file PDF antar-masa atau selisih pembulatan e-Faktur Digunggung beberapa Rupiah dari `Tarif PPN × DPP`).
   - **Target Persediaan Akhir & HPP Tahunan**: Ambil angka Persediaan Akhir per 31 Desember dari **SPT Tahunan PPh Badan / Laporan Keuangan resmi** (bukan angka semu kertas kerja sementara seperti hasil rumus `=MAX(0, ...)` yang mengabaikan barang bersaldo anomali).
   - **Kesesuaian Stok Awal (`JT00`)**: Pastikan total nilai dan rincian unit `JT00` per 1 Januari tahun berjalan sama persis dengan **Stok Akhir per 31 Desember tahun sebelumnya** yang telah diaudit/dilaporkan. Perbaiki jika ditemukan sel `DPP` pada `JT00` yang tertimpa angka ketikan manual lama yang menyimpang dari `=L-M` (`Harga × Qty - Diskon`).

2. **Pencacahan Barang Kemasan Besar/Grosir ke Satuan Eceran (`_CCH`)**:
   - **Prinsip Dasar**: Barang yang dibeli dalam kemasan besar/grosir (dus, bal, karung, karton, ikat, pak besar) dengan harga per kemasan tinggi namun dijual secara eceran wajib dipecah (*dicacah*) ke unit eceran menggunakan kode berakhiran **`_CCH`**.
   - **Rumus Konversi Invarian (Zero DPP & PPN Drift)**:
     - `Kode_Baru = <Kode_Asli>_CCH` *(pastikan terdaftar/sinkron pada sheet `masBRG`)*
     - `Nama_Baru = <Nama_Barang_Eceran>` *(contoh: `BCA-CHERRY TANGKAI@2 X 5 KG` → `BCA-CHERRY TANGKAI 1 KG`)*
     - `Satuan_Baru = <Satuan_Eceran>` *(umumnya `PCS`, `BKS`, `BTL`, `KG`, `PAK`, `ROL`)*
     - `JML_BRG_Baru = JML_BRG_Lama × Pengali_Cacah`
     - `Harga_Satuan_Baru = Harga_Satuan_Lama / Pengali_Cacah`
     - **WAJIB INVARIAN**: Nilai `TOTAL_EXPPN`, `DPP`, `PPN`, dan `TOTAL TAGIHAN` pada baris `JT01` **tidak boleh berubah sepeser pun** agar tetap cocok 100% dengan Faktur Pajak Masukan dari lawan transaksi!
   - **Penanganan Satuan Kembar Non-`_CCH` & Kode Daur Ulang**:
     - Apabila suatu barang di `JT00` sudah tercatat dalam satuan eceran (misal `PCS`), namun pada `JT01` tercatat dalam kemasan besar (misal `DUS` isi 2.000 `PCS`) menggunakan kode yang sama tanpa `_CCH`, selaraskan baris `JT01` tersebut ke satuan `PCS` (`Qty × 2000`, `Harga / 2000`) tanpa mengubah DPP/PPN.
     - Apabila terdapat kode barang yang berganti spesifikasi/kemasan di pertengahan tahun (kode daur ulang), habiskan 100% saldo batch awal sebelum tanggal pembelian batch kemasan baru agar HPP *Moving Average* tidak terdistorsi.
     - Untuk faktur pembelian paket/gelondongan non-ritel yang tidak dijual eceran, masukkan kode barang ke daftar pengecualian (`excluded_codes`) agar tetap utuh di Persediaan Akhir.
   - **Kebersihan Sheet Kerja**: Jangan menyisakan sheet duplikat sementara seperti `trx_dtl_edit` pada buku kerja akhir. Pindahkan data `JT00` dan `JT01` yang telah bersih dan tercacah langsung ke sheet `trx_DTL` tanpa baris kosong pemisah.
   - Gunakan skrip bantu [scripts/cch_pack_splitter.py](scripts/cch_pack_splitter.py) untuk mengaudit dan menerapkan pencacahan `_CCH` secara otomatis.

---

### Tahap 2: Delapan Aturan Emas Generator Penjualan Ritel (`JT02`)

Saat membangkitkan rincian transaksi `JT02` dari `JT00` dan `JT01`, terapkan **8 aturan kepatuhan wajib** berikut:

1. **Penomoran `ID_TRANS_RKP` Serial Harian Berurutan (Anti-Random)**:
   - **DILARANG KERAS** membuat nomor struk/invoice acak (*random alphanumeric*) karena tidak mencerminkan mesin kasir/POS ritel dan rawan dikoreksi pemeriksa pajak.
   - Gunakan format serial kasir 16 karakter berurutan harian mulai dari `00001`:
     ```text
     <PREFIX_3_HURUF><5_DIGIT_SERIAL_TGL_EXCEL>001<5_DIGIT_URUT_INVOICE_HARIAN>
     ```
     *Contoh (`TPP` pada `2023-01-02`, serial Excel `44928`):* `TPP4492800100001`, `TPP4492800100002`, dst. (atau sesuaikan dengan pola serial tahun sebelumnya milik klien).

2. **Kalender Kerja & Hari Libur Toko (Zero Holiday Sales)**:
   - Tidak boleh ada transaksi penjualan `JT02` pada hari libur operasional toko, yang secara standar mencakup:
     - Setiap **Hari Minggu**
     - **Tahun Baru Masehi** (1 Januari)
     - **Hari Raya Idul Fitri** (2 hari sesuai kalender tahun pajak bersangkutan)
     - **Hari Raya Idul Adha** (1 hari sesuai kalender tahun pajak bersangkutan)
   - Pembelian `JT01` pada tanggal `d` harus dibukukan masuk ke saldo persediaan **sebelum** penjualan `JT02` pada tanggal `d` dijalankan (pembelian yang tertanggal hari libur tetap masuk menambah stok pada tanggal faktur tersebut).

3. **Rentang Nilai Struk Ritel Wajar (`Rp 100.000 s.d. Rp 500.000`)**:
   - Setiap invoice `JT02` reguler terdiri atas 1 s.d. 3 baris barang dengan total tagihan (`DPP + PPN`) berada di rentang **Rp 100.000 s.d. Rp 500.000**.
   - *Pengecualian wajar*: Barang yang harga jual 1 unitnya beserta PPN memang melampaui `Rp 500.000` dijual sebanyak `Qty = 1` dalam 1 invoice tersendiri.

4. **Kelipatan Rp 100,- per Baris & Isolasi Maksimal 1 Invoice Penutup per Bulan**:
   - Pada seluruh transaksi reguler harian, nilai tagihan inklusif PPN per baris wajib bulat **kelipatan ratusan Rupiah**:
     `(DPP_Baris + PPN_Baris) % 100 == 0` dimana `PPN_Baris = ROUND(Tarif_PPN × DPP_Baris, 0)` (menggunakan *half-away-from-zero* identik rumus `ROUND` Excel).
   - Karena angka SPT Masa PPN bulanan umumnya memuat angka satuan Rupiah tidak bulat (serta selisih pembulatan e-Faktur Digunggung beberapa Rupiah dari `Tarif_PPN × Total_DPP`), isolasi penyesuaian non-kelipatan 100 **hanya pada tepat 1 Invoice Penutup (*Closing Invoice*)** di hari kerja terakhir setiap bulan menggunakan item tereservasi (`reserved_closing`) yang tidak dijual pada invoice lain di hari tersebut.

5. **Konsistensi 1 Harga per Barang per Hari**:
   - **DILARANG** menjual kode barang yang sama dengan harga satuan yang berbeda pada tanggal yang sama. Tetapkan tabel harga harian (`day_prices[kode]`) di awal hari kerja dan gunakan secara konsisten sepanjang hari tersebut.

6. **Anti Jual Rugi terhadap HPP Moving Average Harian (`Harga Jual > HPP`)**:
   - Pada setiap tanggal transaksi, hitung HPP berjalan per unit menggunakan metode **Perpetual Moving Average**:
     `HPP_Unit_Hari_Ini = Nilai_Saldo_Persediaan / Qty_Saldo_Persediaan`.
   - Harga jual satuan (`Exclude PPN`) wajib selalu lebih besar dari HPP hari tersebut (`Harga_Jual >= floor(HPP) + 1`, dan khusus barang ber-HPP sangat kecil `< Rp 100`, harga jual satuan minimal di atas `Rp 100`).

7. **Prioritas Pengurasan Stok Awal (`JT00`) Habis `< 6 Bulan`**:
   - Walaupun nilai HPP dihitung secara *Perpetual Moving Average*, atribusi fisik kolom `LOKASI` (`00_<TAHUN>` untuk `JT00`, dan lokasi gudang/toko untuk `JT01`) dikelola dengan antrean **FIFO per batch lokasi** tanpa mencampur dua lokasi dalam satu baris transaksi.
   - Berikan bobot prioritas tinggi pada Bulan 1 s.d. Bulan 5 (serta sapu bersih ekor stok *force-clear* di Bulan 5) agar **100% kuantitas `JT00` habis terjual sebelum 6 bulan**—sehingga Persediaan Akhir 31 Desember murni berasal dari sisa pembelian `JT01` tahun berjalan.

8. **Kurva Margin Wajar & Penguncian Eksak Akhir Tahun (*Meet-in-the-Middle*)**:
   - Terapkan kurva markup bertingkat sesuai kewajaran bisnis ritel (produk murah bermargin persentase lebih tinggi, produk mahal bermargin lebih tipis) dengan pengali skala dinamis (*dynamic HPP controller*) agar rata-rata tertimbang GPM tahunan tepat mengarah ke target Laporan Keuangan (misal GPM `± 5%`).
   - Pada hari kerja terakhir bulan Desember, jalankan algoritma **Decoupled Two-Step Exact Closure (Meet-in-the-Middle / MITM)** atas item ber-HPP desimal + 1 *anchor item* (`Qty = 1`) sehingga:
     - **Selisih DPP & PPN terhadap 12 Masa SPT Masa PPN = `Rp 0`**
     - **Selisih Nilai Persediaan Akhir 31 Desember terhadap SPT Tahunan PPh Badan `< Rp 1` (`Rp 0` setelah pembulatan Rupiah penuh)**

Gunakan mesin generator terparametrisasi [scripts/jt02_retail_generator.py](scripts/jt02_retail_generator.py) dan panduan konfigurasi di [references/panduan-teknis-jtmade.md](references/panduan-teknis-jtmade.md).

---

### Tahap 3: Penulisan Workbook, Sheet Rekonsiliasi & Validasi 9 Titik

1. **Backup Wajib Sebelum Penulisan**:
   - Buat salinan cadangan file asli (`backup_before_jt02_<nama_file>.xlsx`) sebelum menulis perubahan ke workbook utama.
2. **Pembersihan & Penulisan Sheet `trx_DTL`**:
   - Pertahankan baris header asli dan lebar kolom `trx_DTL`.
   - Bersihkan pembungkus `ArrayFormula` pada sheet `REKAP_SPTPPN` (jika ada) agar rumus `SUMIFS` dievaluasi normal oleh Microsoft Excel.
   - Tulis baris secara berurutan tanpa celah baris kosong: `JT00` → `JT01` (hasil `_CCH`) → `JT02` (`KD_JNS="JT02"`, `STATUS BARANG="BKP"`, `OF="OP-DGG"`, mitra `"UMUM"`, lokasi kota klien, NPWP `"00.000.000.0-000.000"` / `"0000000000000000"`).
3. **Pembuatan 2 Sheet Kertas Kerja Pembuktian Audit**:
   - **`PERBANDINGAN_SPT_JT02`**: Memuat tabel perbandingan 12 Masa PPN menggunakan rumus live `=SUMIFS(...)` ke `trx_DTL` (menampilkan Selisih DPP = `0` dan Selisih PPN = `0`), identifikasi 12 Invoice Penutup, tabel rekonsiliasi Persediaan Awal + Pembelian − Persediaan Akhir = HPP vs SPT Tahunan PPh Badan, serta catatan transparan atas setiap anomali data sumber yang ditemukan dan diperbaiki.
   - **`LAPSTOK_AVG_<TAHUN>`**: Memuat tabel mutasi 100% item barang (*Stok Awal, Pembelian, Penjualan, Stok Akhir Unit, HPP Akhir Average, Nilai Stok Akhir, HPP Penjualan, DPP Penjualan, dan Margin %*) dengan rumus live yang membuktikan nilai Persediaan Akhir cocok tepat ke SPT Tahunan.
4. **Daftar Periksa Verifikasi 9 Titik (*Mandatory Post-Write Audit*)**:
   Setiap eksekusi wajib diverifikasi secara terprogram sebelum diserahkan ke pengguna:
   - [x] File `.xlsx` lulus uji integritas ZIP & XML (`zipfile.testzip() is None`).
   - [x] Selisih DPP & PPN per masa terhadap 12 SPT Masa PPN = `Rp 0`.
   - [x] Selisih Nilai Persediaan Akhir Average terhadap SPT Tahunan PPh Badan `< Rp 1`.
   - [x] Tidak ada saldo kuantitas maupun nilai persediaan negatif pada tanggal manapun (`Zero Negative Stock`).
   - [x] Sisa kuantitas Stok Awal (`JT00`) pada akhir Bulan ke-5 dan 31 Desember = `0 unit`.
   - [x] Setiap kode barang hanya memiliki tepat 1 harga jual satuan pada hari yang sama.
   - [x] Seluruh baris `JT02` memiliki `Harga Satuan > HPP Moving Average` pada tanggal penjualannya (`Zero Loss Sale`).
   - [x] Seluruh baris reguler berkelipatan `Rp 100` dengan nilai struk `Rp 100.000–500.000` (maksimal 1 struk penutup akhir bulan).
   - [x] `ID_TRANS_RKP` berformat serial harian urut tanpa duplikasi, dan `0` penjualan pada hari libur.

---

## 3. Referensi & Skrip Otomasi

- **Panduan Teknis, Skema JSON Konfigurasi & Penanganan Anomali Audit**: Baca [references/panduan-teknis-jtmade.md](references/panduan-teknis-jtmade.md)
- **Skrip Pencacahan Kemasan Besar ke `_CCH`**: Jalankan [scripts/cch_pack_splitter.py](scripts/cch_pack_splitter.py)
- **Skrip Generator Transaksi Ritel `JT02` & Rekonsiliasi Audit**: Jalankan [scripts/jt02_retail_generator.py](scripts/jt02_retail_generator.py)
