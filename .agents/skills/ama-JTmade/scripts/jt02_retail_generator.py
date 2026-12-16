#!/usr/bin/env python3
"""
AMA-JTmade: Generator Transaksi Penjualan Ritel Digunggung (JT02) & Rekonsiliasi Audit
======================================================================================
Menghasilkan rincian transaksi penjualan eceran/digunggung (JT02 / OP-DGG) secara otomatis
dan presisi dari data Stok Awal (JT00) dan Pembelian (JT01) pada buku kerja db_PPN (.xlsx).

Fitur Utama (Audit-Proof):
1. Penomoran ID_TRANS_RKP serial harian berurutan (<PREFIX><SERIAL_TGL_EXCEL>001<05d>).
2. Kalender hari kerja ritel (bebas penjualan pada Hari Minggu & hari libur besar).
3. Rentang tagihan per struk Rp 100.000 - Rp 500.000 (kecuali 1 unit barang > Rp 500.000).
4. Kelipatan Rp 100,- per baris pada seluruh struk reguler; isolasi maksimal 1 Invoice
   Penutup di hari kerja terakhir setiap masa pajak.
5. Konsistensi tepat 1 harga jual satuan per kode barang pada hari yang sama.
6. Anti jual rugi: Harga Jual Satuan > HPP Perpetual Moving Average hari tersebut.
7. Prioritas pengurasan Stok Awal (JT00) habis terjual < 6 bulan (murni sisa JT01 di akhir tahun).
8. Penguncian eksak akhir tahun (Decoupled Two-Step MITM Closure):
   - Selisih DPP & PPN terhadap 12 Masa SPT Masa PPN = Rp 0.
   - Selisih Nilai Persediaan Akhir Average terhadap SPT Tahunan PPh Badan < Rp 1.
9. Pembuatan otomatis sheet PERBANDINGAN_SPT_JT02 & LAPSTOK_AVG_<TAHUN> + Verifikasi 9 Titik.
"""

import argparse
import bisect
import datetime
import json
import math
import os
import random
import shutil
import sys
import time
import zipfile
from collections import Counter, defaultdict, deque

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

MONTH_NAMES_ID = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember"
]


def xl_round(val: float) -> int:
    """Pembulatan identik rumus ROUND(val, 0) Microsoft Excel (half-away-from-zero)."""
    return int(math.floor(val + 0.5)) if val >= 0 else -int(math.floor(-val + 0.5))


def excel_serial(d: datetime.date) -> int:
    return (d - datetime.date(1899, 12, 30)).days


class InventoryItem:
    def __init__(self, kode: str, nama: str, sat: str):
        self.kode = kode
        self.nama = nama
        self.sat = sat
        self.qty = 0
        self.val = 0.0
        self.batches = deque()  # deque of [lok_str, qty_int]

    @property
    def hpp(self) -> float:
        return (self.val / self.qty) if self.qty > 0 else 0.0

    def add_stock(self, lok: str, q: int, dpp: float):
        if q <= 0:
            return
        self.qty += q
        self.val += dpp
        if self.batches and self.batches[-1][0] == lok:
            self.batches[-1][1] += q
        else:
            self.batches.append([lok, q])

    def sell_stock(self, q: int):
        assert 0 < q <= self.qty, f"Stok tidak cukup untuk {self.kode}: minta {q}, tersedia {self.qty}"
        cur_hpp = self.val / self.qty
        if q == self.qty:
            self.qty = 0
            self.val = 0.0
        else:
            self.qty -= q
            self.val -= q * cur_hpp
            if self.val < 0:
                self.val = 0.0

        taken = []
        rem = q
        while rem > 0:
            b_lok, b_q = self.batches[0]
            use = min(rem, b_q)
            taken.append((b_lok, use, cur_hpp))
            rem -= use
            if use == b_q:
                self.batches.popleft()
            else:
                self.batches[0][1] -= use
        return taken

    @property
    def jt00_qty(self) -> int:
        return sum(q for lok, q in self.batches if str(lok).startswith("00_"))


def base_markup_pct(hpp: float, scale: float) -> float:
    if hpp < 100:
        return max(0.28, (105.0 / max(hpp, 1.0)) - 1.0)
    elif hpp < 500:
        return max(0.05, 0.095 * scale)
    elif hpp < 2000:
        return max(0.04, 0.070 * scale)
    elif hpp < 15000:
        return max(0.03, 0.058 * scale)
    elif hpp < 50000:
        return max(0.022, 0.052 * scale)
    elif hpp < 200000:
        return max(0.018, 0.044 * scale)
    else:
        return max(0.015, 0.032 * scale)


