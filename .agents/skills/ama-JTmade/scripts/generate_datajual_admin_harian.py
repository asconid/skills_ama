#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AMA-JTmade Global High-Speed OOXML Generator:
Laporan Penjualan Harian Admin Toko / Data Kasir Mentah Inklusif PPN (12 File Bulanan)

Fitur Global:
- Membaca profil Wajib Pajak secara otomatis dari sheet `masCOM` pada `db_PPN`
  (`D4` Nama Perusahaan tanpa titik PT/CV jika diinginkan atau sesuai masCOM, `D15` Tahun Pajak, `D18` Prefix)
  serta mendukung override penuh via CLI flags.
- Membangkitkan 12 file bulanan `<PREFIX>_DataJual_B<MM><YYYY>.xlsx`, masing-masing berisi 1 sheet per hari kerja
  dengan nama sheet `trx_<DDMMYYYY>` (contoh: `trx_02012023`).
- Format Laporan Admin Toko (Data Mentah Kasir):
  * Tanpa kolom Tanggal per baris (tanggal menjadi judul `A3`: `TANGGAL DD <BULAN> YYYY`)
  * Tanpa pemisahan DPP & PPN (langsung Harga Jual Inklusif PPN di kolom `E` & Total Harga Jual di kolom `F`)
  * Nomor urut struk (`NO.` di kolom `A`) hanya muncul pada baris item pertama setiap `ID_TRANS_RKP`
  * Baris 4 memuat rumus live `=SUBTOTAL(9,E6:E<last>)` dan `=SUBTOTAL(9,F6:F<last>)`
  * Dilengkapi `AutoFilter` (`A5:F<last>`), `Freeze Panes` (`G6`), dan orientasi cetak `Portrait`
  * Menggunakan Direct OOXML Streaming sehingga 12 file tahunan (310 sheet, ~300.000 baris) selesai dalam ~10–15 detik
    dan bebas dari `externalLinks` atau `definedNames` sampah.
"""

import argparse
import datetime
import os
import re
import time
import uuid
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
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


def round_half_up(val: Decimal) -> int:
    return int(val.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def serial_to_date(serial_int: int) -> datetime.date:
    return EXCEL_EPOCH + datetime.timedelta(days=serial_int)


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


STYLES_ADMIN_XML = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="1">
    <numFmt numFmtId="164" formatCode="_-* #,##0.00_-;\\-* #,##0.00_-;_-* &quot;-&quot;??_-;_-@_-"/>
  </numFmts>
  <fonts count="4">
    <font><sz val="11"/><color theme="1"/><name val="Calibri"/><family val="2"/><scheme val="minor"/></font>
    <font><b/><sz val="14"/><color theme="1"/><name val="Calibri"/><family val="2"/><scheme val="minor"/></font>
    <font><b/><sz val="11"/><color theme="1"/><name val="Calibri"/><family val="2"/><scheme val="minor"/></font>
    <font><b/><sz val="10"/><color theme="1"/><name val="Calibri"/><family val="2"/><scheme val="minor"/></font>
  </fonts>
  <fills count="2">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FF000000"/></left>
      <right style="thin"><color rgb="FF000000"/></right>
      <top style="thin"><color rgb="FF000000"/></top>
      <bottom/>
      <diagonal/>
    </border>
  </borders>
  <cellStyleXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>
  </cellStyleXfs>
  <cellXfs count="7">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>
    <xf numFmtId="164" fontId="2" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="center" vertical="center" wrapText="0"/>
    </xf>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="center" vertical="center" wrapText="1"/>
    </xf>
    <xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyFont="1"/>
  </cellXfs>
  <cellStyles count="1">
    <cellStyle name="Normal" xfId="0" builtinId="0"/>
  </cellStyles>
</styleSheet>
"""


def load_theme_bytes() -> bytes:
    script_dir = os.path.dirname(os.path.abspath(__file__))
    theme_path = os.path.normpath(os.path.join(script_dir, "..", "assets", "lap_inv_ooxml", "theme1.xml"))
    with open(theme_path, "rb") as f:
        return f.read()


