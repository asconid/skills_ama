#!/usr/bin/env python3
"""
AMA-JTmade: Pencacahan Barang Kemasan Besar/Grosir ke Satuan Ritel (_CCH)
=========================================================================
Mengaudit dan mengonversi baris pembelian (JT01) maupun stok awal (JT00) yang masih
menggunakan kemasan besar/grosir menjadi satuan eceran berkode akhiran '_CCH' tanpa
mengubah nilai DPP maupun PPN sepeser pun (Zero DPP/PPN Drift).

Mendukung 2 sumber aturan pencacahan:
1. Sheet referensi laporan stok (--lapstok-xlsx & --lapstok-sheet) yang memuat kode '*_CCH'
   beserta kolom keterangan 'Pengali Nx'.
2. File pemetaan JSON (--mapping-json) berisi daftar kode asli -> {new_code, new_nama, new_satuan, multiplier}.
"""

import argparse
import json
import os
import re
import shutil
import sys
import openpyxl


def load_cch_from_lapstok(xlsx_path: str, sheet_name: str, start_row: int = 9) -> dict:
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    if sheet_name not in wb.sheetnames:
        wb.close()
        raise ValueError(f"Sheet '{sheet_name}' tidak ditemukan di {xlsx_path}. Pilihan: {wb.sheetnames}")
    ws = wb[sheet_name]
    cch_map = {}
    for r in ws.iter_rows(min_row=start_row, values_only=True):
        if not r or len(r) < 4 or not r[1]:
            continue
        kode = str(r[1]).strip()
        if kode.endswith("_CCH"):
            nama = str(r[2]).strip() if r[2] else ""
            satuan = str(r[3]).strip() if r[3] else "PCS"
            beli_ref = float(r[7]) if len(r) > 7 and isinstance(r[7], (int, float)) else None
            ket = str(r[12]).strip() if len(r) > 12 and r[12] else ""
            m = re.search(r"[Pp]engali\s+([0-9]+(?:\.[0-9]+)?)\s*[xX]?", ket)
            mult = float(m.group(1)) if m else 1.0
            base_code = kode[:-4]
            cch_map[base_code] = {
                "new_code": kode,
                "new_nama": nama,
                "new_satuan": satuan,
                "multiplier": mult,
                "ref_beli_qty": beli_ref,
            }
    wb.close()
    return cch_map


def load_cch_from_json(json_path: str) -> dict:
    with open(json_path, "r", encoding="utf-8-sig") as f:
        raw = json.load(f)
    cch_map = {}
    for base_code, info in raw.items():
        new_code = info.get("new_code") or f"{base_code}_CCH"
        cch_map[base_code] = {
            "new_code": new_code,
            "new_nama": info["new_nama"],
            "new_satuan": info.get("new_satuan", "PCS"),
            "multiplier": float(info["multiplier"]),
            "ref_beli_qty": info.get("ref_beli_qty"),
        }
    return cch_map


