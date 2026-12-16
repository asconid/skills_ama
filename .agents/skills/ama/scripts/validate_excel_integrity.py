#!/usr/bin/env python3
"""
AMA Standard Excel Integrity & Anti-"Some Problem" Validator
============================================================
Prosedur standar wajib pada ekosistem /ama sebelum menyerahkan file .xlsx / .xlsm:
1. Uji integritas arsip ZIP & struktur XML seluruh worksheet dan workbook.xml.
2. Deteksi dini pemicu dialog "We found a problem with some content" di OpenXML:
   - Tag formula <f> yang memuat pemisah titik-koma ';' di luar tanda kutip string
     (biasanya akibat sel teks template SIAP/KJA berawalan '=' yang berubah dari data_type='s' menjadi 'f').
   - Tag formula <f> yang diawali tanda '=' ganda (<f>=SUM(...)</f>) atau memuat '#REF!'.
   - Duplikasi <definedName> dengan kombinasi (name, localSheetId) yang sama (misal _xlnm._FilterDatabase).
3. Uji buka nyata menggunakan Microsoft Excel COM pada mode ketat CorruptLoad = 0 (xlNormalLoad)
   di proses terisolasi (tanpa mengganggu jendela Excel pengguna yang sedang terbuka),
   serta opsi --resave-native untuk menghitung penuh (CalculateFull) & menyimpan ulang secara native.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile


def has_semicolon_outside_quotes(formula_text: str) -> bool:
    in_quotes = False
    i = 0
    n = len(formula_text)
    while i < n:
        ch = formula_text[i]
        if ch == '"':
            if in_quotes and i + 1 < n and formula_text[i + 1] == '"':
                i += 2
                continue
            in_quotes = not in_quotes
        elif ch == ";" and not in_quotes:
            return True
        i += 1
    return False


def check_openxml_structure(xlsx_path: str) -> list:
    errors = []
    if not os.path.exists(xlsx_path):
        return [f"File tidak ditemukan: {xlsx_path}"]

    try:
        with zipfile.ZipFile(xlsx_path, "r") as zf:
            bad_entry = zf.testzip()
            if bad_entry is not None:
                errors.append(f"Arsip ZIP korup pada entry: {bad_entry}")
                return errors

            # 1. Periksa xl/workbook.xml (duplikasi definedName localSheetId)
            if "xl/workbook.xml" not in zf.namelist():
                errors.append("xl/workbook.xml tidak ditemukan di dalam file Excel.")
                return errors

            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            seen_def_names = set()
            for el in wb_root.iter():
                if el.tag.endswith("}definedName"):
                    nm = el.attrib.get("name", "")
                    sid = el.attrib.get("localSheetId", "GLOBAL")
                    key = (nm, sid)
                    if key in seen_def_names:
                        errors.append(f"Duplikasi definedName di workbook.xml: name={nm}, localSheetId={sid}")
                    seen_def_names.add(key)

            # 2. Periksa seluruh sheet*.xml untuk tag <f> tidak valid
            sheet_files = sorted(
                fn for fn in zf.namelist()
                if fn.startswith("xl/worksheets/sheet") and fn.endswith(".xml")
            )
            for sfn in sheet_files:
                for _, elem in ET.iterparse(zf.open(sfn), events=("end",)):
                    if elem.tag.endswith("}c"):
                        ref = elem.attrib.get("r", "?")
                        for sub in elem:
                            if sub.tag.endswith("}f") and sub.text:
                                ftxt = sub.text
                                if ftxt.lstrip().startswith("="):
                                    errors.append(f"{sfn}!{ref}: Tag <f> diawali '=' ganda -> {ftxt[:60]}")
                                if has_semicolon_outside_quotes(ftxt):
                                    errors.append(
                                        f"{sfn}!{ref}: Tag <f> memuat pemisah ';' ilegal OpenXML "
                                        f"(kemungkinan teks template data_type='s' berubah jadi formula) -> {ftxt[:80]}"
                                    )
                        elem.clear()
                    elif elem.tag.endswith("}row"):
                        elem.clear()
    except Exception as exc:
        errors.append(f"Gagal membaca struktur ZIP/XML: {exc}")

    return errors


def check_excel_com_normalload(xlsx_path: str, resave_native: bool = False) -> tuple:
    """
    Menguji pembukaan file menggunakan Microsoft Excel asli dengan CorruptLoad=0 (xlNormalLoad).
    Mengembalikan (ok: bool, message: str).
    """
    if os.name != "nt":
        return True, "Non-Windows OS: melewati uji COM Excel."

    abs_path = os.path.abspath(xlsx_path)
    dir_name, base_name = os.path.split(abs_path)
    lock_file = os.path.join(dir_name, f"~${base_name}")
    is_locked = os.path.exists(lock_file)

    do_save = resave_native and (not is_locked)
    read_only_vbs = "False" if do_save else "True"

    # Gunakan staging file di direktori TEMP pendek untuk menghindari batas klasik 218-karakter Microsoft Excel pada path panjang (>200 char)
    ext = os.path.splitext(base_name)[1] or ".xlsx"
    fd_tmp, stage_xlsx = tempfile.mkstemp(prefix="ama_xlchk_", suffix=ext)
    os.close(fd_tmp)
    shutil.copy2(abs_path, stage_xlsx)

    vbs_code = f'''Option Explicit
Dim xl, wb, targetPath
targetPath = "{stage_xlsx.replace('"', '""')}"

On Error Resume Next
Set xl = CreateObject("Excel.Application")
If Err.Number <> 0 Then
    WScript.Echo "SKIP_NO_EXCEL: " & Err.Description
    WScript.Quit 0
End If

xl.Visible = False
xl.DisplayAlerts = False
xl.AutomationSecurity = 3

Err.Clear
' Parameter ke-15 = 0 (xlNormalLoad): langsung gagal apabila file memicu dialog "some problem" / repair!
Set wb = xl.Workbooks.Open(targetPath, 0, {read_only_vbs}, , , , True, , , , , , , , 0)
If Err.Number <> 0 Then
    WScript.Echo "EXCEL_CORRUPT_LOAD_FAIL: [" & Err.Number & "] " & Err.Description
    xl.Quit
    Set xl = Nothing
    WScript.Quit 2
End If

If { "True" if do_save else "False" } Then
    Err.Clear
    xl.Calculation = -4105
    Err.Clear
    wb.Save
    If Err.Number <> 0 Then
        WScript.Echo "EXCEL_SAVE_FAIL: [" & Err.Number & "] " & Err.Description
        wb.Saved = True
        wb.Close False
        xl.Quit
        Set xl = Nothing
        WScript.Quit 3
    End If
    WScript.Echo "EXCEL_NORMAL_LOAD_AND_NATIVE_SAVE_OK"
Else
    WScript.Echo "EXCEL_NORMAL_LOAD_OK"
End If

wb.Saved = True
wb.Close False
xl.Quit
Set xl = Nothing
WScript.Quit 0
'''
    tmp_vbs = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".vbs", delete=False, encoding="mbcs") as tf:
            tf.write(vbs_code)
            tmp_vbs = tf.name

        proc = subprocess.run(
            ["cscript", "//nologo", tmp_vbs],
            capture_output=True,
            text=True,
            timeout=180,
        )
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        if proc.returncode != 0:
            return False, f"Gagal uji buka Microsoft Excel (xlNormalLoad): {out} {err}".strip()
        if do_save:
            shutil.copy2(stage_xlsx, abs_path)
        if is_locked and resave_native:
            out += " (Catatan: File sedang terbuka di Excel pengguna, lewati --resave-native)"
        return True, out
    except Exception as exc:
        return False, f"Error saat menjalankan verifikasi COM Excel: {exc}"
    finally:
        for p_clean in (tmp_vbs, stage_xlsx):
            if p_clean and os.path.exists(p_clean):
                try:
                    os.remove(p_clean)
                except OSError:
                    pass


def validate_workbook(xlsx_path: str, resave_native: bool = False) -> bool:
    print(f"[AMA-EXCEL-CHECK] Memeriksa: {xlsx_path}")
    xml_errors = check_openxml_structure(xlsx_path)
    if xml_errors:
        print(f"[FAIL] Ditemukan {len(xml_errors)} masalah OpenXML:")
        for e in xml_errors[:15]:
            print(f"  - {e}")
        return False
    print("[PASS 1/2] Struktur ZIP, workbook.xml, & seluruh formula OpenXML bersih (0 ';' ilegal, 0 duplikasi).")

    ok_com, msg_com = check_excel_com_normalload(xlsx_path, resave_native=resave_native)
    if not ok_com:
        print(f"[FAIL 2/2] {msg_com}")
        return False
    print(f"[PASS 2/2] Uji buka nyata Microsoft Excel (xlNormalLoad=0): {msg_com}")
    return True


def main():
    parser = argparse.ArgumentParser(description="AMA Standard Excel Integrity & xlNormalLoad Validator")
    parser.add_argument("xlsx_paths", nargs="+", help="Satu atau lebih path file .xlsx / .xlsm yang akan divalidasi")
    parser.add_argument(
        "--resave-native",
        action="store_true",
        help="Hitung ulang penuh (CalculateFull) & simpan ulang secara native oleh Microsoft Excel",
    )
    args = parser.parse_args()

    all_ok = True
    for p in args.xlsx_paths:
        if not validate_workbook(p, resave_native=args.resave_native):
            all_ok = False
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