def read_db_admin_sales(db_xlsx: str, target_months: set[int] | None = None, override_year: int | None = None):
    """Membaca profil masCOM dan rincian baris JT02 untuk Laporan Penjualan Harian Admin Toko."""
    with zipfile.ZipFile(db_xlsx, "r") as z:
        ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        wb_xml = ET.fromstring(z.read("xl/workbook.xml"))
        rels_xml = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rid_to_target = {r.attrib["Id"]: "xl/" + r.attrib["Target"].lstrip("/") for r in rels_xml}
        sheet_to_file = {}
        for sh in wb_xml.find("s:sheets", ns):
            rid = sh.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
            sheet_to_file[sh.attrib["name"]] = rid_to_target[rid]

        ss = []
        if "xl/sharedStrings.xml" in z.namelist():
            with z.open("xl/sharedStrings.xml") as f:
                for _, el in ET.iterparse(f, events=("end",)):
                    if el.tag.endswith("}si"):
                        ss.append("".join(t.text or "" for t in el.iter() if t.tag.endswith("}t")))
                        el.clear()

        meta = {
            "company_clean": "PT NAMA PERUSAHAAN",
            "year": override_year or 2023,
            "prefix": "TRX",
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
                # Pada laporan admin toko standar (misal Contoh_trx_jual_harian.xlsx), PT ditulis tanpa titik: "PT TIGA PUTRA PLASINDO"
                cu = str(d_cells[4]).strip().upper().replace("PT. ", "PT ").replace("CV. ", "CV ")
                meta["company_clean"] = cu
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
                valid_serials[(d_cur - EXCEL_EPOCH).days] = d_cur
            d_cur += datetime.timedelta(days=1)

        WANTED = {"B", "C", "D", "E", "I", "K", "N", "O", "R"}
        data_by_month = {m: defaultdict(list) for m in months}

        with z.open(sheet_to_file["trx_DTL"]) as f_sh:
            for _, el in ET.iterparse(f_sh, events=("end",)):
                if not el.tag.endswith("}row"):
                    continue
                if el.attrib.get("r") == "1":
                    el.clear()
                    continue

                vals = {}
                for c in el:
                    ref = c.attrib["r"]
                    c0, c1 = ref[0], ref[1]
                    col = c0 if c1.isdigit() else c0 + c1
                    if col not in WANTED:
                        continue
                    ct = c.attrib.get("t")
                    for sub in c:
                        if sub.tag.endswith("}v") and sub.text is not None:
                            vals[col] = ss[int(sub.text)] if ct == "s" else sub.text
                            break

                if vals.get("D") == "JT02" and "C" in vals:
                    ser = int(float(vals["C"]))
                    dt = valid_serials.get(ser)
                    if dt is not None:
                        qty_dec = Decimal(vals["K"])
                        tot_dec = Decimal(vals["R"])
                        dpp_int = int(round(float(vals.get("N", 0))))
                        ppn_int = int(round(float(vals.get("O", 0))))
                        qty_int = int(qty_dec)
                        tot_int = int(tot_dec)
                        hrg_inc_unit = round_half_up(tot_dec / qty_dec)
                        data_by_month[dt.month][dt].append(
                            (vals["B"], vals.get("I", ""), vals.get("E", ""), qty_int, hrg_inc_unit, tot_int, dpp_int, ppn_int)
                        )
                el.clear()

    return meta, data_by_month


def build_daily_admin_sheet_xml(dt: datetime.date, rows: list, company_clean: str, sst: SharedStringTable) -> tuple[bytes, int]:
    """Membangun XML worksheet harian `trx_DDMMYYYY` dan mengembalikan (xml_bytes, inv_count)."""
    last_row = 5 + len(rows)
    uid = "{" + str(uuid.uuid4()).upper() + "}"

    # Pastikan ID_TRANS_RKP kontigu
    seen_ids = set()
    prev_id = None
    sum_hrg_unit = 0
    sum_tot_jual = 0
    for r in rows:
        cid = r[0]
        if cid != prev_id:
            if cid in seen_ids:
                raise ValueError(f"ID_TRANS_RKP tidak kontigu pada tanggal {dt}: {cid}")
            seen_ids.add(cid)
            prev_id = cid
        sum_hrg_unit += r[4]
        sum_tot_jual += r[5]

    s_comp = sst.get(company_clean)
    s_tit = sst.get("LAPORAN PENJUALAN HARIAN")
    s_tgl = sst.get(f"TANGGAL {dt.day:02d} {MONTH_NAMES_ID[dt.month]} {dt.year}")

    s_h1 = sst.get("NO.")
    s_h2 = sst.get("NAMA_BARANG")
    s_h3 = sst.get("SATUAN")
    s_h4 = sst.get("JUMLAH UNIT")
    s_h5 = sst.get("HARGA JUAL PER UNIT (Rp)")
    s_h6 = sst.get("TOTAL HARGA JUAL (Rp)")

    out = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        f'xmlns:xr="http://schemas.microsoft.com/office/spreadsheetml/2014/revision" xr:uid="{uid}">',
        f'<dimension ref="A1:F{last_row}"/>',
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane xSplit="6" ySplit="5" topLeftCell="G6" activePane="bottomRight" state="frozen"/>'
        '<selection pane="topRight" activeCell="G1" sqref="G1"/>'
        '<selection pane="bottomLeft" activeCell="A6" sqref="A6"/>'
        '<selection pane="bottomRight" activeCell="G6" sqref="G6"/>'
        '</sheetView></sheetViews>',
        '<sheetFormatPr defaultRowHeight="15"/>',
        '<cols>'
        '<col min="1" max="1" width="6.28515625" customWidth="1"/>'
        '<col min="2" max="2" width="33.5703125" customWidth="1"/>'
        '<col min="3" max="3" width="13.28515625" customWidth="1"/>'
        '<col min="4" max="4" width="9.28515625" customWidth="1"/>'
        '<col min="5" max="5" width="16.7109375" customWidth="1"/>'
        '<col min="6" max="6" width="17.7109375" customWidth="1"/>'
        '</cols>',
        "<sheetData>",
        f'<row r="1" spans="1:6"><c r="A1" s="6" t="s"><v>{s_comp}</v></c></row>',
        f'<row r="2" spans="1:6" ht="18.75" customHeight="1"><c r="A2" s="1" t="s"><v>{s_tit}</v></c></row>',
        f'<row r="3" spans="1:6"><c r="A3" s="6" t="s"><v>{s_tgl}</v></c></row>',
        f'<row r="4" spans="1:6">'
        f'<c r="E4" s="2"><f>SUBTOTAL(9,E6:E{last_row})</f><v>{sum_hrg_unit}</v></c>'
        f'<c r="F4" s="2"><f>SUBTOTAL(9,F6:F{last_row})</f><v>{sum_tot_jual}</v></c>'
        f"</row>",
        f'<row r="5" spans="1:6" ht="25.5" customHeight="1">'
        f'<c r="A5" s="3" t="s"><v>{s_h1}</v></c>'
        f'<c r="B5" s="3" t="s"><v>{s_h2}</v></c>'
        f'<c r="C5" s="4" t="s"><v>{s_h3}</v></c>'
        f'<c r="D5" s="4" t="s"><v>{s_h4}</v></c>'
        f'<c r="E5" s="4" t="s"><v>{s_h5}</v></c>'
        f'<c r="F5" s="4" t="s"><v>{s_h6}</v></c>'
        f"</row>",
    ]

    inv_no = 0
    prev_id = None
    for idx, (id_rkp, nama_brg, satuan, qty_int, hrg_unit, tot_int, _, _) in enumerate(rows, start=6):
        s_nm = sst.get(nama_brg)
        s_st = sst.get(satuan)
        if id_rkp != prev_id:
            inv_no += 1
            prev_id = id_rkp
            c_a = f'<c r="A{idx}" s="6"><v>{inv_no}</v></c>'
        else:
            c_a = ""
        out.append(
            f'<row r="{idx}" spans="1:6">'
            f"{c_a}"
            f'<c r="B{idx}" s="6" t="s"><v>{s_nm}</v></c>'
            f'<c r="C{idx}" s="6" t="s"><v>{s_st}</v></c>'
            f'<c r="D{idx}" s="6"><v>{qty_int}</v></c>'
            f'<c r="E{idx}" s="5"><v>{hrg_unit}</v></c>'
            f'<c r="F{idx}" s="5"><v>{tot_int}</v></c>'
            f"</row>"
        )

    out.append(
        f"</sheetData>"
        f'<autoFilter ref="A5:F{last_row}"/>'
        f'<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>'
        f'<pageSetup orientation="portrait"/>'
        f"</worksheet>"
    )
    return "".join(out).encode("utf-8"), inv_no