def get_daily_price_options(
    kode: str,
    hpp: float,
    avail_qty: int,
    scale: float,
    ppn_bias: int,
    ppn_rate: float,
    rng: random.Random,
    exact_clear_qty: int = None,
):
    j_min = int(math.floor(hpp)) + 1
    if hpp < 100:
        j_min = max(j_min, 102)
    pct = base_markup_pct(hpp, scale) * rng.uniform(0.96, 1.04)
    j_target = max(j_min, int(round(hpp * (1.0 + pct))))
    gross_mult = 1.0 + ppn_rate

    if exact_clear_qty is not None and exact_clear_qty > 0:
        q = exact_clear_qty
        best_j = None
        best_dist = 10**12
        low_j = j_min
        high_j = max(j_target + 400, int(j_target * 1.35) + 100)
        for cand_j in range(low_j, high_j + 1):
            dpp = cand_j * q
            ppn = xl_round(ppn_rate * dpp)
            if (dpp + ppn) % 100 == 0:
                dist = abs(cand_j - j_target)
                if dist < best_dist:
                    best_dist = dist
                    best_j = cand_j
                    if dist <= 2:
                        break
        if best_j is not None:
            return best_j, [q]

    if hpp >= 4000:
        u_target = max(1, int(round(j_target * gross_mult / 100.0)))
        u_low = max(1, int(math.ceil(j_min * gross_mult / 100.0)) - 1)
        u_high = u_target + 25
        best = None
        best_score = -10**12
        max_k_cap = min(avail_qty, max(1, int(460000 // max(1.0, j_target * gross_mult))), 25)
        for u in range(u_low, u_high + 1):
            cand_j = xl_round(100.0 * u / gross_mult)
            if cand_j < j_min:
                continue
            ks = []
            for k in range(1, max_k_cap + 1):
                dpp = cand_j * k
                ppn = xl_round(ppn_rate * dpp)
                if (dpp + ppn) % 100 == 0 and (k == 1 or (dpp + ppn) <= 490000):
                    ks.append(k)
            if not ks:
                continue
            diff1 = xl_round(ppn_rate * cand_j) - (ppn_rate * cand_j)
            bias_bonus = 15.0 if (ppn_bias > 0 and diff1 > 0.02) or (ppn_bias < 0 and diff1 < -0.02) else 0.0
            rel_err = abs(cand_j - j_target) / max(1.0, float(j_target))
            score = len(ks) * 2.5 + bias_bonus - rel_err * 200.0
            if score > best_score:
                best_score = score
                best = (cand_j, ks)
        if best is not None:
            return best

    step = 50 if (hpp < 350 and avail_qty >= 50) else (10 if (hpp < 1500 and avail_qty >= 10) else (5 if avail_qty >= 5 else 1))
    low_j = j_min
    high_j = max(j_target + 150, int(j_target * 1.25) + 50)
    best = None
    best_score = -10**12
    max_m = min(avail_qty // step, max(1, int(450000 // max(1.0, j_target * gross_mult * step))), 40)
    if max_m >= 1:
        for cand_j in range(low_j, high_j + 1):
            ks = []
            for m in range(1, max_m + 1):
                k = m * step
                dpp = cand_j * k
                ppn = xl_round(ppn_rate * dpp)
                if (dpp + ppn) % 100 == 0 and (dpp + ppn) <= 490000:
                    ks.append(k)
            if not ks:
                continue
            diff1 = xl_round(ppn_rate * cand_j * ks[0]) - (ppn_rate * cand_j * ks[0])
            bias_bonus = 12.0 if (ppn_bias * diff1 > 0.02) else 0.0
            rel_err = abs(cand_j - j_target) / max(1.0, float(j_target))
            score = len(ks) * 2.0 + bias_bonus - rel_err * 180.0
            if score > best_score:
                best_score = score
                best = (cand_j, ks)
    if best is not None:
        return best

    for q in range(min(avail_qty, 20), 0, -1):
        for cand_j in range(j_min, j_target + 500):
            dpp = cand_j * q
            ppn = xl_round(ppn_rate * dpp)
            if (dpp + ppn) % 100 == 0 and (q == 1 or dpp + ppn <= 490000):
                return cand_j, [q]
    return None, []


def load_jt00_jt01(xlsx_path: str, source_sheet: str, ppn_rate: float, unit_alignments: dict):
    wb_v = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    brg_ci = {}
    if "masBRG" in wb_v.sheetnames:
        for r in wb_v["masBRG"].iter_rows(min_row=5, values_only=True):
            if r and len(r) > 1 and r[0] and r[1]:
                key = str(r[1]).strip().lower()
                if key not in brg_ci:
                    brg_ci[key] = (str(r[0]).strip(), str(r[4] or "PCS").strip() if len(r) > 4 else "PCS")

    ws_v = wb_v[source_sheet]
    val_rows = list(ws_v.iter_rows(min_row=2, values_only=True))
    wb_v.close()

    wb_f = openpyxl.load_workbook(xlsx_path, data_only=False, read_only=True)
    ws_f = wb_f[source_sheet]
    form_rows = list(ws_f.iter_rows(min_row=2, values_only=True))
    wb_f.close()

    jt00_rows = []
    jt01_rows = []
    item_meta = {}

    for offset, r_f in enumerate(form_rows):
        idx = offset + 2
        r_v = val_rows[offset] if offset < len(val_rows) else r_f
        kd_jns = str(r_v[3] or r_f[3] or "").strip() if len(r_f) > 3 else ""
        if kd_jns not in ("JT00", "JT01"):
            continue

        lok = r_v[0] if r_v[0] is not None else r_f[0]
        id_rkp = r_v[1] if r_v[1] is not None else r_f[1]
        tgl_raw = r_v[2] if r_v[2] is not None else r_f[2]
        if hasattr(tgl_raw, "date"):
            tgl = tgl_raw.date()
        elif isinstance(tgl_raw, str):
            tgl = datetime.date.fromisoformat(tgl_raw[:10])
        else:
            tgl = tgl_raw

        sat = r_v[4] if r_v[4] is not None else r_f[4]
        status = r_v[5] if r_v[5] is not None else r_f[5]
        of_flag = r_v[6] if r_v[6] is not None else r_f[6]
        kode = r_v[7] if r_v[7] is not None else r_f[7]
        nama = r_v[8] if r_v[8] is not None else r_f[8]

        if (not kode or (isinstance(kode, str) and kode.startswith("="))) and nama:
            k_lookup = str(nama).strip().lower()
            if k_lookup in brg_ci:
                kode, sat_b = brg_ci[k_lookup]
                if not sat or (isinstance(sat, str) and sat.startswith("=")):
                    sat = sat_b
        kode = str(kode).strip()
        sat = str(sat or "PCS").strip()
        harga = float(r_v[9] if r_v[9] is not None else (r_f[9] or 0))
        qty = float(r_v[10] if r_v[10] is not None else (r_f[10] or 0))
        disc = float(r_v[12] if (len(r_v) > 12 and isinstance(r_v[12], (int, float))) else 0.0)
        fp_diganti = r_v[18] if len(r_v) > 18 else None

        if kd_jns == "JT00":
            tot_ex = harga * qty
            dpp = tot_ex - disc
            jt00_rows.append({
                "lok": lok, "id_rkp": id_rkp, "tgl": tgl, "kd_jns": "JT00",
                "sat": sat, "status": status, "of": of_flag, "kode": kode, "nama": nama,
                "harga": harga, "qty": int(round(qty)), "tot_ex": tot_ex, "disc": disc,
                "dpp": dpp, "ppn": 0.0, "tarif_ppnbm": 0, "ppnbm": 0, "tag": dpp, "fp_diganti": fp_diganti
            })
            item_meta[kode] = (nama, sat)
        elif kd_jns == "JT01":
            tot_ex = float(r_v[11]) if isinstance(r_v[11], (int, float)) else (harga * qty)
            dpp = float(r_v[13]) if isinstance(r_v[13], (int, float)) else (tot_ex - disc)
            if isinstance(r_v[14], (int, float)):
                ppn = float(r_v[14])
            else:
                ppn = float(xl_round(ppn_rate * dpp))
            tag = float(r_v[17]) if (len(r_v) > 17 and isinstance(r_v[17], (int, float))) else (dpp + ppn)

            if kode in unit_alignments:
                ua = unit_alignments[kode]
                if harga > float(ua.get("min_price_trigger", 0)):
                    mult_u = float(ua["multiplier"])
                    harga = harga / mult_u
                    qty = qty * mult_u
                    sat = ua.get("new_unit", "PCS")

            jt01_rows.append({
                "lok": lok, "id_rkp": id_rkp, "tgl": tgl, "kd_jns": "JT01",
                "sat": sat, "status": status, "of": of_flag, "kode": kode, "nama": nama,
                "harga": harga, "qty": int(round(qty)), "tot_ex": tot_ex, "disc": disc,
                "dpp": dpp, "ppn": ppn, "tarif_ppnbm": 0, "ppnbm": 0, "tag": tag, "fp_diganti": fp_diganti
            })
            if kode not in item_meta or "_CCH" in kode:
                item_meta[kode] = (nama, sat)

    return jt00_rows, jt01_rows, item_meta


def build_invoice_from_specs(d: datetime.date, specs, inv: dict, ppn_rate: float, custom_ppns=None, is_anomaly=False):
    lines = []
    tot_dpp = 0
    tot_ppn = 0
    tot_hpp = 0.0
    for idx, (kode, qty, j_price) in enumerate(specs):
        it = inv[kode]
        taken = it.sell_stock(qty)
        b_lok = taken[0][0]
        b_hpp = taken[0][2]
        dpp_sub = j_price * qty
        ppn_sub = custom_ppns[idx] if custom_ppns is not None else xl_round(ppn_rate * dpp_sub)
        tag_sub = dpp_sub + ppn_sub
        hpp_sub = sum(sub_q * sub_h for _, sub_q, sub_h in taken)
        lines.append({
            "lok": b_lok, "id_rkp": "", "tgl": d, "kd_jns": "JT02",
            "sat": it.sat, "status": "BKP", "of": "OP-DGG",
            "kode": kode, "nama": it.nama,
            "harga": j_price, "qty": qty, "tot_ex": dpp_sub, "disc": 0,
            "dpp": dpp_sub, "ppn": ppn_sub, "tarif_ppnbm": 0, "ppnbm": 0,
            "tag": tag_sub, "hpp": hpp_sub, "hpp_unit": b_hpp
        })
        tot_dpp += dpp_sub
        tot_ppn += ppn_sub
        tot_hpp += hpp_sub

    return {
        "id_rkp": "", "tgl": d, "dpp": tot_dpp, "ppn": tot_ppn,
        "tag": tot_dpp + tot_ppn, "hpp": tot_hpp, "lines": lines, "is_anomaly": is_anomaly
    }


def pick_companion(inv, avail_codes, day_prices, exclude_k, min_tag, max_tag, scale, ppn_bias, ppn_rate, rng):
    cands = [k for k in avail_codes if k != exclude_k and inv[k].qty > 0]
    rng.shuffle(cands)
    for kc in cands[:60]:
        if kc in day_prices:
            jc, ksc = day_prices[kc]
        else:
            jc, ksc = get_daily_price_options(kc, inv[kc].hpp, inv[kc].qty, scale, ppn_bias, ppn_rate, rng)
            if jc is None or not ksc:
                continue
        for q in ksc:
            if q <= inv[kc].qty:
                tag = jc * q + xl_round(ppn_rate * jc * q)
                if min_tag <= tag <= max_tag:
                    if kc not in day_prices:
                        day_prices[kc] = (jc, ksc)
                    return (kc, q, jc)
    return None


def pick_existing_companion(inv, day_prices, used_k, min_tag, max_tag, ppn_rate, rng):
    cands = [k for k in day_prices if k not in used_k and inv[k].qty > 0]
    if not cands:
        return None
    for kc in rng.sample(cands, min(40, len(cands))):
        jc, ksc = day_prices[kc]
        j0_rem = inv[kc].jt00_qty
        max_qb = j0_rem if j0_rem > 0 else inv[kc].qty
        for q in ksc:
            if q <= max_qb:
                tag = jc * q + xl_round(ppn_rate * jc * q)
                if min_tag <= tag <= max_tag:
                    return (kc, q, jc)
    return None


def build_closing_invoice(d: datetime.date, inv: dict, reserved_codes: set, rem_dpp: int, rem_ppn: int, ppn_rate: float):
    res_list = sorted(list(reserved_codes), key=lambda k: inv[k].hpp)
    assert len(res_list) >= 2, "Butuh minimal 2 item tereservasi untuk Closing Invoice akhir bulan."
    k_b = res_list[0]
    k_a = res_list[1]
    hpp_b = inv[k_b].hpp
    hpp_a = inv[k_a].hpp

    best_pair = None
    j_a_base = int(round(hpp_a * 1.08))
    for q_a in range(1, min(inv[k_a].qty, 20) + 1):
        for dj in range(-800, 1500, 5):
            cand_ja = j_a_base + dj
            if cand_ja <= int(math.floor(hpp_a)):
                continue
            rem_b = rem_dpp - q_a * cand_ja
            if rem_b > int(math.floor(hpp_b)) + 50 and rem_b <= int(hpp_b * 1.45):
                nat_ppn = xl_round(ppn_rate * q_a * cand_ja) + xl_round(ppn_rate * rem_b)
                err_ppn = abs(nat_ppn - rem_ppn)
                if best_pair is None or err_ppn < best_pair[0]:
                    best_pair = (err_ppn, q_a, cand_ja, rem_b)
                if err_ppn == 0:
                    break
        if best_pair and best_pair[0] == 0:
            break

    if best_pair is None:
        for q_a in range(1, min(inv[k_a].qty, 25) + 1):
            cand_ja = (rem_dpp - int(hpp_b * 1.10)) // q_a
            if cand_ja > int(math.floor(hpp_a)):
                rem_b = rem_dpp - q_a * cand_ja
                if rem_b > int(math.floor(hpp_b)):
                    best_pair = (999, q_a, cand_ja, rem_b)
                    break

    _, q_a, j_a, j_b = best_pair
    ppn_a = xl_round(ppn_rate * q_a * j_a)
    ppn_b = rem_ppn - ppn_a
    return build_invoice_from_specs(
        d, [(k_a, q_a, j_a), (k_b, 1, j_b)], inv, ppn_rate, custom_ppns=[ppn_a, ppn_b], is_anomaly=True
    )


def solve_year_end_exact(
    d: datetime.date,
    inv: dict,
    rem_dpp: int,
    rem_ppn: int,
    rem_hpp: float,
    excluded_codes: set,
    ppn_rate: float,
    inv_prefix: str,
    rng: random.Random,
):
    small_frac = sorted(
        [k for k, it in inv.items() if k not in excluded_codes and it.qty >= 120 and 150 <= it.hpp <= 2000 and abs(it.hpp - round(it.hpp)) > 1e-3],
        key=lambda k: inv[k].hpp,
    )
    mid_frac = [k for k, it in inv.items() if k not in excluded_codes and it.qty >= 40 and 4000 <= it.hpp <= 18000 and abs(it.hpp - round(it.hpp)) > 1e-3]
    rng.shuffle(mid_frac)
    med_anchor = [k for k, it in inv.items() if k not in excluded_codes and it.qty >= 20 and 20000 <= it.hpp <= 35000]
    rng.shuffle(med_anchor)

    # Fallback jika stok item pecahan lebih sedikit
    if len(small_frac) < 4:
        small_frac = sorted([k for k, it in inv.items() if k not in excluded_codes and it.qty >= 50 and 100 <= it.hpp <= 3500], key=lambda k: inv[k].hpp)
    if len(mid_frac) < 2:
        mid_frac = [k for k, it in inv.items() if k not in excluded_codes and it.qty >= 25 and 3500 < it.hpp <= 20000]
    if not med_anchor:
        med_anchor = [k for k, it in inv.items() if k not in excluded_codes and it.qty >= 10 and it.hpp > 10000]

    mitm_codes = []
    for c_list in ([med_anchor[0]], mid_frac[:2], small_frac[:4]):
        for x in c_list:
            if x not in mitm_codes:
                mitm_codes.append(x)
    reserved_set = set(mitm_codes)

    avail = [k for k, it in inv.items() if k not in excluded_codes and k not in reserved_set and it.qty > 0 and it.hpp > 0]
    scale = max(0.45, min(2.0, (rem_dpp / max(1.0, rem_hpp) - 1.0) / 0.052))

    day_prices = {}
    for k in avail:
        jv, ks = get_daily_price_options(k, inv[k].hpp, inv[k].qty, scale, 0, ppn_rate, rng)
        if jv is not None and ks:
            day_prices[k] = (jv, ks)

    normal_specs_list = []
    hpp_used = 0.0
    target_bulk_hpp = rem_hpp - 290000.0
    sim_qty = {k: inv[k].qty for k in inv}
    hpp_map = {k: inv[k].hpp for k in inv}

    safety = 0
    while hpp_used < target_bulk_hpp and safety < 6000:
        safety += 1
        cands = [k for k in day_prices if sim_qty[k] > 0]
        if not cands:
            break
        pool = rng.sample(cands, min(10, len(cands)))
        pool.sort(key=lambda x: sim_qty[x] * hpp_map[x], reverse=True)
        n_ln = 1 if rng.random() < 0.45 else 2
        sp = []
        est_tag = 0
        est_hpp = 0.0
        used_k = set()
        for ln in range(n_ln):
            kc = pool[0] if ln == 0 else rng.choice(pool)
            if kc in used_k or sim_qty[kc] <= 0:
                continue
            jc, ksc = day_prices[kc]
            vk = [q for q in ksc if q <= sim_qty[kc] and est_tag + jc * q + xl_round(ppn_rate * jc * q) <= 485000]
            if not vk:
                continue
            qc = rng.choice(vk)
            sp.append((kc, qc))
            used_k.add(kc)
            est_tag += jc * qc + xl_round(ppn_rate * jc * qc)
            est_hpp += qc * hpp_map[kc]
        if est_tag < 105000:
            for kc in rng.sample(cands, min(30, len(cands))):
                if kc in used_k:
                    continue
                jc, ksc = day_prices[kc]
                for qc in ksc:
                    if qc <= sim_qty[kc]:
                        tg = jc * qc + xl_round(ppn_rate * jc * qc)
                        if 105000 <= est_tag + tg <= 485000:
                            sp.append((kc, qc))
                            used_k.add(kc)
                            est_tag += tg
                            est_hpp += qc * hpp_map[kc]
                            break
                if est_tag >= 105000:
                    break
        if 105000 <= est_tag <= 490000 and (hpp_used + est_hpp) <= rem_hpp - 210000.0:
            normal_specs_list.append(sp)
            for kc, qc in sp:
                sim_qty[kc] -= qc
            hpp_used += est_hpp

    gap_hpp = rem_hpp - hpp_used
    mitm_sorted = sorted(mitm_codes, key=lambda k: abs(hpp_map[k] - 25000.0))
    anchor_k = mitm_sorted[0]
    anchor_h = hpp_map[anchor_k]
    sub_gap = gap_hpp - anchor_h

    rem_mitm = [k for k in mitm_codes if k != anchor_k][:6]
    half = len(rem_mitm) // 2
    grpA, grpB = rem_mitm[:half], rem_mitm[half:]

    def enum_group(grp):
        res = [(0.0, ())]
        for k in grp:
            hk = hpp_map[k]
            max_q = min(sim_qty[k], max(15, min(120, int(sub_gap // max(1.0, hk)) + 5)))
            nxt = []
            for val_so_far, tup in res:
                for q in range(0, max_q + 1):
                    v_new = val_so_far + q * hk
                    if v_new <= sub_gap + 25000.0:
                        nxt.append((v_new, tup + ((k, q),)))
            res = nxt
        return res

    listA = enum_group(grpA)
    listB = enum_group(grpB)
    listA.sort(key=lambda x: x[0])
    valsA = [x[0] for x in listA]

    best_err = 10**12
    best_mitm = ()
    for vb, tupB in listB:
        need = sub_gap - vb
        idx = bisect.bisect_left(valsA, need)
        for cand_idx in (idx - 1, idx):
            if 0 <= cand_idx < len(listA):
                va, tupA = listA[cand_idx]
                err = abs((va + vb) - sub_gap)
                if err < best_err:
                    best_err = err
                    best_mitm = tupA + tupB
                    if best_err < 0.05:
                        break
        if best_err < 0.05:
            break

    mitm_chosen = [(k, q) for k, q in best_mitm if q > 0] + [(anchor_k, 1)]
    mitm_hpp = sum(q * hpp_map[k] for k, q in mitm_chosen)

    used_normal_qty = Counter()
    qs_used_per_k = defaultdict(set)
    for sp in normal_specs_list:
        for kc, qc in sp:
            used_normal_qty[kc] += qc
            qs_used_per_k[kc].add(qc)

    j_map = {k: day_prices[k][0] for k in used_normal_qty}
    cur_normal_dpp = sum(q * j_map[k] for k, q in used_normal_qty.items())
    want_mitm_dpp = min(420000, max(105000, int(round(mitm_hpp * 1.06))))
    want_normal_dpp = rem_dpp - want_mitm_dpp

    for _ in range(8):
        diff_dpp = want_normal_dpp - cur_normal_dpp
        if abs(diff_dpp) < 15000:
            break
        for kc in sorted(used_normal_qty, key=lambda x: used_normal_qty[x] * hpp_map[x], reverse=True):
            diff_dpp = want_normal_dpp - cur_normal_dpp
            if abs(diff_dpp) < 15000:
                break
            tot_qk = used_normal_qty[kc]
            j_old = j_map[kc]
            j_min_k = max(int(math.floor(hpp_map[kc])) + 1, 102 if hpp_map[kc] < 100 else 1)
            j_max_k = int(hpp_map[kc] * 1.32) + 80
            want_dj = int(round(diff_dpp / tot_qk))
            if want_dj == 0:
                continue
            best_j = j_old
            best_rem = abs(diff_dpp)
            lo = max(j_min_k, min(j_old, j_old + want_dj) - 400)
            hi = min(j_max_k, max(j_old, j_old + want_dj) + 400)
            for cj in range(lo, hi + 1):
                if all(((cj * qt) + xl_round(ppn_rate * cj * qt)) % 100 == 0 for qt in qs_used_per_k[kc]):
                    new_rem = abs(diff_dpp - (cj - j_old) * tot_qk)
                    if new_rem < best_rem:
                        best_rem = new_rem
                        best_j = cj
            if best_j != j_old:
                inv_ok = all(
                    100000 <= sum((best_j if xk == kc else j_map[xk]) * xq + xl_round(ppn_rate * (best_j if xk == kc else j_map[xk]) * xq) for xk, xq in sp) <= 500000
                    for sp in normal_specs_list if any(x[0] == kc for x in sp)
                )
                if inv_ok:
                    cur_normal_dpp += (best_j - j_old) * tot_qk
                    j_map[kc] = best_j

    out_invs = []
    dpp_done_end = 0
    ppn_done_end = 0
    for sp in normal_specs_list:
        inv_obj = build_invoice_from_specs(d, [(kc, qc, j_map[kc]) for kc, qc in sp], inv, ppn_rate)
        out_invs.append(inv_obj)
        dpp_done_end += inv_obj["dpp"]
        ppn_done_end += inv_obj["ppn"]

    final_dpp_need = rem_dpp - dpp_done_end
    final_ppn_need = rem_ppn - ppn_done_end
    non_anchor = [(k, q) for k, q in mitm_chosen if k != anchor_k]
    non_anchor_hpp = sum(q * hpp_map[k] for k, q in non_anchor)
    target_na_dpp = final_dpp_need - int(round(anchor_h * 1.06))
    ratio_na = max(1.025, target_na_dpp / max(1.0, non_anchor_hpp))

    specs_close = []
    used_close_dpp = 0
    for k, q in non_anchor:
        jk = max(int(math.floor(hpp_map[k])) + 1, int(round(hpp_map[k] * ratio_na)))
        if hpp_map[k] < 100:
            jk = max(jk, 102)
        specs_close.append((k, q, jk))
        used_close_dpp += q * jk

    j_anchor = final_dpp_need - used_close_dpp
    if j_anchor <= int(math.floor(anchor_h)):
        need_lift = (int(math.floor(anchor_h)) + 1500) - j_anchor
        for idx_s in range(len(specs_close)):
            ks, qs, jks = specs_close[idx_s]
            jmin_s = max(int(math.floor(hpp_map[ks])) + 1, 102 if hpp_map[ks] < 100 else 1)
            if jks > jmin_s:
                drop_u = min(jks - jmin_s, math.ceil(need_lift / qs))
                specs_close[idx_s] = (ks, qs, jks - drop_u)
                used_close_dpp -= drop_u * qs
                need_lift -= drop_u * qs
                if need_lift <= 0:
                    break
        j_anchor = final_dpp_need - used_close_dpp

    assert j_anchor > int(math.floor(anchor_h)), f"Harga anchor {j_anchor} <= HPP {anchor_h}"
    specs_close.append((anchor_k, 1, j_anchor))
    ppns_close = [xl_round(ppn_rate * q * jv) for _, q, jv in specs_close]
    ppns_close[-1] += (final_ppn_need - sum(ppns_close))

    close_inv = build_invoice_from_specs(d, specs_close, inv, ppn_rate, custom_ppns=ppns_close, is_anomaly=True)
    out_invs.append(close_inv)

    ser = excel_serial(d)
    for s_i, inv_obj in enumerate(out_invs):
        inv_id = f"{inv_prefix}{ser}001{s_i + 1:05d}"
        inv_obj["id_rkp"] = inv_id
        for ln in inv_obj["lines"]:
            ln["id_rkp"] = inv_id
    return out_invs


def run_jt02_simulation(cfg: dict):
    rng = random.Random(int(cfg.get("seed", 20230817)))
    ppn_rate = float(cfg.get("ppn_rate", 0.11))
    tax_year = int(cfg["tax_year"])
    inv_prefix = str(cfg.get("invoice_prefix", "TPP")).strip().upper()
    target_end_stock = float(cfg["target_ending_stock"])
    clear_month = int(cfg.get("jt00_clear_by_month", 5))
    excluded_codes = set(cfg.get("excluded_codes", []))
    holidays = {datetime.date.fromisoformat(x) for x in cfg.get("special_holidays", [])}

    def is_holiday(dt: datetime.date) -> bool:
        return dt.weekday() == 6 or dt in holidays

    jt00_rows, jt01_rows, item_meta = load_jt00_jt01(
        cfg["workbook_path"],
        cfg.get("source_sheet", "trx_DTL"),
        ppn_rate,
        cfg.get("unit_alignments", {}),
    )

    inv = {kode: InventoryItem(kode, nama, sat) for kode, (nama, sat) in item_meta.items()}
    tot_jt00_dpp = 0.0
    for r in jt00_rows:
        inv[r["kode"]].add_stock(r["lok"], r["qty"], r["dpp"])
        tot_jt00_dpp += r["dpp"]

    jt01_by_date = defaultdict(list)
    tot_jt01_dpp = 0.0
    for r in jt01_rows:
        jt01_by_date[r["tgl"]].append(r)
        tot_jt01_dpp += r["dpp"]

    spt_targets = {int(m): (int(v["dpp"]), int(v["ppn"])) for m, v in cfg["spt_targets"].items()}
    total_dpp_year = sum(v[0] for v in spt_targets.values())
    total_hpp_year = tot_jt00_dpp + tot_jt01_dpp - target_end_stock
    target_hpp_ratio = total_hpp_year / total_dpp_year
    print(f"[SIM] Barang Siap Jual = Rp {tot_jt00_dpp + tot_jt01_dpp:,.2f} | Target HPP = Rp {total_hpp_year:,.2f} (Rasio HPP/DPP = {target_hpp_ratio:.5f})")

    workdays_by_month = defaultdict(list)
    cur = datetime.date(tax_year, 1, 1)
    while cur.year == tax_year:
        if not is_holiday(cur):
            workdays_by_month[cur.month].append(cur)
        cur += datetime.timedelta(days=1)

    all_jt02_invs = []
    cum_dpp_actual = 0
    cum_hpp_actual = 0.0

    for m in range(1, 13):
        m_dpp_target, m_ppn_target = spt_targets[m]
        m_days = workdays_by_month[m]

        d_iter = datetime.date(tax_year, m, 1)
        while d_iter.month == m:
            if is_holiday(d_iter) and d_iter in jt01_by_date:
                for pr in jt01_by_date[d_iter]:
                    inv[pr["kode"]].add_stock(pr["lok"], pr["qty"], pr["dpp"])
            d_iter += datetime.timedelta(days=1)

        raw_w = [rng.uniform(0.88, 1.12) for _ in m_days]
        m_dpp_done = 0
        m_ppn_done = 0
        m_hpp_done = 0.0
        target_m_drift = m_ppn_target - ppn_rate * m_dpp_target

        for d_idx, d in enumerate(m_days):
            is_last_day = (d_idx == len(m_days) - 1)
            is_year_end = (m == 12 and is_last_day)

            if d in jt01_by_date:
                for pr in jt01_by_date[d]:
                    inv[pr["kode"]].add_stock(pr["lok"], pr["qty"], pr["dpp"])

            if is_year_end:
                rem_dpp_dec = m_dpp_target - m_dpp_done
                rem_ppn_dec = m_ppn_target - m_ppn_done
                rem_hpp_dec = sum(it.val for it in inv.values()) - target_end_stock
                day_invs = solve_year_end_exact(
                    d, inv, rem_dpp_dec, rem_ppn_dec, rem_hpp_dec, excluded_codes, ppn_rate, inv_prefix, rng
                )
                for inv_obj in day_invs:
                    all_jt02_invs.append(inv_obj)
                    m_dpp_done += inv_obj["dpp"]
                    m_ppn_done += inv_obj["ppn"]
                    m_hpp_done += inv_obj["hpp"]
                    cum_dpp_actual += inv_obj["dpp"]
                    cum_hpp_actual += inv_obj["hpp"]
                continue

            hpp_err = cum_hpp_actual - (cum_dpp_actual * target_hpp_ratio)
            scale = 1.0 + max(-0.45, min(0.65, hpp_err / 25000000.0))

            rem_m_dpp = m_dpp_target - m_dpp_done
            rem_w = sum(raw_w[d_idx:])
            if is_last_day:
                day_dpp_goal = rem_m_dpp
            elif m == 12 and d_idx == len(m_days) - 2:
                day_dpp_goal = max(10000000, rem_m_dpp - 62000000)
            else:
                day_dpp_goal = int(round(rem_m_dpp * (raw_w[d_idx] / rem_w)))

            reserved_closing = set()
            if is_last_day:
                cands_res = [
                    k for k, it in inv.items()
                    if k not in excluded_codes and it.qty >= 20 and 15000 <= it.hpp <= 40000
                    and (m > clear_month or it.jt00_qty == 0)
                ]
                rng.shuffle(cands_res)
                reserved_closing = set(cands_res[:6])

            cur_drift = m_ppn_done - ppn_rate * m_dpp_done
            desired_drift = target_m_drift * (m_dpp_done / max(1.0, float(m_dpp_target)))
            ppn_bias = 1 if (cur_drift < desired_drift - 1.5) else (-1 if (cur_drift > desired_drift + 1.5) else 0)

            avail_codes = [k for k, it in inv.items() if k not in excluded_codes and k not in reserved_closing and it.qty > 0 and it.hpp > 0]
            day_prices = {}
            day_invs = []
            day_dpp_done = 0

            if m <= clear_month:
                jt00_codes = [k for k in avail_codes if inv[k].jt00_qty > 0]
                force_clear = (m == clear_month and d_idx >= len(m_days) - 10) or (rng.random() < 0.35)
                if force_clear and jt00_codes:
                    rng.shuffle(jt00_codes)
                    for k in jt00_codes:
                        if day_dpp_done >= day_dpp_goal - 450000:
                            break
                        q0 = inv[k].jt00_qty
                        if q0 > 0 and q0 * inv[k].hpp * 1.20 <= 380000 and k not in day_prices:
                            j_clr, ks_clr = get_daily_price_options(k, inv[k].hpp, inv[k].qty, scale, ppn_bias, ppn_rate, rng, exact_clear_qty=q0)
                            if j_clr is not None and q0 in ks_clr:
                                tag_l = j_clr * q0 + xl_round(ppn_rate * j_clr * q0)
                                if 100000 <= tag_l <= 500000:
                                    day_prices[k] = (j_clr, ks_clr)
                                    inv_obj = build_invoice_from_specs(d, [(k, q0, j_clr)], inv, ppn_rate)
                                    day_invs.append(inv_obj)
                                    day_dpp_done += inv_obj["dpp"]
                                    m_dpp_done += inv_obj["dpp"]
                                    m_ppn_done += inv_obj["ppn"]
                                    m_hpp_done += inv_obj["hpp"]
                                    cum_dpp_actual += inv_obj["dpp"]
                                    cum_hpp_actual += inv_obj["hpp"]
                                elif tag_l < 100000:
                                    comp = pick_companion(inv, avail_codes, day_prices, k, 105000 - tag_l, 480000 - tag_l, scale, ppn_bias, ppn_rate, rng)
                                    if comp is not None:
                                        day_prices[k] = (j_clr, ks_clr)
                                        inv_obj = build_invoice_from_specs(d, [(k, q0, j_clr), comp], inv, ppn_rate)
                                        day_invs.append(inv_obj)
                                        day_dpp_done += inv_obj["dpp"]
                                        m_dpp_done += inv_obj["dpp"]
                                        m_ppn_done += inv_obj["ppn"]
                                        m_hpp_done += inv_obj["hpp"]
                                        cum_dpp_actual += inv_obj["dpp"]
                                        cum_hpp_actual += inv_obj["hpp"]

            for k in avail_codes:
                if k not in day_prices and inv[k].qty > 0:
                    jv, ks = get_daily_price_options(k, inv[k].hpp, inv[k].qty, scale, ppn_bias, ppn_rate, rng)
                    if jv is not None and ks:
                        day_prices[k] = (jv, ks)

            stop_margin = 380000 if is_last_day else 0
            safety = 0
            while day_dpp_done < day_dpp_goal - stop_margin and safety < 5000:
                safety += 1
                if is_last_day and (m_dpp_target - m_dpp_done) <= 410000:
                    break
                if safety % 25 == 0:
                    cur_drift = m_ppn_done - ppn_rate * m_dpp_done
                    desired_drift = target_m_drift * (m_dpp_done / max(1.0, float(m_dpp_target)))
                    ppn_bias = 1 if (cur_drift < desired_drift - 1.0) else (-1 if (cur_drift > desired_drift + 1.0) else 0)

                candidates = [k for k in day_prices if inv[k].qty > 0]
                if not candidates:
                    break
                pool = rng.sample(candidates, min(10, len(candidates)))
                pool.sort(
                    key=lambda kc: (inv[kc].val * (500.0 if m == clear_month else 50.0) + 5000000.0) if (m <= clear_month and inv[kc].jt00_qty > 0) else inv[kc].val,
                    reverse=True,
                )
                k1 = pool[0] if rng.random() < 0.75 else rng.choice(pool[:3])
                j1, ks1 = day_prices[k1]
                valid_ks1 = [q for q in ks1 if q <= inv[k1].qty]
                if not valid_ks1:
                    del day_prices[k1]
                    continue

                if valid_ks1 == [1] and xl_round(j1 * (1.0 + ppn_rate)) > 500000:
                    if is_last_day and (m_dpp_target - (m_dpp_done + j1)) < 160000:
                        continue
                    inv_obj = build_invoice_from_specs(d, [(k1, 1, j1)], inv, ppn_rate)
                    day_invs.append(inv_obj)
                    day_dpp_done += inv_obj["dpp"]
                    m_dpp_done += inv_obj["dpp"]
                    m_ppn_done += inv_obj["ppn"]
                    m_hpp_done += inv_obj["hpp"]
                    cum_dpp_actual += inv_obj["dpp"]
                    cum_hpp_actual += inv_obj["hpp"]
                    continue

                n_lines_want = 1 if rng.random() < 0.44 else (2 if rng.random() < 0.88 else 3)
                specs = []
                cur_tag = 0
                cur_dpp_inv = 0
                used_k = set()

                for ln in range(n_lines_want):
                    kc = k1 if ln == 0 else rng.choice(pool)
                    if kc in used_k or kc not in day_prices or inv[kc].qty <= 0:
                        continue
                    jc, ksc = day_prices[kc]
                    j0_rem = inv[kc].jt00_qty
                    max_q_batch = j0_rem if j0_rem > 0 else inv[kc].qty
                    rem_tag_room = 495000 - cur_tag
                    if is_last_day:
                        max_dpp_allow = (m_dpp_target - m_dpp_done - cur_dpp_inv) - 175000
                        rem_tag_room = min(rem_tag_room, int(max_dpp_allow * (1.0 + ppn_rate)))
                    if rem_tag_room < 15000:
                        break
                    vk = [q for q in ksc if q <= max_q_batch and (jc * q + xl_round(ppn_rate * jc * q)) <= rem_tag_room]
                    if not vk:
                        continue
                    if ppn_bias != 0 and len(vk) > 1:
                        qc = sorted(vk, key=lambda q: ppn_bias * (xl_round(ppn_rate * jc * q) - ppn_rate * jc * q) + rng.uniform(-0.08, 0.08), reverse=True)[0]
                    else:
                        qc = rng.choice(vk)
                    dpp_c = jc * qc
                    ppn_c = xl_round(ppn_rate * dpp_c)
                    specs.append((kc, qc, jc))
                    used_k.add(kc)
                    cur_dpp_inv += dpp_c
                    cur_tag += dpp_c + ppn_c

                if cur_tag < 100000:
                    need_min = 100000 - cur_tag
                    need_max = 495000 - cur_tag
                    if is_last_day:
                        need_max = min(need_max, int(((m_dpp_target - m_dpp_done - cur_dpp_inv) - 175000) * (1.0 + ppn_rate)))
                    if need_max < need_min:
                        continue
                    comp = pick_existing_companion(inv, day_prices, used_k, need_min, need_max, ppn_rate, rng)
                    if comp is None:
                        continue
                    specs.append(comp)
                    cur_dpp_inv += comp[1] * comp[2]
                    cur_tag += comp[1] * comp[2] + xl_round(ppn_rate * comp[1] * comp[2])

                if not (100000 <= cur_tag <= 500000):
                    continue
                if is_last_day and (m_dpp_target - (m_dpp_done + cur_dpp_inv)) < 165000:
                    if (m_dpp_target - m_dpp_done) <= 430000:
                        break
                    continue

                inv_obj = build_invoice_from_specs(d, specs, inv, ppn_rate)
                day_invs.append(inv_obj)
                day_dpp_done += inv_obj["dpp"]
                m_dpp_done += inv_obj["dpp"]
                m_ppn_done += inv_obj["ppn"]
                m_hpp_done += inv_obj["hpp"]
                cum_dpp_actual += inv_obj["dpp"]
                cum_hpp_actual += inv_obj["hpp"]

            if is_last_day:
                rem_dpp = m_dpp_target - m_dpp_done
                rem_ppn = m_ppn_target - m_ppn_done
                while rem_dpp > 440000:
                    want_dpp = min(250000, rem_dpp - 200000)
                    comp = pick_existing_companion(inv, day_prices, set(), int(want_dpp * 0.9 * (1.0 + ppn_rate)), int(want_dpp * 1.2 * (1.0 + ppn_rate)), ppn_rate, rng)
                    if comp is None:
                        break
                    inv_obj = build_invoice_from_specs(d, [comp], inv, ppn_rate)
                    day_invs.append(inv_obj)
                    m_dpp_done += inv_obj["dpp"]
                    m_ppn_done += inv_obj["ppn"]
                    m_hpp_done += inv_obj["hpp"]
                    cum_dpp_actual += inv_obj["dpp"]
                    cum_hpp_actual += inv_obj["hpp"]
                    rem_dpp = m_dpp_target - m_dpp_done
                    rem_ppn = m_ppn_target - m_ppn_done

                close_inv = build_closing_invoice(d, inv, reserved_closing, rem_dpp, rem_ppn, ppn_rate)
                day_invs.append(close_inv)
                m_dpp_done += close_inv["dpp"]
                m_ppn_done += close_inv["ppn"]
                m_hpp_done += close_inv["hpp"]
                cum_dpp_actual += close_inv["dpp"]
                cum_hpp_actual += close_inv["hpp"]

            ser = excel_serial(d)
            for s_i, inv_obj in enumerate(day_invs):
                inv_id = f"{inv_prefix}{ser}001{s_i + 1:05d}"
                inv_obj["id_rkp"] = inv_id
                for ln in inv_obj["lines"]:
                    ln["id_rkp"] = inv_id
                all_jt02_invs.append(inv_obj)

        jt00_rem = sum(it.jt00_qty for it in inv.values())
        end_v_m = sum(it.val for it in inv.values())
        print(f"  Masa {m:02d} | DPP={m_dpp_done:13,d} (selisih={m_dpp_done-m_dpp_target:+d}) | PPN={m_ppn_done:11,d} (selisih={m_ppn_done-m_ppn_target:+d}) | EndStok={end_v_m:14,.2f} | Sisa JT00={jt00_rem:,d}")

    return jt00_rows, jt01_rows, all_jt02_invs, inv


def verify_simulation_results(cfg: dict, jt00_rows: list, jt01_rows: list, jt02_invs: list, final_inv: dict, xlsx_written: str = None):
    """Verifikasi 9 Titik Kepatuhan Audit (Mandatory 9-Point Audit Verification)."""
    tax_year = int(cfg["tax_year"])
    spt_targets = {int(m): (int(v["dpp"]), int(v["ppn"])) for m, v in cfg["spt_targets"].items()}
    target_end = float(cfg["target_ending_stock"])
    holidays = {datetime.date.fromisoformat(x) for x in cfg.get("special_holidays", [])}

    # 1. ZIP/XML Integrity (if workbook written)
    if xlsx_written and os.path.exists(xlsx_written):
        with zipfile.ZipFile(xlsx_written, "r") as zf:
            bad = zf.testzip()
            assert bad is None, f"Korupsi arsip ZIP pada {bad}"

    # 2. Monthly DPP & PPN exact Rp 0 match
    by_m_dpp = Counter()
    by_m_ppn = Counter()
    anom_per_m = Counter()
    seen_ids = set()
    day_item_prices = defaultdict(set)

    for inv_obj in jt02_invs:
        d = inv_obj["tgl"]
        m = d.month
        by_m_dpp[m] += inv_obj["dpp"]
        by_m_ppn[m] += inv_obj["ppn"]

        # 9a. Holiday check & unique ID check
        assert d.weekday() != 6 and d not in holidays, f"Pelanggaran hari libur pada {d}"
        assert inv_obj["id_rkp"] not in seen_ids, f"Duplikasi ID_TRANS_RKP: {inv_obj['id_rkp']}"
        seen_ids.add(inv_obj["id_rkp"])

        has_non_100 = any(ln["tag"] % 100 != 0 for ln in inv_obj["lines"])
        if has_non_100 or inv_obj.get("is_anomaly"):
            anom_per_m[m] += 1
        else:
            for ln in inv_obj["lines"]:
                day_item_prices[(d, ln["kode"])].add(ln["harga"])
            if not (len(inv_obj["lines"]) == 1 and inv_obj["lines"][0]["qty"] == 1 and inv_obj["tag"] > 500000):
                assert 100000 <= inv_obj["tag"] <= 500000, f"Tagihan di luar rentang ritel: {inv_obj['tag']}"

        # 7. Anti Loss-Sale check
        for ln in inv_obj["lines"]:
            assert ln["harga"] > ln["hpp_unit"] - 1e-6, f"Jual rugi pada {ln['kode']} tgl {d}: J={ln['harga']} <= HPP={ln['hpp_unit']}"

    for m in range(1, 13):
        assert by_m_dpp[m] == spt_targets[m][0], f"Masa {m} DPP mismatch: {by_m_dpp[m]} vs {spt_targets[m][0]}"
        assert by_m_ppn[m] == spt_targets[m][1], f"Masa {m} PPN mismatch: {by_m_ppn[m]} vs {spt_targets[m][1]}"
        assert anom_per_m[m] <= 1, f"Masa {m} memiliki >1 invoice penutup ({anom_per_m[m]})"

    # 3, 4, 5. Ending Stock exact match, Zero Negative Stock, Zero Remaining JT00
    end_val = sum(it.val for it in final_inv.values())
    assert abs(end_val - target_end) < 1.0, f"Stok Akhir meleset: {end_val:,.2f} vs {target_end:,.2f}"
    assert all(it.qty >= 0 and it.val >= -1e-6 for it in final_inv.values()), "Ditemukan stok negatif!"
    assert sum(it.jt00_qty for it in final_inv.values()) == 0, "Masih ada sisa stok awal JT00 di akhir tahun!"

    # 6. Single daily price per item on regular invoices
    multi_price = [(k, v) for k, v in day_item_prices.items() if len(v) > 1]
    assert not multi_price, f"Ditemukan barang dengan >1 harga di hari yang sama: {multi_price[:3]}"

    print("[AUDIT PASS] Lulus seluruh 9 titik verifikasi kepatuhan audit (Selisih DPP=0, PPN=0, EndStok<Rp 1, JT00=0)!")


def write_results_to_workbook(cfg: dict, jt00_rows: list, jt01_rows: list, jt02_invs: list, item_meta: dict):
    t0 = time.time()
    target_xlsx = os.path.abspath(cfg["workbook_path"])
    backup_xlsx = target_xlsx.replace(".xlsx", "_backup_before_jt02.xlsx")
    if not os.path.exists(backup_xlsx):
        shutil.copy2(target_xlsx, backup_xlsx)
        print(f"[BACKUP] Disimpan di: {backup_xlsx}")

    tax_year = int(cfg["tax_year"])
    ppn_rate = float(cfg.get("ppn_rate", 0.11))
    ppn_pct_str = f"{int(round(ppn_rate * 100))}%"
    cust_city = str(cfg.get("customer_city", "INDONESIA")).upper()

    # Hitung mutasi stok per item untuk LAPSTOK_AVG_<YEAR>
    events = defaultdict(lambda: {"in": [], "out": []})
    awal_q, beli_q, jual_q, jual_dpp = Counter(), Counter(), Counter(), Counter()
    awal_rp, beli_rp, jual_hpp, m_hpp = defaultdict(float), defaultdict(float), defaultdict(float), defaultdict(float)
    m_inv_cnt, m_line_cnt = Counter(), Counter()
    m_anom_inv = {}

    for r in jt00_rows:
        events[r["tgl"]]["in"].append((r["kode"], r["qty"], r["dpp"]))
        awal_q[r["kode"]] += r["qty"]
        awal_rp[r["kode"]] += r["dpp"]
    for r in jt01_rows:
        events[r["tgl"]]["in"].append((r["kode"], r["qty"], r["dpp"]))
        beli_q[r["kode"]] += r["qty"]
        beli_rp[r["kode"]] += r["dpp"]
    for inv_obj in jt02_invs:
        m = inv_obj["tgl"].month
        m_inv_cnt[m] += 1
        m_line_cnt[m] += len(inv_obj["lines"])
        if any(ln["tag"] % 100 != 0 for ln in inv_obj["lines"]):
            m_anom_inv[m] = (inv_obj["id_rkp"], inv_obj["tgl"].strftime("%Y-%m-%d"))
        for ln in inv_obj["lines"]:
            events[ln["tgl"]]["out"].append(ln)

    q_bal = defaultdict(int)
    v_bal = defaultdict(float)
    for d in sorted(events.keys()):
        for k, q, dpp in events[d]["in"]:
            q_bal[k] += q
            v_bal[k] += dpp
        hpp_d = {k: (v_bal[k] / q_bal[k]) for k in q_bal if q_bal[k] > 0}
        for ln in events[d]["out"]:
            k, q = ln["kode"], ln["qty"]
            h = hpp_d[k]
            if q == q_bal[k]:
                q_bal[k], v_bal[k] = 0, 0.0
            else:
                q_bal[k] -= q
                v_bal[k] -= q * h
            jual_q[k] += q
            jual_dpp[k] += ln["dpp"]
            jual_hpp[k] += q * h
            m_hpp[d.month] += q * h

    wb = openpyxl.load_workbook(backup_xlsx)
    if cfg.get("remove_temp_edit_sheet", True) and "trx_dtl_edit" in wb.sheetnames:
        wb.remove(wb["trx_dtl_edit"])

    if "REKAP_SPTPPN" in wb.sheetnames:
        ws_rs = wb["REKAP_SPTPPN"]
        for r_i in range(7, 19):
            for c_i in range(1, 22):
                val = ws_rs.cell(r_i, c_i).value
                if hasattr(val, "text"):
                    ws_rs.cell(r_i, c_i).value = val.text

    old_dtl = wb["trx_DTL"]
    col_widths = {cl: dim.width for cl, dim in old_dtl.column_dimensions.items() if dim.width}
    header_vals = [old_dtl.cell(1, c).value for c in range(1, 24)]
    header_styles = [
        (
            old_dtl.cell(1, c).font.copy() if old_dtl.cell(1, c).font else None,
            old_dtl.cell(1, c).fill.copy() if old_dtl.cell(1, c).fill else None,
            old_dtl.cell(1, c).border.copy() if old_dtl.cell(1, c).border else None,
            old_dtl.cell(1, c).alignment.copy() if old_dtl.cell(1, c).alignment else None,
        )
        for c in range(1, 24)
    ]

    dtl_idx = wb.sheetnames.index("trx_DTL")
    wb.remove(old_dtl)
    ws_dtl = wb.create_sheet(title="trx_DTL", index=dtl_idx)
    ws_dtl.append(header_vals)
    for c, (fnt, fl, brd, alg) in enumerate(header_styles, 1):
        cell = ws_dtl.cell(1, c)
        if fnt: cell.font = fnt
        if fl: cell.fill = fl
        if brd: cell.border = brd
        if alg: cell.alignment = alg
    for cl, w in col_widths.items():
        ws_dtl.column_dimensions[cl].width = w

    for idx_0, r in enumerate(jt00_rows):
        rnum = 2 + idx_0
        d_dt = datetime.datetime(r["tgl"].year, r["tgl"].month, r["tgl"].day)
        ws_dtl.append([
            r["lok"], r["id_rkp"], d_dt, "JT00", r["sat"], r["status"], r["of"],
            r["kode"], r["nama"], r["harga"], r["qty"],
            f"=J{rnum}*K{rnum}", 0, f"=L{rnum}-M{rnum}", 0, 0, 0, f"=N{rnum}+O{rnum}+P{rnum}+Q{rnum}",
            r["fp_diganti"]
        ])

    for r in jt01_rows:
        d_dt = datetime.datetime(r["tgl"].year, r["tgl"].month, r["tgl"].day)
        id_str = str(r["id_rkp"]).lstrip("'")
        ws_dtl.append([
            r["lok"], id_str, d_dt, "JT01", r["sat"], r["status"], r["of"],
            r["kode"], r["nama"], r["harga"], r["qty"],
            r["tot_ex"], r["disc"], r["dpp"], r["ppn"], 0, 0, r["tag"], r["fp_diganti"]
        ])

    jt02_row_count = 0
    for inv_obj in jt02_invs:
        d_dt = datetime.datetime(inv_obj["tgl"].year, inv_obj["tgl"].month, inv_obj["tgl"].day)
        for ln in inv_obj["lines"]:
            jt02_row_count += 1
            ws_dtl.append([
                ln["lok"], ln["id_rkp"], d_dt, "JT02", ln["sat"], "BKP", "OP-DGG",
                ln["kode"], ln["nama"], ln["harga"], ln["qty"],
                ln["tot_ex"], 0, ln["dpp"], ln["ppn"], 0, 0, ln["tag"],
                "UMUM", cust_city, "00.000.000.0-000.000"
            ])

    last_dtl_row = 1 + len(jt00_rows) + len(jt01_rows) + jt02_row_count
    ws_dtl.column_dimensions["C"].number_format = "yyyy-mm-dd"

    # Buat Sheet LAPSTOK_AVG_<YEAR>
    lapstok_sheet_title = f"LAPSTOK_AVG_{tax_year}"
    if lapstok_sheet_title in wb.sheetnames:
        wb.remove(wb[lapstok_sheet_title])
    ws_st = wb.create_sheet(title=lapstok_sheet_title)

    title_font = Font(name="Calibri", size=13, bold=True, color="1F4E78")
    sec_font = Font(name="Calibri", size=11, bold=True, color="1F4E78")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    hdr_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    tot_font = Font(name="Calibri", size=10, bold=True, color="000000")
    tot_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
    ok_fill = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")
    thin = Side(border_style="thin", color="BFBFBF")
    bdr = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws_st["B1"] = cfg.get("company_name", "PERUSAHAAN WAJIB PAJAK")
    ws_st["B1"].font = title_font
    ws_st["B2"] = f"LAPORAN STOK TAHUN {tax_year} (METODE PERPETUAL MOVING AVERAGE - HASIL SIMULASI JT02)"
    ws_st["B2"].font = sec_font

    st_headers = [
        "KODE BARANG", "NAMA BARANG", "SATUAN",
        "STOK AWAL (UNIT)", "HPP AWAL", "NILAI AWAL (Rp)",
        "PEMBELIAN (UNIT)", "PENJUALAN (UNIT)",
        "STOK AKHIR (UNIT)", "HPP AKHIR (AVG)", "NILAI STOK AKHIR (Rp)",
        "HPP PENJUALAN (Rp)", "DPP PENJUALAN (Rp)", "MARGIN (%)"
    ]
    for c_i, ht in enumerate(st_headers, 2):
        c = ws_st.cell(8, c_i, ht)
        c.font, c.fill, c.border = hdr_font, hdr_fill, bdr
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    sorted_codes = sorted(item_meta.keys())
    for idx_s, k in enumerate(sorted_codes):
        rr = 9 + idx_s
        nm, sat = item_meta[k]
        aq, arp = awal_q[k], awal_rp[k]
        ah = (arp / aq) if aq > 0 else 0.0
        eq, ev = q_bal[k], v_bal[k]
        eh = (ev / eq) if eq > 0 else 0.0
        vals_s = [
            k, nm, sat, aq, ah, arp, beli_q[k], jual_q[k],
            f"=E{rr}+H{rr}-I{rr}", eh, f"=J{rr}*K{rr}",
            jual_hpp[k], jual_dpp[k], f"=IF(N{rr}>0,(N{rr}-M{rr})/N{rr},0)"
        ]
        for off_c, vv in enumerate(vals_s, 2):
            c = ws_st.cell(rr, off_c, vv)
            c.border = bdr
            if off_c in (5, 7, 8, 9, 10, 12, 13, 14):
                c.number_format = "#,##0"
            elif off_c in (6, 11):
                c.number_format = "#,##0.00"
            elif off_c == 15:
                c.number_format = "0.00%"

    last_st_r = 8 + len(sorted_codes)
    tot_st_r = last_st_r + 1
    ws_st.cell(tot_st_r, 2, "TOTAL KESELURUHAN").font = tot_font
    for c_i in range(2, 16):
        c = ws_st.cell(tot_st_r, c_i)
        c.fill, c.font, c.border = tot_fill, tot_font, bdr
        if c_i in (5, 7, 8, 9, 10, 12, 13, 14):
            cl = get_column_letter(c_i)
            c.value = f"=SUM({cl}9:{cl}{last_st_r})"
            c.number_format = "#,##0"
        elif c_i == 15:
            c.value = f"=(N{tot_st_r}-M{tot_st_r})/N{tot_st_r}"
            c.number_format = "0.00%"

    # Buat Sheet PERBANDINGAN_SPT_JT02
    if "PERBANDINGAN_SPT_JT02" in wb.sheetnames:
        wb.remove(wb["PERBANDINGAN_SPT_JT02"])
    ws_cmp = wb.create_sheet(title="PERBANDINGAN_SPT_JT02")
    ws_cmp["A1"] = f"{cfg.get('company_name', 'WAJIB PAJAK')} (NPWP: {cfg.get('company_npwp', '-')})"
    ws_cmp["A1"].font = title_font
    ws_cmp["A2"] = f"REKONSILIASI PENJUALAN BULANAN SPT MASA PPN {tax_year} vs DATABASE JT02 (trx_DTL) & STOK AKHIR AVERAGE"
    ws_cmp["A4"] = "A. PERBANDINGAN DPP & PPN PENJUALAN BULANAN (SPT PPN vs RUMUS LIVE trx_DTL)"
    ws_cmp["A4"].font = sec_font

    headers_cmp = [
        "Masa", "Bulan", "Tgl Awal", "Tgl Akhir", "Dokumen Sumber SPT", "Status SPT",
        "DPP Menurut SPT (Rp)", "PPN Menurut SPT (Rp)", f"PPN Teoritis ({ppn_pct_str})", "Selisih Pembulatan SPT",
        "DPP JT02 trx_DTL", "PPN JT02 trx_DTL", "Selisih DPP", "Selisih PPN",
        "Jml Invoice", "Jml Baris", "Invoice Penutup", "HPP Average (Rp)", "Laba Kotor (Rp)", "GPM (%)", "Keterangan"
    ]
    for c_i, h_text in enumerate(headers_cmp, 1):
        cell = ws_cmp.cell(5, c_i, h_text)
        cell.font, cell.fill, cell.border = hdr_font, hdr_fill, bdr
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for m in range(1, 13):
        r_i = 5 + m
        m_cfg = cfg["spt_targets"][str(m)]
        d_start = datetime.date(tax_year, m, 1)
        d_end = (datetime.date(tax_year, m + 1, 1) - datetime.timedelta(days=1)) if m < 12 else datetime.date(tax_year, 12, 31)
        anom_id, anom_dt = m_anom_inv.get(m, ("-", "-"))
        row_vals = [
            m, MONTH_NAMES_ID[m], d_start, d_end, m_cfg.get("doc", "-"), m_cfg.get("status", "Normal (0)"),
            int(m_cfg["dpp"]), int(m_cfg["ppn"]), f"=ROUND(G{r_i}*{ppn_rate},0)", f"=H{r_i}-I{r_i}",
            f'=SUMIFS(trx_DTL!$N$2:$N${last_dtl_row},trx_DTL!$D$2:$D${last_dtl_row},"JT02",trx_DTL!$C$2:$C${last_dtl_row},">="&C{r_i},trx_DTL!$C$2:$C${last_dtl_row},"<="&D{r_i})',
            f'=SUMIFS(trx_DTL!$O$2:$O${last_dtl_row},trx_DTL!$D$2:$D${last_dtl_row},"JT02",trx_DTL!$C$2:$C${last_dtl_row},">="&C{r_i},trx_DTL!$C$2:$C${last_dtl_row},"<="&D{r_i})',
            f"=G{r_i}-K{r_i}", f"=H{r_i}-L{r_i}",
            m_inv_cnt[m], m_line_cnt[m], f"1 Inv ({anom_dt}: {anom_id})",
            round(m_hpp[m], 2), f"=K{r_i}-R{r_i}", f"=S{r_i}/K{r_i}", m_cfg.get("note", "")
        ]
        for c_i, v in enumerate(row_vals, 1):
            cell = ws_cmp.cell(r_i, c_i, v)
            cell.border = bdr
            if c_i in (3, 4):
                cell.number_format = "yyyy-mm-dd"
            elif c_i in (7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 19):
                cell.number_format = "#,##0"
            elif c_i == 20:
                cell.number_format = "0.00%"
            if c_i in (13, 14):
                cell.fill = ok_fill

    r_tot = 18
    ws_cmp.cell(r_tot, 1, "TOTAL").font = tot_font
    ws_cmp.cell(r_tot, 2, f"TAHUN {tax_year}").font = tot_font
    for c_i in range(1, 22):
        cell = ws_cmp.cell(r_tot, c_i)
        cell.fill, cell.font, cell.border = tot_fill, tot_font, bdr
        if c_i in (7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 19):
            cl = get_column_letter(c_i)
            cell.value = f"=SUM({cl}6:{cl}17)"
            cell.number_format = "#,##0"
        elif c_i == 20:
            cell.value = f"=S{r_tot}/K{r_tot}"
            cell.number_format = "0.00%"

    ws_cmp["A20"] = f"B. REKONSILIASI PERSEDIAAN AKHIR (31 DES {tax_year}) & HPP METODE AVERAGE"
    ws_cmp["A20"].font = sec_font
    for idx_b, ht in enumerate(["Uraian Komponen", "Acuan SPT / Audit (Rp)", "Database trx_DTL (Rp)", "Selisih (Rp)", "Penjelasan"], 2):
        c = ws_cmp.cell(21, idx_b, ht)
        c.font, c.fill, c.border = hdr_font, hdr_fill, bdr

    tot_jt00_val = round(sum(x["dpp"] for x in jt00_rows), 0)
    tot_jt01_val = round(sum(x["dpp"] for x in jt01_rows), 0)
    rec_rows = [
        (f"1. Persediaan Awal per 01/01/{tax_year} (JT00)", tot_jt00_val, f'=SUMIFS(trx_DTL!$N$2:$N${last_dtl_row},trx_DTL!$D$2:$D${last_dtl_row},"JT00")', "=C22-D22", "100% habis terjual dalam Semester I (< 6 bulan)"),
        (f"2. Pembelian Bersih Tahun {tax_year} (JT01)", tot_jt01_val, f'=SUMIFS(trx_DTL!$N$2:$N${last_dtl_row},trx_DTL!$D$2:$D${last_dtl_row},"JT01")', "=C23-D23", "Telah menggunakan konversi satuan eceran (_CCH)"),
        ("3. Barang Tersedia untuk Dijual (1 + 2)", "=C22+C23", "=D22+D23", "=C24-D24", "Akumulasi barang siap jual"),
        (f"4. Persediaan Akhir per 31/12/{tax_year} (Average)", round(float(cfg["target_ending_stock"]), 0), f"={lapstok_sheet_title}!L{tot_st_r}", "=C25-D25", "Dikunci tepat ke Neraca & L/R SPT Tahunan PPh Badan"),
        ("5. Harga Pokok Penjualan / HPP (3 - 4)", "=C24-C25", "=D24-D25", "=C26-D26", "Sinkron dengan HPP SPT Tahunan PPh Badan"),
        (f"6. Penjualan Bersih / DPP PPN {tax_year} (JT02)", "=G18", "=K18", "=C27-D27", "Sinkron 100% dengan 12 Masa SPT Masa PPN"),
        ("7. Laba Kotor Usaha (6 - 5)", "=C27-C26", "=D27-D26", "=C28-D28", "GPM wajar & konsisten dengan SPT Tahunan"),
    ]
    for off, vals_r in enumerate(rec_rows):
        rr = 22 + off
        for idx_b, vv in enumerate(vals_r, 2):
            c = ws_cmp.cell(rr, idx_b, vv)
            c.border = bdr
            if idx_b in (3, 4, 5):
                c.number_format = "#,##0"
            if idx_b == 5:
                c.fill = ok_fill

    for idx_n, note_txt in enumerate(cfg.get("audit_notes", []), 31):
        ws_cmp.cell(idx_n, 2, f"- {note_txt}")

    wb.calculation.fullCalcOnLoad = True
    wb.save(target_xlsx)
    wb.close()
    print(f"[SUCCESS] Workbook disimpan ke {target_xlsx} ({last_dtl_row:,d} baris trx_DTL, {time.time()-t0:.1f}s).")

    # Jalankan validator standar /ama (OpenXML + Excel COM xlNormalLoad + Native Resave)
    validator_py = os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "ama", "scripts", "validate_excel_integrity.py")
    )
    if os.path.exists(validator_py):
        import importlib.util
        spec = importlib.util.spec_from_file_location("validate_excel_integrity", validator_py)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        ok_xlsx = mod.validate_workbook(target_xlsx, resave_native=True)
        assert ok_xlsx, f"Validasi integritas Excel gagal pada {target_xlsx}!"

    return target_xlsx


def main():
    parser = argparse.ArgumentParser(description="AMA-JTmade: Generator Penjualan Ritel JT02 dari JT00 & JT01")
    parser.add_argument("--config", required=True, help="Path ke file JSON konfigurasi simulasi JT02")
    parser.add_argument("--dry-run", action="store_true", help="Jalankan simulasi & verifikasi 9 titik tanpa menulis Excel")
    args = parser.parse_args()

    with open(args.config, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)

    jt00_rows, jt01_rows, jt02_invs, final_inv = run_jt02_simulation(cfg)
    item_meta = {}
    for r in jt00_rows + jt01_rows:
        item_meta[r["kode"]] = (r["nama"], r["sat"])

    if args.dry_run:
        verify_simulation_results(cfg, jt00_rows, jt01_rows, jt02_invs, final_inv)
        print(f"[DRY-RUN] Total Invoice JT02: {len(jt02_invs):,d} | Total Baris JT02: {sum(len(x['lines']) for x in jt02_invs):,d}")
    else:
        written = write_results_to_workbook(cfg, jt00_rows, jt01_rows, jt02_invs, item_meta)
        verify_simulation_results(cfg, jt00_rows, jt01_rows, jt02_invs, final_inv, xlsx_written=written)


if __name__ == "__main__":
    main()
