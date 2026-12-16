#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AMA-JTmade Global High-Speed OOXML Generator:
Laporan Penjualan & PPN Keluaran Harian + Lampiran Faktur/Invoice Harian (12 File Bulanan)

Fitur Global:
- Membaca profil Wajib Pajak secara otomatis dari sheet `masCOM` pada `db_PPN`
  (`D4` Nama Perusahaan, `D5` Alamat, `D9` NPWP, `D15` Tahun Pajak, `D18` Inisial/Prefix)
  serta mendukung override penuh via CLI flags.
- Menggunakan teknik Direct OOXML Streaming (tanpa overhead COM/VBA Excel):
  mencetak 1 bulan (~12.000 invoice, 50+ sheets) hanya dalam ~3 detik,
  dan 12 bulan penuh (~140.000 invoice, 620 sheets) dalam < 1 menit!
- Menyalin penuh format standar SIAP (`styles.xml` termasuk font barcode `Free 3 of 9 Extended`,
  `theme1.xml`, `printerSettings`, `Print_Area`, `Print_Titles`, merge cells, dan manual `rowBreaks`
  setiap kelipatan 24 baris—mendukung pula invoice > 4 item secara adaptif).
"""

import argparse
import datetime
import math
import os
import re
import time
import uuid
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from xml.sax.saxutils import escape

MONTH_NAMES_ID = {
    1: "JANUARI",
    2: "FEBRUARI",
    3: "MARET",
    4: "APRIL",
    5: "MEI",
    6: "JUNI",
    7: "JULI",
    8: "AGUSTUS",
    9: "SEPTEMBER",
    10: "OKTOBER",
    11: "NOVEMBER",
    12: "DESEMBER",
}

EXCEL_EPOCH = datetime.date(1899, 12, 30)


def serial_to_date(serial_int: int) -> datetime.date:
    return EXCEL_EPOCH + datetime.timedelta(days=serial_int)


def format_title_company(name_upper: str) -> str:
    """Mengubah 'PT. TIGA PUTRA PLASINDO' -> 'PT. Tiga Putra Plasindo' untuk judul LapJUAL."""
    tokens = name_upper.strip().split()
    out = []
    for tok in tokens:
        clean = tok.rstrip(".")
        if clean.upper() in ("PT", "CV", "UD", "PD", "FA", "KJA", "KAP", "KSU", "KSP"):
            out.append(tok.upper())
        else:
            out.append(tok.capitalize())
    return " ".join(out)


class SharedStringTable:
    def __init__(self):
        self.str_to_idx = {}
        self.strings = []
        self.total_count = 0

    def get(self, s: str) -> int:
        self.total_count += 1
        idx = self.str_to_idx.get(s)
        if idx is None:
            idx = len(self.strings)
            self.str_to_idx[s] = idx
            self.strings.append(s)
        return idx

    def to_xml_bytes(self) -> bytes:
        parts = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n',
            f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="{self.total_count}" uniqueCount="{len(self.strings)}">',
        ]
        for s in self.strings:
            esc = escape(s)
            if s and (s[0] in (" ", "\t", "\n") or s[-1] in (" ", "\t", "\n") or "  " in s):
                parts.append(f'<si><t xml:space="preserve">{esc}</t></si>')
            else:
                parts.append(f"<si><t>{esc}</t></si>")
        parts.append("</sst>")
        return "".join(parts).encode("utf-8")


def load_ooxml_assets(template_xlsx: str | None = None) -> dict:
    """Memuat styles.xml, theme1.xml, dan printerSettings dari template Excel atau dari bundled assets skill."""
    if template_xlsx and os.path.isfile(template_xlsx):
        with zipfile.ZipFile(template_xlsx, "r") as z:
            names = set(z.namelist())
            ps1 = z.read("xl/printerSettings/printerSettings1.bin") if "xl/printerSettings/printerSettings1.bin" in names else None
            ps2 = z.read("xl/printerSettings/printerSettings2.bin") if "xl/printerSettings/printerSettings2.bin" in names else ps1
            return {
                "styles.xml": z.read("xl/styles.xml"),
                "theme1.xml": z.read("xl/theme/theme1.xml"),
                "ps_lap": ps1,
                "ps_inv": ps2,
            }

    script_dir = os.path.dirname(os.path.abspath(__file__))
    assets_dir = os.path.normpath(os.path.join(script_dir, "..", "assets", "lap_inv_ooxml"))
    with open(os.path.join(assets_dir, "styles.xml"), "rb") as f:
        styles_bytes = f.read()
    with open(os.path.join(assets_dir, "theme1.xml"), "rb") as f:
        theme_bytes = f.read()
    ps_lap_path = os.path.join(assets_dir, "printerSettings_lap.bin")
    ps_inv_path = os.path.join(assets_dir, "printerSettings_inv.bin")
    ps_lap = open(ps_lap_path, "rb").read() if os.path.isfile(ps_lap_path) else None
    ps_inv = open(ps_inv_path, "rb").read() if os.path.isfile(ps_inv_path) else None
    return {
        "styles.xml": styles_bytes,
        "theme1.xml": theme_bytes,
        "ps_lap": ps_lap,
        "ps_inv": ps_inv,
    }


def load_db_metadata_and_sales(
    db_xlsx: str,
    target_months: set[int] | None = None,
    override_year: int | None = None,
):
    """
    Streaming reader `masCOM` + `trx_DTL` langsung dari paket ZIP OpenXML.
    Mengembalikan (meta_dict, data_by_month).
    """
    with zipfile.ZipFile(db_xlsx, "r") as z:
        ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        wb_xml = ET.fromstring(z.read("xl/workbook.xml"))
        rels_xml = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rid_to_target = {r.attrib["Id"]: "xl/" + r.attrib["Target"].lstrip("/") for r in rels_xml}
        sheet_to_file = {}
        for sh in wb_xml.find("s:sheets", ns):
            rid = sh.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
            sheet_to_file[sh.attrib["name"]] = rid_to_target[rid]

        # 1. Stream sharedStrings.xml
        ss = []
        if "xl/sharedStrings.xml" in z.namelist():
            with z.open("xl/sharedStrings.xml") as f:
                for _, elem in ET.iterparse(f, events=("end",)):
                    if elem.tag.endswith("}si"):
                        ss.append("".join(t.text or "" for t in elem.iter() if t.tag.endswith("}t")))
                        elem.clear()

        # 2. Extract company profile from masCOM if present
        meta = {
            "company_upper": "PT. NAMA PERUSAHAAN",
            "company_title": "PT. Nama Perusahaan",
            "address": "ALAMAT PERUSAHAAN",
            "npwp": "00.000.000.0-000.000",
            "year": override_year or 2023,
            "prefix": "INV",
        }
        if "masCOM" in sheet_to_file:
            root_com = ET.fromstring(z.read(sheet_to_file["masCOM"]))
            d_cells = {}
            for row in root_com.findall(".//s:row", ns):
                rnum = int(row.attrib.get("r", "0"))
                if rnum > 25:
                    break
                for c in row:
                    if c.attrib.get("r") == f"D{rnum}":
                        v = c.find("s:v", ns)
                        if v is not None and v.text is not None:
                            d_cells[rnum] = ss[int(v.text)] if c.attrib.get("t") == "s" else v.text
            if 4 in d_cells and str(d_cells[4]).strip():
                cu = str(d_cells[4]).strip()
                meta["company_upper"] = cu.upper()
                meta["company_title"] = format_title_company(cu)
            if 5 in d_cells and str(d_cells[5]).strip():
                meta["address"] = str(d_cells[5]).strip()
            if 9 in d_cells and str(d_cells[9]).strip():
                meta["npwp"] = str(d_cells[9]).strip()
            if override_year is None and 15 in d_cells:
                try:
                    meta["year"] = int(float(str(d_cells[15]).strip()))
                except ValueError:
                    pass
            if 18 in d_cells and str(d_cells[18]).strip():
                meta["prefix"] = re.sub(r"[^A-Za-z0-9_-]", "", str(d_cells[18]).strip().upper())

        year = meta["year"]
        months = target_months or set(range(1, 13))

        valid_serials = {}
        d_cur = datetime.date(year, 1, 1)
        d_end = datetime.date(year, 12, 31)
        while d_cur <= d_end:
            if d_cur.month in months:
                ser = (d_cur - EXCEL_EPOCH).days
                valid_serials[ser] = (d_cur.month, d_cur)
            d_cur += datetime.timedelta(days=1)

        WANTED_COLS = {"B", "C", "D", "E", "G", "I", "J", "K", "L", "M", "N", "O", "R", "S", "T", "U"}
        data = {m: defaultdict(dict) for m in months}

        if "trx_DTL" not in sheet_to_file:
            raise RuntimeError("Sheet 'trx_DTL' tidak ditemukan pada file database PPN.")

        with z.open(sheet_to_file["trx_DTL"]) as f:
            for _, elem in ET.iterparse(f, events=("end",)):
                if not elem.tag.endswith("}row"):
                    continue
                if elem.attrib.get("r") == "1":
                    elem.clear()
                    continue

                vals = {}
                for c in elem:
                    ref = c.attrib["r"]
                    c0, c1 = ref[0], ref[1]
                    col = c0 if c1.isdigit() else c0 + c1
                    if col not in WANTED_COLS:
                        continue
                    ct = c.attrib.get("t")
                    for sub in c:
                        if sub.tag.endswith("}v") and sub.text is not None:
                            vals[col] = ss[int(sub.text)] if ct == "s" else sub.text
                            break

                if vals.get("D") == "JT02":
                    ser_raw = vals.get("C")
                    if ser_raw is not None:
                        ser = int(float(ser_raw))
                        m_info = valid_serials.get(ser)
                        if m_info is not None:
                            m_num, _ = m_info
                            inv_id = vals["B"]
                            day_dict = data[m_num][ser]
                            inv_obj = day_dict.get(inv_id)
                            if inv_obj is None:
                                of_code = vals.get("G", "OP-DGG")
                                fk_code = "FP-DGG" if of_code == "OP-DGG" else of_code
                                inv_obj = {
                                    "id": inv_id,
                                    "serial": ser,
                                    "fk": fk_code,
                                    "cust": vals.get("S", "UMUM") or "UMUM",
                                    "addr": vals.get("T", "BENGKULU") or "-",
                                    "npwp": vals.get("U", "00.000.000.0-000.000") or "00.000.000.0-000.000",
                                    "dpp": 0,
                                    "ppn": 0,
                                    "disc": 0,
                                    "exppn": 0,
                                    "tagihan": 0,
                                    "items": [],
                                }
                                day_dict[inv_id] = inv_obj

                            hrg_unit = int(round(float(vals.get("J", 0))))
                            qty = int(round(float(vals.get("K", 0))))
                            exppn = int(round(float(vals.get("L", 0))))
                            disc = int(round(float(vals.get("M", 0))))
                            dpp = int(round(float(vals.get("N", 0))))
                            ppn = int(round(float(vals.get("O", 0))))
                            tag = int(round(float(vals.get("R", 0))))

                            inv_obj["dpp"] += dpp
                            inv_obj["ppn"] += ppn
                            inv_obj["disc"] += disc
                            inv_obj["exppn"] += exppn
                            inv_obj["tagihan"] += tag
                            inv_obj["items"].append(
                                (
                                    vals.get("I", ""),
                                    vals.get("E", ""),
                                    qty,
                                    hrg_unit,
                                    exppn,
                                    disc,
                                    dpp,
                                )
                            )
                elem.clear()

    return meta, data


def build_lapjual_sheet_xml(
    serial: int,
    dt: datetime.date,
    invoices: list,
    company_title: str,
    sst: SharedStringTable,
    has_printer_settings: bool = True,
) -> tuple[bytes, int]:
    """Membangun XML worksheet `LapJUAL_DD-MM-YY` dan mengembalikan (xml_bytes, tot_row)."""
    s_comp = sst.get(company_title)
    s_title = sst.get("LAPORAN PENJUALAN DAN PPN KELUARAN")
    d_str = f"{dt.day:02d} {MONTH_NAMES_ID[dt.month]} {dt.year}"
    s_periode = sst.get(f"PERIODE {d_str} S.D. {d_str}")

    s_h_tgl = sst.get("TANGGAL")
    s_h_inv = sst.get("NO. INVOICE")
    s_h_fk = sst.get("FK")
    s_h_cust = sst.get("CUSTOMER")
    s_h_dpp = sst.get("JUMLAH JUAL/DPP (Rp)")
    s_h_ppn = sst.get("JUMLAH PPN (Rp)")
    s_h_tag = sst.get("JUMLAH TAGIHAN (Rp)")

    n_inv = len(invoices)
    tot_row = 6 + n_inv
    uid = "{" + str(uuid.uuid4()).upper() + "}"

    out = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'mc:Ignorable="x14ac xr xr2 xr3" '
        'xmlns:x14ac="http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac" '
        'xmlns:xr="http://schemas.microsoft.com/office/spreadsheetml/2014/revision" '
        'xmlns:xr2="http://schemas.microsoft.com/office/spreadsheetml/2015/revision2" '
        f'xmlns:xr3="http://schemas.microsoft.com/office/spreadsheetml/2016/revision3" xr:uid="{uid}">',
        '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>',
        f'<dimension ref="B1:H{tot_row}"/>',
        '<sheetViews><sheetView workbookViewId="0"/></sheetViews>',
        '<sheetFormatPr defaultRowHeight="15"/>',
        '<cols>'
        '<col min="1" max="1" width="3.5703125" customWidth="1"/>'
        '<col min="2" max="2" width="13.7109375" customWidth="1"/>'
        '<col min="3" max="3" width="23.7109375" customWidth="1"/>'
        '<col min="4" max="4" width="8.7109375" customWidth="1"/>'
        '<col min="5" max="5" width="11.7109375" customWidth="1"/>'
        '<col min="6" max="8" width="19.7109375" customWidth="1"/>'
        '</cols>',
        "<sheetData>",
        f'<row r="1" spans="2:8" ht="15.75"><c r="B1" s="16" t="s"><v>{s_comp}</v></c></row>',
        f'<row r="2" spans="2:8" ht="15.75"><c r="B2" s="16" t="s"><v>{s_title}</v></c></row>',
        f'<row r="3" spans="2:8"><c r="B3" s="17" t="s"><v>{s_periode}</v></c></row>',
        f'<row r="5" spans="2:8" ht="30">'
        f'<c r="B5" s="5" t="s"><v>{s_h_tgl}</v></c>'
        f'<c r="C5" s="5" t="s"><v>{s_h_inv}</v></c>'
        f'<c r="D5" s="5" t="s"><v>{s_h_fk}</v></c>'
        f'<c r="E5" s="5" t="s"><v>{s_h_cust}</v></c>'
        f'<c r="F5" s="6" t="s"><v>{s_h_dpp}</v></c>'
        f'<c r="G5" s="6" t="s"><v>{s_h_ppn}</v></c>'
        f'<c r="H5" s="6" t="s"><v>{s_h_tag}</v></c>'
        f"</row>",
    ]

    sum_dpp = sum_ppn = sum_tag = 0
    for idx, inv in enumerate(invoices):
        r = 6 + idx
        s_id = sst.get(inv["id"])
        s_fk = sst.get(inv["fk"])
        s_cu = sst.get(inv["cust"])
        dpp, ppn, tag = inv["dpp"], inv["ppn"], inv["tagihan"]
        sum_dpp += dpp
        sum_ppn += ppn
        sum_tag += tag
        sb, sc, sf = ("7", "8", "9") if idx == 0 else ("10", "11", "12")
        out.append(
            f'<row r="{r}" spans="2:8">'
            f'<c r="B{r}" s="{sb}"><v>{serial}</v></c>'
            f'<c r="C{r}" s="{sc}" t="s"><v>{s_id}</v></c>'
            f'<c r="D{r}" s="{sc}" t="s"><v>{s_fk}</v></c>'
            f'<c r="E{r}" s="{sc}" t="s"><v>{s_cu}</v></c>'
            f'<c r="F{r}" s="{sf}"><v>{dpp}</v></c>'
            f'<c r="G{r}" s="{sf}"><v>{ppn}</v></c>'
            f'<c r="H{r}" s="{sf}"><v>{tag}</v></c>'
            f"</row>"
        )

    s_tot_lbl = sst.get("TOTAL PENJUALAN DAN PPN KELUARAN")
    out.append(
        f'<row r="{tot_row}" spans="2:8">'
        f'<c r="B{tot_row}" s="1" t="s"><v>{s_tot_lbl}</v></c>'
        f'<c r="C{tot_row}" s="2"/>'
        f'<c r="D{tot_row}" s="2"/>'
        f'<c r="E{tot_row}" s="3"/>'
        f'<c r="F{tot_row}" s="4"><v>{sum_dpp}</v></c>'
        f'<c r="G{tot_row}" s="4"><v>{sum_ppn}</v></c>'
        f'<c r="H{tot_row}" s="4"><v>{sum_tag}</v></c>'
        f"</row>"
    )

    rid_attr = ' r:id="rId1"' if has_printer_settings else ""
    out.append(
        f"</sheetData>"
        f'<mergeCells count="1"><mergeCell ref="B{tot_row}:E{tot_row}"/></mergeCells>'
        f'<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>'
        f'<pageSetup fitToHeight="0" orientation="portrait"{rid_attr}/>'
        f"</worksheet>"
    )
    return "".join(out).encode("utf-8"), tot_row


def build_inv_sheet_xml(
    serial: int,
    invoices: list,
    company_upper: str,
    company_addr: str,
    company_npwp: str,
    sst: SharedStringTable,
    min_item_slots: int = 4,
    has_printer_settings: bool = True,
) -> bytes:
    """
    Membangun XML worksheet `INV_DD-MM-YY`.
    Standar blok faktur: 24 baris untuk <= 4 item (slot item minimal 4 baris).
    Jika terdapat faktur > 4 item (misal Invoice Penutup dengan 7 item MITM),
    jumlah slot item otomatis menyesuaikan `max(min_item_slots, len(items))` dan page break tetap presisi!
    """
    uid = "{" + str(uuid.uuid4()).upper() + "}"
    npwp_line = f"NPWP   :  {company_npwp}"

    # Pre-calculate total height for dimension ref
    cur_base = 0
    for idx, inv in enumerate(invoices):
        slots = max(min_item_slots, len(inv["items"]))
        blk_height = 20 + slots  # 10 header + slots + 7 footer + 3 blank gap rows (24 when slots==4)
        if idx == len(invoices) - 1:
            last_row = cur_base + 17 + slots  # row 21 when slots==4
        cur_base += blk_height

    out = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'mc:Ignorable="x14ac xr xr2 xr3" '
        'xmlns:x14ac="http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac" '
        'xmlns:xr="http://schemas.microsoft.com/office/spreadsheetml/2014/revision" '
        'xmlns:xr2="http://schemas.microsoft.com/office/spreadsheetml/2015/revision2" '
        f'xmlns:xr3="http://schemas.microsoft.com/office/spreadsheetml/2016/revision3" xr:uid="{uid}">',
        '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>',
        f'<dimension ref="A1:J{last_row}"/>',
        '<sheetViews><sheetView workbookViewId="0"/></sheetViews>',
        '<sheetFormatPr defaultRowHeight="6.75"/>',
        '<cols>'
        '<col min="1" max="1" width="11.85546875" style="18" customWidth="1"/>'
        '<col min="2" max="2" width="1.140625" style="18" customWidth="1"/>'
        '<col min="3" max="3" width="30.42578125" style="18" customWidth="1"/>'
        '<col min="4" max="4" width="7.28515625" style="18" customWidth="1"/>'
        '<col min="5" max="5" width="9.140625" style="18"/>'
        '<col min="6" max="6" width="9.85546875" style="18" customWidth="1"/>'
        '<col min="7" max="7" width="1.28515625" style="18" customWidth="1"/>'
        '<col min="8" max="8" width="12" style="18" customWidth="1"/>'
        '<col min="9" max="9" width="12.28515625" style="18" customWidth="1"/>'
        '<col min="10" max="10" width="19.7109375" style="18" customWidth="1"/>'
        '<col min="11" max="16384" width="9.140625" style="18"/>'
        '</cols>',
        "<sheetData>",
    ]

    merges = []
    breaks = []
    b = 0
    n_inv = len(invoices)

    for idx, inv in enumerate(invoices):
        items = inv["items"]
        n_items = len(items)
        slots = max(min_item_slots, n_items)
        blk_height = 20 + slots

        r1, r2, r3, r4, r5, r6, r7, r8, r9, r10 = (
            b + 1, b + 2, b + 3, b + 4, b + 5, b + 6, b + 7, b + 8, b + 9, b + 10
        )

        s_comp = sst.get(company_upper)
        s_addr_co = sst.get(company_addr)
        s_npwp_co = sst.get(npwp_line)
        s_inv_bar = sst.get(inv["id"])
        s_lbl_nf = sst.get("No.  Faktur")
        s_colon1 = sst.get(":")
        s_inv_no = sst.get(inv["id"])
        s_lbl_plg = sst.get("Nama/ID Pelanggan")
        s_val_plg = sst.get(f": {inv['cust']}/{inv['npwp']}")
        s_lbl_tgl = sst.get("Tanggal")
        s_colon2 = sst.get(":")
        s_lbl_alm = sst.get("Alamat")
        s_val_alm = sst.get(f": {inv['addr']}")
        s_fp_tit = sst.get("FAKTUR PENJUALAN")

        s_th_no = sst.get("NO. URUT")
        s_th_nm = sst.get("NAMA BARANG")
        s_th_st = sst.get("SATUAN")
        s_th_jm = sst.get("JUMLAH BARANG")
        s_th_hu = sst.get("HRG JUAL /UNIT (Rp)")
        s_th_hj = sst.get("HARGA JUAL (Rp)")
        s_th_dc = sst.get("DISC (Rp)")
        s_th_th = sst.get("TOTAL HARGA (Rp)")

        out.append(
            f'<row r="{r1}" spans="1:10" ht="15.75"><c r="A{r1}" s="19" t="s"><v>{s_comp}</v></c><c r="B{r1}" s="19"/><c r="C{r1}" s="19"/><c r="D{r1}" s="19"/><c r="E{r1}" s="19"/><c r="F{r1}" s="19"/><c r="G{r1}" s="19"/><c r="H{r1}" s="19"/><c r="I{r1}" s="20"/><c r="J{r1}" s="20"/></row>'
            f'<row r="{r2}" spans="1:10" ht="12"><c r="A{r2}" s="21" t="s"><v>{s_addr_co}</v></c><c r="B{r2}" s="21"/><c r="C{r2}" s="21"/><c r="D{r2}" s="21"/><c r="E{r2}" s="21"/><c r="F{r2}" s="21"/><c r="G{r2}" s="21"/><c r="H{r2}" s="21"/><c r="I{r2}" s="20"/><c r="J{r2}" s="20"/></row>'
            f'<row r="{r3}" spans="1:10" ht="12"><c r="A{r3}" s="21" t="s"><v>{s_npwp_co}</v></c><c r="B{r3}" s="21"/><c r="C{r3}" s="21"/><c r="D{r3}" s="21"/><c r="E{r3}" s="21"/><c r="F{r3}" s="21"/><c r="G{r3}" s="21"/><c r="H{r3}" s="21"/><c r="I{r3}" s="21"/><c r="J{r3}" s="21"/></row>'
            f'<row r="{r4}" spans="1:10"><c r="A{r4}" s="22" t="s"><v>{s_inv_bar}</v></c><c r="B{r4}" s="23"/><c r="C{r4}" s="24"/><c r="D{r4}" s="23"/><c r="E{r4}" s="24"/><c r="F{r4}" s="25"/><c r="G{r4}" s="26"/><c r="H{r4}" s="26"/><c r="I{r4}" s="24"/><c r="J{r4}" s="26"/></row>'
            f'<row r="{r5}" spans="1:10" ht="15"><c r="A{r5}" s="27" t="s"><v>{s_lbl_nf}</v></c><c r="B{r5}" s="28" t="s"><v>{s_colon1}</v></c><c r="C{r5}" s="29" t="s"><v>{s_inv_no}</v></c><c r="D{r5}" s="28"/><c r="E{r5}" s="30"/><c r="F{r5}" s="31" t="s"><v>{s_lbl_plg}</v></c><c r="G{r5}" s="28"/><c r="H{r5}" s="27"/><c r="I{r5}" s="28" t="s"><v>{s_val_plg}</v></c><c r="J{r5}" s="28"/></row>'
            f'<row r="{r6}" spans="1:10" ht="15"><c r="A{r6}" s="27" t="s"><v>{s_lbl_tgl}</v></c><c r="B{r6}" s="28" t="s"><v>{s_colon2}</v></c><c r="C{r6}" s="32"><v>{serial}</v></c><c r="D{r6}" s="28"/><c r="E{r6}" s="30"/><c r="F{r6}" s="31" t="s"><v>{s_lbl_alm}</v></c><c r="G{r6}" s="28"/><c r="H{r6}" s="27"/><c r="I{r6}" s="28" t="s"><v>{s_val_alm}</v></c><c r="J{r6}" s="28"/></row>'
            f'<row r="{r7}" spans="1:10"><c r="A{r7}" s="33"/><c r="B{r7}" s="33"/><c r="C{r7}" s="33"/><c r="D{r7}" s="33"/><c r="E{r7}" s="33"/><c r="F{r7}" s="33"/><c r="G{r7}" s="33"/><c r="H{r7}" s="33"/><c r="I{r7}" s="33"/><c r="J{r7}" s="33"/></row>'
            f'<row r="{r8}" spans="1:10" ht="15.75"><c r="A{r8}" s="20" t="s"><v>{s_fp_tit}</v></c><c r="B{r8}" s="20"/><c r="C{r8}" s="20"/><c r="D{r8}" s="20"/><c r="E{r8}" s="20"/><c r="F{r8}" s="20"/><c r="G{r8}" s="20"/><c r="H{r8}" s="20"/><c r="I{r8}" s="20"/><c r="J{r8}" s="20"/></row>'
            f'<row r="{r9}" spans="1:10"><c r="A{r9}" s="24"/><c r="B{r9}" s="24"/><c r="C{r9}" s="24"/><c r="D{r9}" s="24"/><c r="E{r9}" s="24"/><c r="F{r9}" s="24"/><c r="G{r9}" s="24"/><c r="H{r9}" s="24"/><c r="I{r9}" s="24"/><c r="J{r9}" s="24"/></row>'
            f'<row r="{r10}" spans="1:10" ht="25.5"><c r="A{r10}" s="34" t="s"><v>{s_th_no}</v></c><c r="B{r10}" s="35" t="s"><v>{s_th_nm}</v></c><c r="C{r10}" s="35"/><c r="D{r10}" s="36" t="s"><v>{s_th_st}</v></c><c r="E{r10}" s="36" t="s"><v>{s_th_jm}</v></c><c r="F{r10}" s="36" t="s"><v>{s_th_hu}</v></c><c r="G{r10}" s="35" t="s"><v>{s_th_hj}</v></c><c r="H{r10}" s="35"/><c r="I{r10}" s="36" t="s"><v>{s_th_dc}</v></c><c r="J{r10}" s="37" t="s"><v>{s_th_th}</v></c></row>'
        )

        for slot in range(slots):
            rr = b + 11 + slot
            if slot == 0:
                sa, sb_c, sc_f, sd_f, sc_e, sd_e, se, sf, sh, sj = "38", "39", "40", "41", "40", "41", "42", "43", "44", "45"
            elif slot < slots - 1:
                sa, sb_c, sc_f, sd_f, sc_e, sd_e, se, sf, sh, sj = "46", "47", "48", "49", "54", "55", "50", "51", "52", "53"
            else:
                sa, sb_c, sc_f, sd_f, sc_e, sd_e, se, sf, sh, sj = "56", "57", "95", "96", "58", "59", "60", "61", "62", "63"

            if slot < n_items:
                nm, sat, qty, hrg_u, exppn, disc, dpp = items[slot]
                s_nm = sst.get(nm)
                s_st = sst.get(sat)
                out.append(
                    f'<row r="{rr}" spans="1:10" ht="12.75">'
                    f'<c r="A{rr}" s="{sa}"><v>{slot + 1}</v></c>'
                    f'<c r="B{rr}" s="{sb_c}"/>'
                    f'<c r="C{rr}" s="{sc_f}" t="s"><v>{s_nm}</v></c>'
                    f'<c r="D{rr}" s="{sd_f}" t="s"><v>{s_st}</v></c>'
                    f'<c r="E{rr}" s="{se}"><v>{qty}</v></c>'
                    f'<c r="F{rr}" s="{sf}"><v>{hrg_u}</v></c>'
                    f'<c r="G{rr}" s="{sb_c}"/>'
                    f'<c r="H{rr}" s="{sh}"><v>{exppn}</v></c>'
                    f'<c r="I{rr}" s="{sf}"><v>{disc}</v></c>'
                    f'<c r="J{rr}" s="{sj}"><v>{dpp}</v></c>'
                    f"</row>"
                )
            else:
                out.append(
                    f'<row r="{rr}" spans="1:10" ht="12.75">'
                    f'<c r="A{rr}" s="{sa}"/>'
                    f'<c r="B{rr}" s="{sb_c}"/>'
                    f'<c r="C{rr}" s="{sc_e}"/>'
                    f'<c r="D{rr}" s="{sd_e}"/>'
                    f'<c r="E{rr}" s="{se}"/>'
                    f'<c r="F{rr}" s="{sf}"/>'
                    f'<c r="G{rr}" s="{sb_c}"/>'
                    f'<c r="H{rr}" s="{sh}"/>'
                    f'<c r="I{rr}" s="{sf}"/>'
                    f'<c r="J{rr}" s="{sj}"/>'
                    f"</row>"
                )

        f_base = b + 11 + slots
        r15, r16, r17, r18, r19, r20, r21 = (
            f_base, f_base + 1, f_base + 2, f_base + 3, f_base + 4, f_base + 5, f_base + 6
        )

        s_jml_rp = sst.get("Jumlah (Rp)")
        s_jml_it = sst.get("Jumlah Item")
        s_c16 = sst.get(":")
        s_it_txt = sst.get("item")
        s_hj_lbl = sst.get("Harga Jual")
        s_c17 = sst.get(":")
        s_claim = sst.get(
            "BARANG TELAH DITERIMA DENGAN BAIK DAN CUKUP, CLAIM KESALAHAN SETELAH  PENGIRIMAN TIDAK DITERIMA, PEMBAYARAN SAH DGN  FAKTUR ASLI"
        )
        s_dc_lbl = sst.get("Dikurangi Disc.")
        s_c18 = sst.get(":")
        s_ppn_lbl = sst.get("Ditambah PPN")
        s_c19 = sst.get(":")
        s_tag_lbl = sst.get("TOTAL TAGIHAN")
        s_c20 = sst.get(":")

        tot_exppn = inv["exppn"]
        tot_disc = inv["disc"]
        tot_dpp = inv["dpp"]
        tot_ppn = inv["ppn"]
        tot_tag = inv["tagihan"]

        out.append(
            f'<row r="{r15}" spans="1:10" ht="12.75"><c r="A{r15}" s="64" t="s"><v>{s_jml_rp}</v></c><c r="B{r15}" s="65"/><c r="C{r15}" s="65"/><c r="D{r15}" s="65"/><c r="E{r15}" s="65"/><c r="F{r15}" s="66"/><c r="G{r15}" s="67"/><c r="H{r15}" s="68"><v>{tot_exppn}</v></c><c r="I{r15}" s="69"><v>{tot_disc}</v></c><c r="J{r15}" s="70"><v>{tot_dpp}</v></c></row>'
            f'<row r="{r16}" spans="1:10" ht="15"><c r="A{r16}" s="30"/><c r="B{r16}" s="30"/><c r="C{r16}" s="30"/><c r="D{r16}" s="30"/><c r="E{r16}" s="30" t="s"><v>{s_jml_it}</v></c><c r="F{r16}" s="30"/><c r="G{r16}" s="30" t="s"><v>{s_c16}</v></c><c r="H{r16}" s="30"><v>{n_items}</v></c><c r="I{r16}" s="71" t="s"><v>{s_it_txt}</v></c><c r="J{r16}" s="30"/></row>'
            f'<row r="{r17}" spans="1:10" ht="15"><c r="A{r17}" s="72"/><c r="B{r17}" s="73"/><c r="C{r17}" s="73"/><c r="D{r17}" s="74"/><c r="E{r17}" s="75" t="s"><v>{s_hj_lbl}</v></c><c r="F{r17}" s="75"/><c r="G{r17}" s="76" t="s"><v>{s_c17}</v></c><c r="H{r17}" s="77"><v>{tot_exppn}</v></c><c r="I{r17}" s="77"/><c r="J{r17}" s="30"/></row>'
            f'<row r="{r18}" spans="1:10" ht="15"><c r="A{r18}" s="78" t="s"><v>{s_claim}</v></c><c r="B{r18}" s="79"/><c r="C{r18}" s="80"/><c r="D{r18}" s="81"/><c r="E{r18}" s="75" t="s"><v>{s_dc_lbl}</v></c><c r="F{r18}" s="75"/><c r="G{r18}" s="76" t="s"><v>{s_c18}</v></c><c r="H{r18}" s="77"><v>{tot_disc}</v></c><c r="I{r18}" s="77"/><c r="J{r18}" s="30"/></row>'
            f'<row r="{r19}" spans="1:10" ht="15"><c r="A{r19}" s="82"/><c r="B{r19}" s="83"/><c r="C{r19}" s="84"/><c r="D{r19}" s="81"/><c r="E{r19}" s="85" t="s"><v>{s_ppn_lbl}</v></c><c r="F{r19}" s="85"/><c r="G{r19}" s="86" t="s"><v>{s_c19}</v></c><c r="H{r19}" s="87"><v>{tot_ppn}</v></c><c r="I{r19}" s="87"/><c r="J{r19}" s="30"/></row>'
            f'<row r="{r20}" spans="1:10" ht="15.75" thickBot="1"><c r="A{r20}" s="88"/><c r="B{r20}" s="89"/><c r="C{r20}" s="90"/><c r="D{r20}" s="81"/><c r="E{r20}" s="91" t="s"><v>{s_tag_lbl}</v></c><c r="F{r20}" s="92"/><c r="G{r20}" s="93" t="s"><v>{s_c20}</v></c><c r="H{r20}" s="94"><v>{tot_tag}</v></c><c r="I{r20}" s="94"/><c r="J{r20}" s="30"/></row>'
            f'<row r="{r21}" spans="1:10" ht="7.5" thickTop="1"/>'
        )

        merges.append(
            f'<mergeCell ref="I{r1}:J{r2}"/>'
            f'<mergeCell ref="A{r8}:J{r8}"/>'
            f'<mergeCell ref="B{r10}:C{r10}"/>'
            f'<mergeCell ref="G{r10}:H{r10}"/>'
            f'<mergeCell ref="A{r15}:F{r15}"/>'
            f'<mergeCell ref="E{r17}:F{r17}"/>'
            f'<mergeCell ref="H{r17}:I{r17}"/>'
            f'<mergeCell ref="A{r18}:C{r20}"/>'
            f'<mergeCell ref="E{r18}:F{r18}"/>'
            f'<mergeCell ref="H{r18}:I{r18}"/>'
            f'<mergeCell ref="E{r19}:F{r19}"/>'
            f'<mergeCell ref="H{r19}:I{r19}"/>'
            f'<mergeCell ref="E{r20}:F{r20}"/>'
            f'<mergeCell ref="H{r20}:I{r20}"/>'
        )

        b += blk_height
        if idx < n_inv - 1:
            breaks.append(f'<brk id="{b}" max="16383" man="1"/>')

    rid_attr = ' r:id="rId1"' if has_printer_settings else ""
    out.append("</sheetData>")
    out.append(f'<mergeCells count="{14 * n_inv}">{"".join(merges)}</mergeCells>')
    out.append(
        '<pageMargins left="0.39370078740157477" right="0.39370078740157477" '
        'top="0.39370078740157477" bottom="0.55118110236220463" '
        'header="0.31496062992125989" footer="0.31496062992125989"/>'
    )
    out.append(f'<pageSetup paperSize="9" scale="82" fitToHeight="0" orientation="portrait"{rid_attr}/>')
    if breaks:
        out.append(f'<rowBreaks count="{len(breaks)}" manualBreakCount="{len(breaks)}">{"".join(breaks)}</rowBreaks>')
    out.append("</worksheet>")
    return "".join(out).encode("utf-8")


def write_monthly_workbook(
    month: int,
    meta: dict,
    month_days_dict: dict,
    assets: dict,
    out_dir: str,
    min_item_slots: int = 4,
) -> dict:
    """Menulis file `<PREFIX>_LapINV_B<MM><YYYY>.xlsx` secara streaming ke ZipFile."""
    os.makedirs(out_dir, exist_ok=True)
    year = meta["year"]
    prefix = meta["prefix"]
    out_filename = f"{prefix}_LapINV_B{month:02d}{year}.xlsx"
    out_path = os.path.join(out_dir, out_filename)

    sst = SharedStringTable()
    sst.get("TOTAL PENJUALAN DAN PPN KELUARAN")

    sorted_serials = sorted(month_days_dict.keys())
    sheet_meta = []

    total_invoices = total_items = total_dpp = total_ppn = total_tagihan = 0
    has_ps_lap = assets.get("ps_lap") is not None
    has_ps_inv = assets.get("ps_inv") is not None

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("xl/styles.xml", assets["styles.xml"])
        zf.writestr("xl/theme/theme1.xml", assets["theme1.xml"])
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )

        sh_num = 0
        for ser in sorted_serials:
            dt = serial_to_date(ser)
            suffix = dt.strftime("%d-%m-%y")
            invoices = list(month_days_dict[ser].values())
            total_invoices += len(invoices)
            for inv in invoices:
                total_items += len(inv["items"])
                total_dpp += inv["dpp"]
                total_ppn += inv["ppn"]
                total_tagihan += inv["tagihan"]

            # 1. LapJUAL sheet
            sh_num += 1
            lap_name = f"LapJUAL_{suffix}"
            lap_bytes, tot_row = build_lapjual_sheet_xml(
                ser, dt, invoices, meta["company_title"], sst, has_printer_settings=has_ps_lap
            )
            zf.writestr(f"xl/worksheets/sheet{sh_num}.xml", lap_bytes)
            if has_ps_lap:
                zf.writestr(f"xl/printerSettings/printerSettings{sh_num}.bin", assets["ps_lap"])
                zf.writestr(
                    f"xl/worksheets/_rels/sheet{sh_num}.xml.rels",
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/printerSettings" Target="../printerSettings/printerSettings{sh_num}.bin"/>'
                    "</Relationships>",
                )
            sheet_meta.append((sh_num, lap_name, True, tot_row))

            # 2. INV sheet
            sh_num += 1
            inv_name = f"INV_{suffix}"
            inv_bytes = build_inv_sheet_xml(
                ser,
                invoices,
                meta["company_upper"],
                meta["address"],
                meta["npwp"],
                sst,
                min_item_slots=min_item_slots,
                has_printer_settings=has_ps_inv,
            )
            zf.writestr(f"xl/worksheets/sheet{sh_num}.xml", inv_bytes)
            if has_ps_inv:
                zf.writestr(f"xl/printerSettings/printerSettings{sh_num}.bin", assets["ps_inv"])
                zf.writestr(
                    f"xl/worksheets/_rels/sheet{sh_num}.xml.rels",
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/printerSettings" Target="../printerSettings/printerSettings{sh_num}.bin"/>'
                    "</Relationships>",
                )
            sheet_meta.append((sh_num, inv_name, False, 0))

        zf.writestr("xl/sharedStrings.xml", sst.to_xml_bytes())

        n_sheets = len(sheet_meta)
        rels_parts = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
        ]
        for idx1, _, _, _ in sheet_meta:
            rels_parts.append(
                f'<Relationship Id="rId{idx1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{idx1}.xml"/>'
            )
        rels_parts.append(
            f'<Relationship Id="rId{n_sheets + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>'
            f'<Relationship Id="rId{n_sheets + 2}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            f'<Relationship Id="rId{n_sheets + 3}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>"
        )
        zf.writestr("xl/_rels/workbook.xml.rels", "".join(rels_parts))

        sheets_xml = []
        print_areas_xml = []
        print_titles_xml = []
        for idx1, sname, is_lap, tot_row in sheet_meta:
            sheets_xml.append(f'<sheet name="{sname}" sheetId="{idx1 + 1}" r:id="rId{idx1}"/>')
            if is_lap:
                local_id = idx1 - 1
                print_areas_xml.append(
                    f'<definedName name="_xlnm.Print_Area" localSheetId="{local_id}">\'{sname}\'!$A$1:$H${tot_row + 1}</definedName>'
                )
                print_titles_xml.append(
                    f'<definedName name="_xlnm.Print_Titles" localSheetId="{local_id}">\'{sname}\'!$3:$5</definedName>'
                )

        wb_xml_str = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
            'mc:Ignorable="x15 xr xr6 xr10 xr2" '
            'xmlns:x15="http://schemas.microsoft.com/office/spreadsheetml/2010/11/main" '
            'xmlns:xr="http://schemas.microsoft.com/office/spreadsheetml/2014/revision" '
            'xmlns:xr6="http://schemas.microsoft.com/office/spreadsheetml/2016/revision6" '
            'xmlns:xr10="http://schemas.microsoft.com/office/spreadsheetml/2016/revision10" '
            'xmlns:xr2="http://schemas.microsoft.com/office/spreadsheetml/2015/revision2">'
            '<fileVersion appName="xl" lastEdited="7" lowestEdited="7" rupBuild="24332"/>'
            '<workbookPr defaultThemeVersion="166925"/>'
            '<bookViews><workbookView xWindow="-120" yWindow="-120" windowWidth="20730" windowHeight="11040"/></bookViews>'
            f'<sheets>{"".join(sheets_xml)}</sheets>'
            f'<definedNames>{"".join(print_areas_xml)}{"".join(print_titles_xml)}</definedNames>'
            '<calcPr calcId="191029"/>'
            "</workbook>"
        )
        zf.writestr("xl/workbook.xml", wb_xml_str)

        ct_parts = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
            '<Default Extension="bin" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.printerSettings"/>',
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
            '<Default Extension="xml" ContentType="application/xml"/>',
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        ]
        for idx1, _, _, _ in sheet_meta:
            ct_parts.append(
                f'<Override PartName="/xl/worksheets/sheet{idx1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
        ct_parts.append(
            '<Override PartName="/xl/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
            '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
            "</Types>"
        )
        zf.writestr("[Content_Types].xml", "".join(ct_parts))

        now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        zf.writestr(
            "docProps/core.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            "<dc:creator>Ascon Inovasi Data</dc:creator>"
            "<cp:lastModifiedBy>Ascon Inovasi Data</cp:lastModifiedBy>"
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now_utc}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now_utc}</dcterms:modified>'
            "</cp:coreProperties>",
        )

        n_named = len(print_areas_xml) + len(print_titles_xml)
        titles_lpstr = (
            [f"<vt:lpstr>{sname}</vt:lpstr>" for _, sname, _, _ in sheet_meta]
            + [f"<vt:lpstr>'{sname}'!Print_Area</vt:lpstr>" for _, sname, is_lap, _ in sheet_meta if is_lap]
            + [f"<vt:lpstr>'{sname}'!Print_Titles</vt:lpstr>" for _, sname, is_lap, _ in sheet_meta if is_lap]
        )
        zf.writestr(
            "docProps/app.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
            'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            "<Application>Microsoft Excel</Application><DocSecurity>0</DocSecurity><ScaleCrop>false</ScaleCrop>"
            '<HeadingPairs><vt:vector size="4" baseType="variant">'
            "<vt:variant><vt:lpstr>Worksheets</vt:lpstr></vt:variant>"
            f"<vt:variant><vt:i4>{n_sheets}</vt:i4></vt:variant>"
            "<vt:variant><vt:lpstr>Named Ranges</vt:lpstr></vt:variant>"
            f"<vt:variant><vt:i4>{n_named}</vt:i4></vt:variant>"
            "</vt:vector></HeadingPairs>"
            f'<TitlesOfParts><vt:vector size="{len(titles_lpstr)}" baseType="lpstr">{"".join(titles_lpstr)}</vt:vector></TitlesOfParts>'
            "<Company></Company><LinksUpToDate>false</LinksUpToDate><SharedDoc>false</SharedDoc>"
            "<HyperlinksChanged>false</HyperlinksChanged><AppVersion>16.0300</AppVersion>"
            "</Properties>",
        )

    return {
        "month": month,
        "file": out_path,
        "size_bytes": os.path.getsize(out_path),
        "active_days": len(sorted_serials),
        "sheets": n_sheets,
        "invoices": total_invoices,
        "items": total_items,
        "dpp": total_dpp,
        "ppn": total_ppn,
        "tagihan": total_tagihan,
    }


def main():
    parser = argparse.ArgumentParser(
        description="High-Speed OOXML Monthly Sales & Daily Invoice Attachment Generator (AMA-JTmade)"
    )
    parser.add_argument("--db", required=True, help="Path ke file db_PPN_<KLIEN><TAHUN>.xlsx")
    parser.add_argument("--out-dir", default="", help="Folder output (default: <PREFIX>_LapINVOICE_<TAHUN> di folder db)")
    parser.add_argument("--template", default="", help="File template LapINV opsional (default: bundled skill OOXML assets)")
    parser.add_argument("--months", nargs="*", type=int, default=list(range(1, 13)), help="Daftar bulan (1..12), contoh: --months 2 atau --months 1 2 3")
    parser.add_argument("--prefix", default="", help="Override prefix nama file (default: masCOM!D18)")
    parser.add_argument("--company", default="", help="Override Nama Perusahaan (default: masCOM!D4)")
    parser.add_argument("--address", default="", help="Override Alamat Perusahaan (default: masCOM!D5)")
    parser.add_argument("--npwp", default="", help="Override NPWP Perusahaan (default: masCOM!D9)")
    parser.add_argument("--year", type=int, default=0, help="Override Tahun Pajak (default: masCOM!D15)")
    parser.add_argument("--min-slots", type=int, default=4, help="Jumlah baris slot item minimum per faktur (default: 4 = 24 baris/faktur)")
    args = parser.parse_args()

    t_start = time.perf_counter()
    months = sorted({m for m in args.months if 1 <= m <= 12})
    if not months:
        raise SystemExit("Tidak ada bulan valid (1..12) yang dipilih.")

    t0 = time.perf_counter()
    assets = load_ooxml_assets(args.template if args.template else None)
    t_tpl = time.perf_counter() - t0

    t1 = time.perf_counter()
    meta, sales_data = load_db_metadata_and_sales(
        args.db,
        target_months=set(months),
        override_year=args.year if args.year > 0 else None,
    )
    t_db = time.perf_counter() - t1

    if args.prefix:
        meta["prefix"] = args.prefix.strip().upper()
    if args.company:
        meta["company_upper"] = args.company.strip().upper()
        meta["company_title"] = format_title_company(args.company.strip())
    if args.address:
        meta["address"] = args.address.strip()
    if args.npwp:
        meta["npwp"] = args.npwp.strip()

    out_dir = args.out_dir if args.out_dir else os.path.join(
        os.path.dirname(os.path.abspath(args.db)),
        f"{meta['prefix']}_LapINVOICE_{meta['year']}",
    )

    print(f"[AMA-JTmade LapINV Generator] Entitas: {meta['company_upper']} ({meta['npwp']}) | Tahun: {meta['year']}")
    print(f"  1. Load OOXML assets         : {t_tpl:.3f}s")
    print(f"  2. Stream & group trx_DTL    : {t_db:.3f}s")

    grand_inv = grand_items = grand_dpp = grand_ppn = grand_tag = 0
    for m in months:
        if not sales_data[m]:
            print(f"  [SKIP] Bulan {m:02d}: tidak ada transaksi JT02.")
            continue
        tm0 = time.perf_counter()
        st = write_monthly_workbook(m, meta, sales_data[m], assets, out_dir, min_item_slots=args.min_slots)
        tm = time.perf_counter() - tm0
        grand_inv += st["invoices"]
        grand_items += st["items"]
        grand_dpp += st["dpp"]
        grand_ppn += st["ppn"]
        grand_tag += st["tagihan"]
        print(
            f"  [OK] {os.path.basename(st['file'])} ({tm:.2f}s) | {st['active_days']} hr ({st['sheets']} sh) | "
            f"{st['invoices']:,} inv ({st['items']:,} item) | DPP={st['dpp']:,} | PPN={st['ppn']:,} | "
            f"Tagihan={st['tagihan']:,} | {st['size_bytes']/(1024*1024):.2f} MB"
        )

    print(
        f"[SELESAI] Total waktu end-to-end: {time.perf_counter() - t_start:.3f}s | "
        f"Total Invoice: {grand_inv:,} ({grand_items:,} item) | DPP: Rp {grand_dpp:,} | PPN: Rp {grand_ppn:,}"
    )


if __name__ == "__main__":
    main()