def apply_cch_split(
    db_xlsx: str,
    cch_map: dict,
    sheet_name: str = "trx_DTL",
    target_kinds: tuple = ("JT01",),
    sync_masbrg: bool = True,
    dry_run: bool = False,
):
    wb_val = openpyxl.load_workbook(db_xlsx, data_only=True, read_only=True)
    if sheet_name not in wb_val.sheetnames:
        wb_val.close()
        raise ValueError(f"Sheet '{sheet_name}' tidak ditemukan di {db_xlsx}")
    ws_val = wb_val[sheet_name]

    eval_rows = {}
    for r_idx, row in enumerate(ws_val.iter_rows(min_row=2, values_only=True), 2):
        kd_jns = str(row[3]).strip() if len(row) > 3 and row[3] else ""
        if not kd_jns:
            continue
        kd_brg = str(row[7]).strip() if len(row) > 7 and row[7] else ""
        if kd_jns in target_kinds and kd_brg in cch_map:
            eval_rows[r_idx] = {
                "kd_jns": kd_jns,
                "kd_brg": kd_brg,
                "harga": float(row[9] or 0),
                "jml": float(row[10] or 0),
                "tot_exppn": float(row[11] or 0),
                "dpp": float(row[13] or 0),
                "ppn": float(row[14] or 0),
            }
    wb_val.close()

    print(f"[INFO] Ditemukan {len(eval_rows)} baris {target_kinds} yang cocok dengan {len(cch_map)} aturan _CCH.")
    unit_sums = {k: 0.0 for k in cch_map}
    preview = []

    for r_idx, rd in sorted(eval_rows.items()):
        info = cch_map[rd["kd_brg"]]
        mult = info["multiplier"]
        new_hrg = rd["harga"] / mult if mult else rd["harga"]
        if abs(new_hrg - round(new_hrg)) < 1e-6:
            new_hrg = int(round(new_hrg))
        new_jml = rd["jml"] * mult
        if abs(new_jml - round(new_jml)) < 1e-6:
            new_jml = int(round(new_jml))
        unit_sums[rd["kd_brg"]] += float(new_jml)
        if len(preview) < 12:
            preview.append((r_idx, rd["kd_brg"], info["new_code"], info["new_satuan"], rd["jml"], new_jml, rd["harga"], new_hrg))

    for p in preview:
        print(f"  Baris {p[0]:4d}: {p[1]} -> {p[2]} ({p[3]}) | Qty: {p[4]} -> {p[5]} | Harga: {p[6]:,.2f} -> {p[7]:,.2f}")

    # Cek kesesuaian unit terhadap lapstok jika ada
    mismatches = 0
    for base_code, info in cch_map.items():
        ref_q = info.get("ref_beli_qty")
        if ref_q is not None and unit_sums[base_code] > 0:
            if abs(unit_sums[base_code] - float(ref_q)) > 1e-3:
                mismatches += 1
                print(f"  [WARN] Selisih unit {info['new_code']}: hasil cacah={unit_sums[base_code]:,.2f} vs acuan={ref_q:,.2f}")
    if mismatches == 0:
        print("[OK] Verifikasi total unit hasil pencacahan cocok 100% dengan referensi.")

    if dry_run:
        print("[DRY-RUN] Tidak ada perubahan yang ditulis ke file.")
        return

    backup_path = db_xlsx.replace(".xlsx", "_backup_before_cch.xlsx")
    if not os.path.exists(backup_path):
        shutil.copy2(db_xlsx, backup_path)
        print(f"[BACKUP] File cadangan disimpan di: {backup_path}")

    wb = openpyxl.load_workbook(db_xlsx, data_only=False)
    ws = wb[sheet_name]

    for r_idx, rd in sorted(eval_rows.items()):
        info = cch_map[rd["kd_brg"]]
        mult = info["multiplier"]
        new_hrg = rd["harga"] / mult if mult else rd["harga"]
        if abs(new_hrg - round(new_hrg)) < 1e-6:
            new_hrg = int(round(new_hrg))
        new_jml = rd["jml"] * mult
        if abs(new_jml - round(new_jml)) < 1e-6:
            new_jml = int(round(new_jml))

        ws.cell(r_idx, 5).value = info["new_satuan"]
        ws.cell(r_idx, 8).value = info["new_code"]
        ws.cell(r_idx, 9).value = info["new_nama"]
        ws.cell(r_idx, 10).value = new_hrg
        ws.cell(r_idx, 11).value = new_jml
        # Catatan penting: Kolom L (TOTAL_EXPPN), M (DISKON), N (DPP), dan O (PPN)
        # tidak diubah nilainya apabila berupa angka statis faktur masukan agar 0 Rp drift!

    if sync_masbrg and "masBRG" in wb.sheetnames:
        ws_brg = wb["masBRG"]
        existing_codes = set()
        last_brg_row = 4
        for r_i in range(5, ws_brg.max_row + 1):
            v = ws_brg.cell(r_i, 1).value
            if v:
                existing_codes.add(str(v).strip())
                last_brg_row = r_i
        added_brg = 0
        for base_code, info in sorted(cch_map.items()):
            if info["new_code"] not in existing_codes and unit_sums[base_code] > 0:
                last_brg_row += 1
                ws_brg.cell(last_brg_row, 1).value = info["new_code"]
                ws_brg.cell(last_brg_row, 2).value = info["new_nama"]
                ws_brg.cell(last_brg_row, 5).value = info["new_satuan"]
                ws_brg.cell(last_brg_row, 7).value = "BKP"
                ws_brg.cell(last_brg_row, 8).value = f"Hasil cacah dari {base_code} ({info['multiplier']:g}x)"
                existing_codes.add(info["new_code"])
                added_brg += 1
        if added_brg > 0:
            print(f"[OK] Menambahkan {added_brg} kode barang *_CCH baru ke sheet masBRG.")

    wb.calculation.fullCalcOnLoad = True
    wb.save(db_xlsx)
    wb.close()
    print(f"[SUCCESS] Pencacahan _CCH selesai diterapkan langsung ke '{sheet_name}' pada {db_xlsx}.")

    validator_py = os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "ama", "scripts", "validate_excel_integrity.py")
    )
    if os.path.exists(validator_py):
        import importlib.util
        spec = importlib.util.spec_from_file_location("validate_excel_integrity", validator_py)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        ok_xlsx = mod.validate_workbook(db_xlsx, resave_native=True)
        assert ok_xlsx, f"Validasi integritas Excel gagal pada {db_xlsx}!"


def main():
    parser = argparse.ArgumentParser(description="AMA-JTmade: Pencacahan Barang Kemasan Besar ke _CCH")
    parser.add_argument("--db-xlsx", required=True, help="Path ke workbook db_PPN target (.xlsx)")
    parser.add_argument("--sheet", default="trx_DTL", help="Nama sheet transaksi detail (default: trx_DTL)")
    parser.add_argument("--lapstok-xlsx", help="Path ke workbook referensi lapSTOK yang memuat item *_CCH")
    parser.add_argument("--lapstok-sheet", default="lapSTOK_2023_Pecah_CCH_Lengkap", help="Nama sheet referensi lapSTOK")
    parser.add_argument("--mapping-json", help="Alternatif: Path ke file JSON aturan konversi _CCH")
    parser.add_argument("--include-jt00", action="store_true", help="Ikut mencacah baris JT00 jika masih berkode dasar")
    parser.add_argument("--dry-run", action="store_true", help="Hanya simulasi & tampilkan pratinjau tanpa menulis file")
    args = parser.parse_args()

    if args.lapstok_xlsx:
        cch_map = load_cch_from_lapstok(args.lapstok_xlsx, args.lapstok_sheet)
    elif args.mapping_json:
        cch_map = load_cch_from_json(args.mapping_json)
    else:
        parser.error("Harap berikan salah satu dari --lapstok-xlsx atau --mapping-json")

    kinds = ("JT00", "JT01") if args.include_jt00 else ("JT01",)
    apply_cch_split(
        db_xlsx=args.db_xlsx,
        cch_map=cch_map,
        sheet_name=args.sheet,
        target_kinds=kinds,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