def write_monthly_admin_workbook(month: int, meta: dict, month_dates_dict: dict, theme_bytes: bytes, out_dir: str) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    year = meta["year"]
    prefix = meta["prefix"]
    out_filename = f"{prefix}_DataJual_B{month:02d}{year}.xlsx"
    out_path = os.path.join(out_dir, out_filename)

    sst = SharedStringTable()
    dates_sorted = sorted(month_dates_dict.keys())
    sheet_names = []

    m_inv = m_rows = m_tot_jual = m_dpp = m_ppn = 0

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("xl/styles.xml", STYLES_ADMIN_XML)
        zf.writestr("xl/theme/theme1.xml", theme_bytes)
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )

        for idx1, dt in enumerate(dates_sorted, start=1):
            sname = f"trx_{dt.day:02d}{dt.month:02d}{dt.year}"
            sheet_names.append((idx1, sname, len(month_dates_dict[dt])))
            day_rows = month_dates_dict[dt]
            sh_bytes, inv_cnt = build_daily_admin_sheet_xml(dt, day_rows, meta["company_clean"], sst)
            zf.writestr(f"xl/worksheets/sheet{idx1}.xml", sh_bytes)

            m_inv += inv_cnt
            m_rows += len(day_rows)
            for r in day_rows:
                m_tot_jual += r[5]
                m_dpp += r[6]
                m_ppn += r[7]

        zf.writestr("xl/sharedStrings.xml", sst.to_xml_bytes())
        n_sheets = len(sheet_names)

        rels_parts = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
        ]
        for idx1, _, _ in sheet_names:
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

        sheets_xml = [f'<sheet name="{sname}" sheetId="{idx1}" r:id="rId{idx1}"/>' for idx1, sname, _ in sheet_names]
        defined_xml = [
            f'<definedName name="_xlnm._FilterDatabase" localSheetId="{idx1 - 1}" hidden="1">\'{sname}\'!$A$5:$F${5 + rcnt}</definedName>'
            for idx1, sname, rcnt in sheet_names
        ]
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<workbookPr defaultThemeVersion="166925"/>'
            '<bookViews><workbookView xWindow="0" yWindow="0" windowWidth="20730" windowHeight="11040"/></bookViews>'
            f'<sheets>{"".join(sheets_xml)}</sheets>'
            f'<definedNames>{"".join(defined_xml)}</definedNames>'
            '<calcPr calcId="191029" fullCalcOnLoad="1"/>'
            "</workbook>",
        )

        ct_parts = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
            '<Default Extension="xml" ContentType="application/xml"/>',
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        ]
        for idx1, _, _ in sheet_names:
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
        zf.writestr(
            "docProps/app.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
            "<Application>Microsoft Excel</Application><DocSecurity>0</DocSecurity><ScaleCrop>false</ScaleCrop>"
            "</Properties>",
        )

    return {
        "month": month,
        "file": out_path,
        "size_bytes": os.path.getsize(out_path),
        "sheets": n_sheets,
        "invoices": m_inv,
        "rows": m_rows,
        "dpp": m_dpp,
        "ppn": m_ppn,
        "total_jual": m_tot_jual,
    }


