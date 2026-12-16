# AMA - Asisten Manajemen & Akuntan Pajak Indonesia (v1.3.0)

**Versi:** 1.3.0 (Format: [Nomor Release].[Major Update].[Minor Update])

Kumpulan *Agent Skills* profesional untuk konsultasi akuntansi dan perpajakan Indonesia berbasis regulasi termutakhir (pasca-UU Harmonisasi Peraturan Perpajakan / UU HPP, PMK 168/2023 TER PPh 21, PP 55/2022 UMKM, PMK 66/2023 Natura, UU KUP, dan Coretax DJP).

---

## 🚀 Daftar Slash Command / Triggers

| Perintah | Mode & Spesialisasi | Fokus Utama |
| :--- | :--- | :--- |
| **`/ama-simulasi`** | **Simulasi Laporan Keuangan** | Simulasi proyeksi Neraca & Laba Rugi seimbang berbasis 15 kelompok akun standar serta *trigger chaining*. |
| **`/ama update`** | **Pengecekan & Pembaruan Versi** | Cek ketersediaan rilis GitHub & update otomatis seluruh modul AMA jika disetujui. |
| **`/ama`** | **Konsultasi Pajak Umum** | Konsultasi umum, advisory strategi pajak, pemetaan kewajiban entitas baru, dan akuntansi pajak. |
| **`/ama-pph21`** | **PPh 21 & Ketenagakerjaan** | Komputasi TER bulanan (Kategori A, B, C), masa pajak terakhir (Desember), skema bukan pegawai, natura, bonus & THR. |
| **`/ama-badan`** | **PPh Badan & Rekonsiliasi** | Tarif PPh Badan 22%, fasilitas pengurangan tarif Pasal 31E UU PPh, koreksi fiskal positif & negatif, dan kompensasi rugi. |
| **`/ama-potput`** | **Withholding Tax (Pot/Put)** | Pemotongan/pemungutan PPh 23 (jasa, dividen, royalti), PPh Final 4(2) (sewa gedung, jasa konstruksi), PPh 22, PPh 26, dan e-Bupot Unifikasi. |
| **`/ama-ppn`** | **PPN & e-Faktur Coretax** | PPN 11%/12%, pengkreditan Pajak Masukan (PM) vs Pajak Keluaran (PK), faktur pajak, WAPU pemerintah/BUMN, dan SPT Masa PPN. |
| **`/ama-JTmade`** | **Generator Ritel `JT02`, `_CCH`, `DataJual` & `LapINV`** | Pencacahan barang grosir ke ritel (`_CCH`), generator penjualan ritel digunggung (`JT02`) dengan kurva GPM wajar (`3%–9%`) & Periodic HPP Satuan Bulat yang terkunci Rp 0 ke SPT Masa PPN & SPT Tahunan Badan, serta generator super-cepat OOXML Laporan Penjualan Harian Admin (`DataJual`) & Laporan Invoice Harian (`LapINV`). |
| **`/ama-umkm`** | **Skema Khusus UMKM** | PPh Final 0,5% PP 55/2022, threshold omzet Rp 500 juta bebas pajak untuk WPOP, dan batasan jangka waktu fasilitas. |
| **`/ama-review`** | **Audit & SP2DK Review** | Ekualisasi silang antar-SPT (Omzet vs PPN vs PPh Badan, Biaya vs Potput), deteksi potensi koreksi, dan penyusunan tanggapan SP2DK. |
| **`/ama-klien`** | **Manajemen Klien & Advisory Memo** | Profiling entitas/klien baru, penyusunan Tax Advisory Memo resmi untuk direksi/klien, serta pendampingan hearing SP2DK ke KPP. |
| **`/ama-help`** | **Pusat Bantuan & Direktori** | Panduan navigasi seluruh trigger, contoh prompt pemanggilan, dan fitur unggulan. |

---

## 🌟 Fitur Unggulan

1. **Prosedur Prioritas Pencegahan Pemeriksaan Pajak Klien (*Tax Audit Avoidance Priority*)**:
   Memprioritaskan strategi kepatuhan dan perencanaan pajak legal yang menjauhkan klien dari pemicu pemeriksaan pajak DJP (menghindari posisi SPT Lebih Bayar/restitusi tanpa kesiapan audit, menjaga rasio benchmark KLU/CTTOR, ekualisasi 100% sebelum pelaporan, serta menyelesaikan SP2DK tuntas sebelum SP2).