def main():
    parser = argparse.ArgumentParser(
        description="High-Speed OOXML Daily Admin Sales Report Generator (AMA-JTmade)"
    )
    parser.add_argument("--db", required=True, help="Path ke file db_PPN_<KLIEN><TAHUN>.xlsx")
    parser.add_argument("--out-dir", default="", help="Folder output (default: <PREFIX>_DataJual_<TAHUN> di folder db)")
    parser.add_argument("--months", nargs="*", type=int, default=list(range(1, 13)), help="Daftar bulan (1..12)")
    parser.add_argument("--prefix", default="", help="Override prefix nama file (default: masCOM!D18)")
    parser.add_argument("--company", default="", help="Override Nama Perusahaan di baris A1 (default: masCOM!D4)")
    parser.add_argument("--year", type=int, default=0, help="Override Tahun Pajak (default: masCOM!D15)")
    args = parser.parse_args()

    t_start = time.perf_counter()
    months = sorted({m for m in args.months if 1 <= m <= 12})
    theme_bytes = load_theme_bytes()

    t0 = time.perf_counter()
    meta, data_by_month = read_db_admin_sales(
        args.db,
        target_months=set(months),
        override_year=args.year if args.year > 0 else None,
    )
    t_read = time.perf_counter() - t0

    if args.prefix:
        meta["prefix"] = args.prefix.strip().upper()
    if args.company:
        meta["company_clean"] = args.company.strip().upper()

    out_dir = args.out_dir if args.out_dir else os.path.join(
        os.path.dirname(os.path.abspath(args.db)),
        f"{meta['prefix']}_DataJual_{meta['year']}",
    )

    print(f"[AMA-JTmade Admin DataJual Generator] Entitas: {meta['company_clean']} | Tahun: {meta['year']}")
    print(f"  1. Stream trx_DTL : {t_read:.3f}s")

    g_sh = g_inv = g_rows = g_tot = 0
    for m in months:
        if not data_by_month[m]:
            continue
        tm0 = time.perf_counter()
        st = write_monthly_admin_workbook(m, meta, data_by_month[m], theme_bytes, out_dir)
        tm = time.perf_counter() - tm0
        g_sh += st["sheets"]
        g_inv += st["invoices"]
        g_rows += st["rows"]
        g_tot += st["total_jual"]
        print(
            f"  [OK] {os.path.basename(st['file'])} ({tm:.2f}s) | {st['sheets']} sh | "
            f"{st['invoices']:,} struk ({st['rows']:,} baris) | Total Jual=Rp {st['total_jual']:,} | "
            f"{st['size_bytes']/1024:.1f} KB"
        )

    print(
        f"[SELESAI] Total waktu end-to-end: {time.perf_counter() - t_start:.3f}s | "
        f"{g_sh} sheet | {g_inv:,} struk | {g_rows:,} baris | Total Harga Jual: Rp {g_tot:,}"
    )


if __name__ == "__main__":
    main()