2. **Pengecekan Versi Otomatis & Pembaruan Mandiri (*Auto Version Check & Updater*)**:
   Setiap inisialisasi /ama, sistem secara otomatis memvalidasi versi terpasang terhadap rilis GitHub terbaru ([asconid/skills_ama](https://github.com/asconid/skills_ama)). Jika rilis baru tersedia, pengguna dapat menyetujui pembaruan instan (*one-click update*).
3. **Simulasi Laporan Keuangan 15 Kelompok Akun Baku**:
   Menyusun Laporan Posisi Keuangan (Neraca) dan Laba Rugi yang seimbang (*Total Aset = Total Kewajiban + Ekuitas*) dengan opsi sambungan langsung (*chaining*) ke modul pajak.
4. **Peringatan Otomatis Keterkaitan Lintas Pajak (*Cross-Tax Alert*)**:
   Jika suatu transaksi menyangkut jenis pajak lain di luar trigger yang dipanggil, AMA secara proaktif memberitahukan di awal respons.
5. **Peringatan Dini Sanksi & SP2DK (*Tax Penalty Early Warning*)**:
   Mendeteksi secara dini potensi penerbitan SP2DK dari KPP, denda administrasi Pasal 7 KUP, dan sanksi bunga per bulan UU HPP, serta memberikan rekomendasi perbaikan sebelum pemeriksaan.
6. **Komputasi Kertas Kerja Transparan & Jurnal Akuntansi**:
   Menyajikan langkah-langkah perhitungan secara detail (DPP, tarif, nilai pajak) serta ayat jurnal pembukuan (*Beban Pajak, Utang PPh, Kredit Pajak*).
7. **Kesiapan Sistem Coretax DJP**:
   Mendukung integrasi NIK/NITKU 16 digit, e-Bupot Unifikasi, dan e-Faktur Coretax.
8. **Inisialisasi Otomatis Struktur Arsip Klien (Single & Multi Client)**:
   Membangun struktur folder arsip kerja terstandarisasi (`Template_Struktur_client`) mencakup `00_Dokumen_Permanen`, administrasi kontrak, data mentah klien, kertas kerja akuntansi, arsip perpajakan, dan laporan final dengan panduan SOP file `keterangan.txt`. Langsung di root untuk mode *Single Client* atau langsung per folder `[nomor_urut]_[nama_klien]/` (tanpa folder pembungkus Klien/) untuk mode *Multi Client*.
9. **Ekspor Otomatis Laporan Keuangan ke CSV & PDF**:
   Setiap penyusunan simulasi maupun laporan keuangan klien secara otomatis menghasilkan berkas fisik `.csv` (tabel data terstruktur 15 kelompok akun baku) dan `.pdf` (dokumen cetak berstandar profesional via headless browser) lengkap dengan tautan dokumen langsung.
10. **Pencacahan Grosir (`_CCH`), Generator Ritel (`JT02`) & Pencetakan Cepat Paket Dokumen Pemeriksaan (`/ama-JTmade`)**:
   - Mengonversi unit pembelian kemasan besar/grosir (serta memecah faktur pembelian paket/gelondongan belum dirinci) ke satuan eceran berkode `_CCH` tanpa mengubah DPP/PPN Faktur Masukan.
   - Membangkitkan rincian penjualan ritel digunggung (`JT02` / `OP-DGG`) berseri harian dengan kurva kewajaran GPM per barang (`3%–9%`), perlindungan barang bermodal receh `< Rp 100/pcs`, serta penguncian `Rp 0` terhadap 12 Masa SPT Masa PPN dan Persediaan Akhir SPT Tahunan PPh Badan (mendukung penuh **Periodic Weighted Average HPP Satuan Bulat** maupun **Perpetual Moving Average**).
   - Dilengkapi 2 mesin *Direct OOXML Streaming* global untuk mencetak 12 file bulanan **Laporan Penjualan Harian Admin Toko** (`<PREFIX>_DataJual_B01..12<YYYY>.xlsx`) dalam `~15–20 detik` dan 12 file bulanan **Laporan Penjualan & PPN Keluaran Harian beserta Lampiran Faktur/Invoice Harian** (`<PREFIX>_LapINV_B01..12<YYYY>.xlsx`, lengkap dengan font barcode & page break 24 baris) dalam `< 1 menit` (menggantikan proses cetak VBA > 24 jam) serta validator wajib `validate_excel_integrity.py` (`xlNormalLoad`).

---

## 📁 Struktur Direktori

```text
├── .agent/skills/          # Format direktori skills untuk Google Antigravity & Gemini CLI
│   ├── ama/
│   ├── ama-badan/
│   ├── ama-JTmade/
│   ├── ama-help/
│   ├── ama-klien/
│   ├── ama-potput/
│   ├── ama-pph21/
│   ├── ama-ppn/
│   ├── ama-review/
│   ├── ama-simulasi/
│   ├── ama-umkm/
│   └── skill-creator/
├── .agents/skills/         # Format kompatibilitas multi-agent platform
└── README.md
```

---

## 📄 Lisensi
Hak Cipta © 2026 ASCON.

