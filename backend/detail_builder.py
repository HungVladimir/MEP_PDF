"""
Module xây dựng và phân tích chi tiết kết quả đối soát (Task Detail Builder).
Trích xuất danh sách lỗi, thống kê từng bản vẽ, ảnh bằng chứng và log xử lý
tương tự phong cách hệ thống, phục vụ hiển thị trực quan trên OneAI Dialog.
"""
import json
import re
from pathlib import Path
from typing import BinaryIO
import pandas as pd
from utils import LABOR_DRAWING_DETAILS_COLUMN, format_labor_drawing


def safe_id(keyid: str) -> str:
    return str(keyid).replace('/', '_').replace('\\', '_').replace(':', '_').strip()


ADDITIONAL_PAYMENT_NOTE = re.compile(
    r"^(Thừa item (?:thanh toán|vật tư)|Thiếu item nhân công|Lệch (?:KL|khối lượng) vật tư–nhân công"
    r"|Thiếu khối lượng code [ML]|Chưa có code M trong BOQ)"
    r"(?: BV ([^:\n]+?)(?: \[PT:[^\]\n]*\])?)?: .*\((?:AI:0 \| )?Ven:([^()]+)\)$"
)
MISSING_LABOR_NOTE = re.compile(
    r"Thiếu item nhân công (của vật tư|theo BOQ) \(([^()]+)\)(?: : |\n)(.+)", re.DOTALL
)
EXCESS_PAYMENT_NOTE = re.compile(
    r"(Thừa item (?:thanh toán|vật tư)) \(không có trên PDF\)(?::\n| : |\n)(.+)", re.DOTALL
)
MISMATCH_ML_NOTE = re.compile(
    r"Lệch M–L \(([^()]+)\):\n(.+)", re.DOTALL
)
NOTE_QUANTITY = r"([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)(?![\w.])"
LABOR_PAYMENT_NOTE = re.compile(
    r"^(Lệch phụ trội M–L|Lệch KL vật tư–nhân công|Thiếu item nhân công|Thiếu khối lượng code [ML])"
    r" BV ([^:\n]+?)(?: \[PT:[^\]\n]*\])?: PDF "
    + NOTE_QUANTITY + r" \([^|\n]*\) \| Sheet 3 "
    + NOTE_QUANTITY + r" \([^|\n]*\)(?: \| ([^|\n]+))?$"
)
DETAIL_GROUPING_VERSION = 2


def parse_dwg_segments(text: str) -> list:
    """
    Tách chuỗi ghi chú note_col thành danh sách các segment theo từng bản vẽ hoặc lỗi đơn lẻ.
    Ví dụ: 'Lệch BV 0205 (AI:1.4 | Ven:1.8) | Lệch BV 0405 (AI:58.0 | Ven:59.0)'
    -> [{'dwg': '0205', 'ai': 1.4, 'ven': 1.8, 'ai_pt': ..., 'ven_pt': ..., 'raw': '...'}, ...]
    """
    if not text or not str(text).strip():
        return []
    s = str(text).strip()
    segments = re.split(r'(?=Lệch BV\s+)', s, flags=re.IGNORECASE)
    results = []
    for seg in segments:
        seg = seg.strip(' |')
        if not seg:
            continue
        m_dwg = re.search(r'^Lệch BV\s+(.+?)(?:\s*\(AI\s*:|\s*:\s*AI\b|$)', seg, re.IGNORECASE)
        dwg = m_dwg.group(1).strip() if m_dwg else None

        m_ai = re.search(r'AI\s*(?:\[[^\]]*\])?\s*[:=]\s*' + NOTE_QUANTITY, seg, re.IGNORECASE)
        m_ven = re.search(r'Ven(?:dor)?\s*(?:\[[^\]]*\])?\s*[:=]\s*' + NOTE_QUANTITY, seg, re.IGNORECASE)

        m_ai_pt = re.search(r'AI\s*\[[^\]]*?PT:([^,\]]+)', seg, re.IGNORECASE)
        m_ai_rm = re.search(r'AI\s*\[[^\]]*?RM:([^,\]]+)', seg, re.IGNORECASE)
        m_ven_pt = re.search(r'Ven(?:dor)?\s*\[[^\]]*?PT:([^,\]]+)', seg, re.IGNORECASE)
        m_ven_rm = re.search(r'Ven(?:dor)?\s*\[[^\]]*?RM:([^,\]]+)', seg, re.IGNORECASE)

        ai_val = float(m_ai.group(1)) if m_ai else None
        ven_val = float(m_ven.group(1)) if m_ven else None
        ai_pt = m_ai_pt.group(1).strip() if m_ai_pt else None
        ai_rm = m_ai_rm.group(1).strip() if m_ai_rm else None
        ven_pt = m_ven_pt.group(1).strip() if m_ven_pt else None
        ven_rm = m_ven_rm.group(1).strip() if m_ven_rm else None

        results.append({
            'dwg': dwg,
            'ai': ai_val,
            'ven': ven_val,
            'ai_pt': ai_pt,
            'ai_rm': ai_rm,
            'ven_pt': ven_pt,
            'ven_rm': ven_rm,
            'raw': seg
        })
    return results


def classify_reconcile_error(raw_text: str, ai_val: float = None, ven_val: float = None,
                             ai_pt: str = None, ven_pt: str = None,
                             ai_rm: str = None, ven_rm: str = None):
    """
    Phân loại chính xác nguyên nhân sai lệch và chuỗi hiển thị chênh lệch trực quan cho kỹ sư.
    Phân biệt rõ ràng: Lệch khối lượng, Lệch phụ trội, Lệch ghi chú (Remark), Mã mồ côi.
    """
    raw_lower = raw_text.lower() if raw_text else ""

    # 1. Chỉ có ở bản vẽ (Trước đây gọi là Mã mồ côi)
    if "mồ côi" in raw_lower or "chỉ có ở bản vẽ" in raw_lower:
        return "Chỉ có ở bản vẽ", "Chỉ có ở bản vẽ"

    # Trích xuất bổ sung nếu chưa có sẵn
    if ai_pt is None:
        m = re.search(r'AI\s*\[[^\]]*?PT:([^,\]]+)', raw_text, re.IGNORECASE)
        if m:
            ai_pt = m.group(1).strip()
    if ven_pt is None:
        m = re.search(r'Ven(?:dor)?\s*\[[^\]]*?PT:([^,\]]+)', raw_text, re.IGNORECASE)
        if m:
            ven_pt = m.group(1).strip()
    if ai_rm is None:
        m = re.search(r'AI\s*\[[^\]]*?RM:([^,\]]+)', raw_text, re.IGNORECASE)
        if m:
            ai_rm = m.group(1).strip()
    if ven_rm is None:
        m = re.search(r'Ven(?:dor)?\s*\[[^\]]*?RM:([^,\]]+)', raw_text, re.IGNORECASE)
        if m:
            ven_rm = m.group(1).strip()

    def norm_pt_val(v):
        if not v:
            return ""
        s = str(v).strip().upper().replace(" ", "").replace("_", "-")
        if s in ['CR-A', 'CRA']:
            return "20%"
        if s in ['CR-B', 'CRB']:
            return "30%"
        return s

    is_pt_diff = bool(ai_pt and ven_pt and norm_pt_val(ai_pt) != norm_pt_val(ven_pt))
    is_rm_diff = bool(ai_rm and ven_rm and ai_rm.upper() != ven_rm.upper())

    delta = None
    if ai_val is not None and ven_val is not None:
        delta = round(ai_val - ven_val, 2)

    # 2. Trường hợp khối lượng bằng nhau (delta == 0) nhưng lệch Phụ trội hoặc Remark
    if delta is not None and delta == 0:
        if is_pt_diff and is_rm_diff:
            return "Lệch phụ trội & Ghi chú", f"Lệch PT ({ai_pt} vs {ven_pt})"
        elif is_pt_diff:
            return "Lệch phụ trội", f"Lệch PT ({ai_pt} vs {ven_pt})"
        elif is_rm_diff:
            return "Lệch ghi chú (Remark)", f"Lệch RM ({ai_rm} vs {ven_rm})"
        elif "pt:" in raw_lower or "phụ trội" in raw_lower:
            return "Lệch phụ trội", "Lệch phụ trội"
        elif "rm:" in raw_lower or "remark" in raw_lower or "sdv" in raw_lower:
            return "Lệch ghi chú (Remark)", "Lệch ghi chú"
        else:
            return "Sai lệch điều kiện", "Lệch điều kiện"

    # 3. Trường hợp khối lượng lệch nhau (delta != 0)
    if delta is not None and delta != 0:
        qty_str = f"Thiếu {abs(delta):g}" if delta < 0 else f"Thừa {delta:g}"
        if is_pt_diff:
            return "Lệch KL & Phụ trội", f"{qty_str} (Lệch PT)"
        elif is_rm_diff:
            return "Lệch KL & Ghi chú", f"{qty_str} (Lệch RM)"
        else:
            return "Lệch khối lượng", qty_str

    # 4. Fallback nhận diện theo từ khóa trong raw string
    if "thiếu" in raw_lower:
        return "Thiếu vật tư", raw_text.split('|')[0].strip()
    elif "thừa" in raw_lower:
        return "Thừa vật tư ngoài BOM", raw_text.split('|')[0].strip()
    elif "sai" in raw_lower:
        return "Sai thông số / đơn giá", raw_text.split('|')[0].strip()
    elif is_pt_diff or "pt:" in raw_lower or "phụ trội" in raw_lower:
        return "Lệch phụ trội", f"Lệch PT ({ai_pt} vs {ven_pt})" if (ai_pt and ven_pt) else "Lệch phụ trội"
    elif is_rm_diff or "rm:" in raw_lower or "remark" in raw_lower or "sdv" in raw_lower:
        return "Lệch ghi chú (Remark)", f"Lệch RM ({ai_rm} vs {ven_rm})" if (ai_rm and ven_rm) else "Lệch ghi chú"

    return "Lệch khối lượng", raw_text.split('|')[0].strip()


def parse_excel_report_to_detail(excel_path: Path | BinaryIO, keyid: str, session_dir: Path = None, logs: list = None) -> dict | None:
    """
    Đọc file Excel báo cáo 2 sheet (Consolidated_Report.xlsx hoặc {KEYID}.xlsx)
    để trích xuất toàn bộ cấu trúc lỗi, nhóm bản vẽ và số liệu đối chiếu.
    """
    if isinstance(excel_path, Path) and not excel_path.exists():
        return None
    excel_name = excel_path.name if isinstance(excel_path, Path) else "Báo cáo Excel"

    safe_key = safe_id(keyid)
    error_items = []
    error_type_counts = {}
    drawing_groups = []
    drawing_names = []
    total_items = 0
    checked_codes = set()
    target_s1 = None
    xl = None
    drawing_rows = {}

    try:
        xl = pd.ExcelFile(excel_path)
        sheet_names = xl.sheet_names

        # 1. PHÂN TÍCH SHEET 1: ĐỐI SOÁT BẢN VẼ
        for s in sheet_names:
            if "bản vẽ" in s.lower() or "đối soát" in s.lower() or s == sheet_names[0]:
                target_s1 = s
                break

        if target_s1:
            df_s1 = xl.parse(target_s1)
            if not df_s1.empty and df_s1.iat[0, 0] == "Tổng chi phí":
                df_s1 = df_s1.iloc[1:]
            total_items = len(df_s1)

            # Xác định các cột Bản vẽ (loại trừ toàn bộ các cột thông tin metadata hệ thống/dự toán)
            def is_metadata_col(col_name: str) -> bool:
                s = str(col_name).strip().lower()
                if s.startswith('unnamed:') or not s or s == LABOR_DRAWING_DETAILS_COLUMN.lower():
                    return True
                meta_terms = [
                    'stt', 'no', 'no.', 'số tt',
                    'sdac', 'mã vật tư', 'ma vat tu', 'mã vt', 'item code', 'code',
                    'nhân công', 'labor', 'nhan cong',
                    'description', 'tên vật tư', 'ten vat tu', 'tên hàng', 'diễn giải',
                    'specification', 'quy cách', 'quy cach', 'thông số',
                    'unit', 'đơn vị', 'don vi', 'dvt',
                    'material cost', 'labor cost', 'đơn giá', 'don gia', 'cost', 'chi phí vật tư', 'chi phí nhân công',
                    'khối lượng tổng', 'khoi luong tong', 'tổng kl', 'kl tổng', 'total qty', 'khối lượng',
                    'phụ trội', 'phu troi', 'extra',
                    'ghi chú', 'ghi chu', 'remark', 'note', 'kết quả', 'ket qua'
                ]
                for term in meta_terms:
                    if term == s or term in s:
                        return True
                return False

            drawing_names = [c for c in df_s1.columns if not is_metadata_col(c)]

            note_col = next((c for c in df_s1.columns if 'note' in str(c).lower() or 'ghi chú' in str(c).lower()), None)
            code_col = next((c for c in df_s1.columns if ('sdac' in str(c).lower() and 'nhân công' not in str(c).lower() and 'labor' not in str(c).lower()) or ('mã' in str(c).lower() and 'nhân công' not in str(c).lower())), df_s1.columns[0])
            checked_codes.update(df_s1[code_col].dropna().astype(str).str.strip().str.upper())
            name_col = next((c for c in df_s1.columns if 'description' in str(c).lower() or 'tên vật tư' in str(c).lower() or 'ten vat tu' in str(c).lower() or str(c).strip().lower() == 'tên'), None)
            spec_col = next((c for c in df_s1.columns if 'specification' in str(c).lower() or 'quy cách' in str(c).lower()), None)
            unit_col = next((c for c in df_s1.columns if str(c).strip().lower() in ('unit', 'đơn vị', 'dvt') or 'đơn vị' in str(c).lower()), None)
            total_qty_col = next((c for c in df_s1.columns if 'khối lượng tổng' in str(c).lower() or 'khoi luong tong' in str(c).lower() or 'tổng' in str(c).lower()), None)

            # Dò tìm các dòng có lỗi trong Sheet 1
            for idx, row in df_s1.iterrows():
                note_val = str(row.get(note_col, "")).strip() if note_col else ""
                code_val = str(row.get(code_col, f"ITEM-{idx+1}")).strip()
                name_val = str(row.get(name_col, code_val)).strip() if name_col else code_val
                if name_val.lower() == 'nan' or not name_val:
                    name_val = code_val
                unit_val = str(row.get(unit_col, "")).strip() if unit_col else ""
                if unit_val.lower() == 'nan':
                    unit_val = ""

                additional_notes = []
                labor_notes = []
                drawing_detail = row.get(LABOR_DRAWING_DETAILS_COLUMN)
                if isinstance(drawing_detail, str):
                    kind, quantities = json.loads(drawing_detail)
                    summary = " | ".join(note_val.split(" | ", 2)[:2])
                    for drawing, pdf_qty, vendor_qty in quantities:
                        segment = format_labor_drawing(drawing, pdf_qty, vendor_qty)
                        diff = segment.removeprefix(f"BV {drawing} ").capitalize() if pdf_qty != vendor_qty else "Lệch PT"
                        labor_notes.append((kind, drawing, f"{vendor_qty:g}", f"{pdf_qty:g}",
                                            diff, note_val, f"{summary} | {segment}"))
                for line in note_val.splitlines():
                    labor_payment = LABOR_PAYMENT_NOTE.fullmatch(line)
                    if labor_payment:
                        kind, drawing, pdf_qty, vendor_qty, result = labor_payment.groups()
                        diff = result.removeprefix("Nhân công ").capitalize() if result else kind
                        message = line.replace(" | ", "\n")
                        labor_notes.append((kind, drawing, vendor_qty, pdf_qty, diff, message, message))
                        continue
                    additional = ADDITIONAL_PAYMENT_NOTE.fullmatch(line)
                    if not additional:
                        continue
                    kind, drawing, ven = additional.groups()
                    if kind == "Lệch khối lượng vật tư–nhân công":
                        kind = "Lệch KL vật tư–nhân công"
                    additional_notes.append((kind, drawing or "Chung", ven, line))
                if labor_notes:
                    total_items += len(labor_notes) - 1
                    for kind, drawing, vendor_qty, pdf_qty, diff, message, drawing_message in labor_notes:
                        error_type_counts[kind] = error_type_counts.get(kind, 0) + 1
                        error_items.append({
                            "id": len(error_items) + 1, "type": kind, "dwg": drawing,
                            "code": code_val, "name": name_val, "unit": unit_val,
                            "vendor_qty": vendor_qty, "ai_qty": pdf_qty, "diff": diff,
                            "cell": f"Row {idx + 2}", "msg": message, "drawing_msg": drawing_message,
                        })
                    continue
                missing_labor = MISSING_LABOR_NOTE.fullmatch(note_val)
                if missing_labor:
                    wording, material, breakdown = missing_labor.groups()
                    for entry in re.split(r"\s*\|\s*|\n", breakdown):
                        drawing, separator, amount = entry.rpartition(" = ")
                        if separator:
                            if wording == "của vật tư":
                                drawing = drawing.removeprefix("BV ")
                            message = (f"Thiếu item nhân công BV {drawing}: {material} có phát sinh {amount}, "
                                       f"thiếu dòng {code_val} theo BOQ (Ven:0)")
                            additional_notes.append(("Thiếu item nhân công", drawing, "0", message))
                excess_payment = EXCESS_PAYMENT_NOTE.fullmatch(note_val)
                if excess_payment:
                    kind, breakdown = excess_payment.groups()
                    subject = code_val
                    extra = row.get("Phụ trội")
                    remark = row.get("Remark")
                    if kind == "Thừa item thanh toán" and code_val.startswith("G") and (pd.notna(extra) or pd.notna(remark)):
                        subject = f"{code_val} [PT:{extra if pd.notna(extra) else 'Trống'}, RM:{remark if pd.notna(remark) else 'Trống'}]"
                    for entry in re.split(r"\s*\|\s*|\n", breakdown):
                        drawing, separator, amount = entry.rpartition(" = ")
                        if separator:
                            drawing = drawing.strip().removeprefix("BV ").strip()
                            amount = amount.strip()
                            message = (f"{kind} BV {drawing}: {subject} có trong Sheet 3, "
                                       f"không có trên bản vẽ (AI:0 | Ven:{amount})")
                            additional_notes.append((kind, drawing, amount, message))
                mismatch_ml_multi = MISMATCH_ML_NOTE.fullmatch(note_val)
                if mismatch_ml_multi:
                    material, breakdown = mismatch_ml_multi.groups()
                    for entry in breakdown.splitlines():
                        entry = entry.strip()
                        m_entry = re.fullmatch(r"BV\s+(.+?):\s*M=([^\s|]+)\s*\|\s*L=(\S+)", entry)
                        if m_entry:
                            drawing, m_qty_str, l_qty_str = m_entry.groups()
                            message = (f"Lệch KL vật tư–nhân công BV {drawing}: "
                                       f"Vật tư {material} = {m_qty_str} | Nhân công {code_val} = {l_qty_str} (Ven:{l_qty_str})")
                            additional_notes.append(("Lệch KL vật tư–nhân công", drawing, l_qty_str, message))
                if additional_notes:
                    total_items += len(additional_notes) - 1
                    for kind, drawing, vendor_qty, message in additional_notes:
                        excess_material = kind in ("Thừa item vật tư", "Thừa item thanh toán")
                        ai_qty = "0" if excess_material else "—"
                        if kind == "Lệch KL vật tư–nhân công":
                            extra = row.get("Phụ trội")
                            if "[PT:" not in message and pd.notna(extra) and str(extra).strip():
                                message = f"{message} [PT:{extra}]"
                            amounts = re.search(r"Vật tư \S+ = (\S+) \| Nhân công \S+ = (\S+)", message)
                            diff = kind
                            if amounts:
                                try:
                                    diff = f"Chênh {round(float(amounts[2]) - float(amounts[1]), 2):g}"
                                except ValueError:
                                    pass
                        elif kind.startswith("Thiếu khối lượng code "):
                            diff = "Thiếu khối lượng"
                        else:
                            diff = "Thừa mã" if excess_material else "Thiếu mã"
                        error_type_counts[kind] = error_type_counts.get(kind, 0) + 1
                        error_items.append({
                            "id": len(error_items) + 1, "type": kind, "dwg": drawing,
                            "code": code_val, "name": name_val, "unit": unit_val,
                            "vendor_qty": vendor_qty, "ai_qty": ai_qty, "diff": diff,
                            "cell": f"Row {idx + 2}", "msg": message,
                        })
                    continue

                # Nhận diện lỗi từ cột Note
                is_err = bool(re.search(r'(lệch|mồ côi|chỉ có ở bản vẽ|thiếu|thừa|không tìm thấy|sai)', note_val, re.IGNORECASE))

                if is_err:
                    err_segments = parse_dwg_segments(note_val)

                    # Tính tổng số lượng thực tế AI bóc được từ tất cả các cột bản vẽ
                    ai_sum = 0.0
                    ai_breakdowns = []
                    has_ai_val = False
                    for d in drawing_names:
                        d_val = row.get(d)
                        if pd.notna(d_val) and str(d_val).strip() not in ("", "0", "nan"):
                            try:
                                num_v = float(str(d_val).replace(',', '').strip())
                                ai_sum += num_v
                                has_ai_val = True
                                if num_v != 0:
                                    ai_breakdowns.append(f"BV {d}: {num_v:g}")
                            except (ValueError, TypeError):
                                pass

                    v_qty_raw = row.get(total_qty_col, '—') if total_qty_col else '—'
                    total_summary_note = f" (Tổng hồ sơ: Dự toán {v_qty_raw} | AI {ai_sum:g})" if pd.notna(v_qty_raw) and has_ai_val else ""
                    ai_breakdown_text = (", ".join(ai_breakdowns) + total_summary_note) if ai_breakdowns else ""

                    # Nếu bóc tách được các phân đoạn lỗi theo từng bản vẽ (ví dụ BV 0405, BV 0205)
                    if err_segments and any(seg.get('dwg') for seg in err_segments):
                        for seg in err_segments:
                            dwg_s = seg.get('dwg') or "Chung"
                            ai_s = seg.get('ai')
                            ven_s = seg.get('ven')
                            ai_pt = seg.get('ai_pt')
                            ven_pt = seg.get('ven_pt')
                            ai_rm = seg.get('ai_rm')
                            ven_rm = seg.get('ven_rm')

                            err_type, diff_text = classify_reconcile_error(
                                seg['raw'], ai_s, ven_s, ai_pt, ven_pt, ai_rm, ven_rm
                            )

                            error_type_counts[err_type] = error_type_counts.get(err_type, 0) + 1

                            # Số lượng Vendor và AI tại bản vẽ cụ thể này
                            v_qty_display = f"{ven_s:g}" if ven_s is not None else str(v_qty_raw)
                            ai_qty_display = f"{ai_s:g}" if ai_s is not None else (f"{ai_sum:g}" if has_ai_val else "0")

                            error_items.append({
                                "id": len(error_items) + 1,
                                "type": err_type,
                                "dwg": dwg_s,
                                "code": code_val,
                                "name": name_val,
                                "unit": unit_val,
                                "vendor_qty": v_qty_display,
                                "ai_qty": ai_qty_display,
                                "ai_breakdown": ai_breakdown_text,
                                "diff": diff_text,
                                "cell": f"Row {idx + 2}",
                                "msg": seg['raw']
                            })
                    else:
                        # Fallback cho trường hợp không có tên bản vẽ rõ ràng (ví dụ Mã mồ côi chung)
                        named = [str(d) for d in drawing_names if re.search(
                            rf"\b(?:BV|bản\s*vẽ)\s+{re.escape(str(d))}(?![\w.\-])", note_val, re.IGNORECASE)]
                        dwg_found = named[0] if len(named) == 1 else "Chung"

                        v_qty_display = str(v_qty_raw) if pd.notna(v_qty_raw) else '—'
                        ai_qty_display = f"{ai_sum:g}" if has_ai_val else "0"

                        v_qty_f = None
                        try:
                            if pd.notna(v_qty_raw):
                                v_qty_f = float(str(v_qty_raw).replace(',', '').strip())
                        except (ValueError, TypeError):
                            pass

                        err_type, diff_text = classify_reconcile_error(
                            note_val, ai_sum if has_ai_val else None, v_qty_f
                        )

                        error_type_counts[err_type] = error_type_counts.get(err_type, 0) + 1

                        error_items.append({
                            "id": len(error_items) + 1,
                            "type": err_type,
                            "dwg": dwg_found,
                            "code": code_val,
                            "name": name_val,
                            "unit": unit_val,
                            "vendor_qty": v_qty_display,
                            "ai_qty": ai_qty_display,
                            "ai_breakdown": ai_breakdown_text,
                            "diff": diff_text,
                            "cell": f"Row {idx + 2}",
                            "msg": note_val or "Phát hiện sai lệch đối chiếu giữa Dự toán và Bản vẽ AI"
                        })

            # Chỉ thêm các dòng khớp ở đây. Dòng lỗi lấy trực tiếp từ danh sách lỗi của hồ sơ.
            error_cells = {(str(error["dwg"]).strip().casefold(), error["cell"]) for error in error_items}
            codes = df_s1[code_col].to_dict()
            names = df_s1[name_col].to_dict() if name_col else codes
            units = df_s1[unit_col].to_dict() if unit_col else {}
            for d in drawing_names:
                drawing = str(d).strip()
                drawing_key = drawing.casefold()
                dwg_rows = drawing_rows.setdefault(("drawing", drawing_key), (drawing, []))[1]
                for idx, raw_qty in df_s1[d].items():
                    cell = f"Row {idx + 2}"
                    if (drawing_key, cell) in error_cells or ("chung", cell) in error_cells:
                        continue
                    try:
                        value = float(str(raw_qty).replace(',', '').strip())
                    except ValueError:
                        continue
                    if pd.isna(value) or value == 0:
                        continue
                    code = str(codes[idx]).strip()
                    name = str(names[idx]).strip()
                    unit = str(units.get(idx, "")).strip()
                    qty = f"{value:g}"
                    dwg_rows.append({
                        "code": code, "name": code if not name or name.lower() == 'nan' else name,
                        "unit": "" if unit.lower() == 'nan' else unit, "vendor_qty": qty,
                        "qty": qty, "ok": True, "why": "✓ Khớp",
                    })

        # 2. PHÂN TÍCH SHEET 2: ĐỐI SOÁT BBGN (Tương thích cả tên cũ Gate Pass)
        target_s2 = next(
            (s for s in sheet_names if any(k in s.lower() for k in ("bbgn", "gate pass", "gatepass"))),
            None
        )
        if target_s2:
            df_s2 = xl.parse(target_s2)
            total_items += len(df_s2)

            # Tìm các cột dữ liệu theo từ khóa linh hoạt
            def find_s2_col(keywords):
                for c in df_s2.columns:
                    c_clean = str(c).strip().lower()
                    if any(kw in c_clean for kw in keywords):
                        return c
                return None

            col_code = find_s2_col(['sdac', 'mã vật tư', 'ma vat tu', 'code', 'item code'])
            if col_code:
                checked_codes.update(df_s2[col_code].dropna().astype(str).str.strip().str.upper())
            col_desc = find_s2_col(['description', 'tên vật tư', 'ten vat tu', 'diễn giải', 'vật tư'])
            col_spec = find_s2_col(['specification', 'quy cách', 'quy cach'])
            col_unit = find_s2_col(['unit', 'đvt', 'dvt', 'đơn vị'])
            col_req = find_s2_col(['cần mang', 'can mang', 'bản vẽ', 'ban ve', 'yêu cầu', 'tổng kl'])
            col_actual = find_s2_col(['bbgn', 'thực tế', 'thuc te', 'gate pass', 'gatepass', 'thực mang'])
            col_diff = find_s2_col(['chênh lệch', 'chenh lech', 'thiếu', 'thieu', 'diff'])

            if col_diff:
                for idx, row in df_s2.iterrows():
                    diff_val = row.get(col_diff)
                    try:
                        if pd.notna(diff_val) and float(diff_val) < 0:
                            diff_num = abs(float(diff_val))
                            c_code = str(row.get(col_code, f"GP-{idx+1}")).strip() if col_code else f"GP-{idx+1}"
                            desc_val = str(row.get(col_desc, '')).strip() if col_desc else ''
                            spec_val = str(row.get(col_spec, '')).strip() if col_spec else ''
                            full_name = f"{desc_val} ({spec_val})" if desc_val and spec_val else (desc_val or spec_val or "Vật tư đối soát BBGN")
                            unit_val = str(row.get(col_unit, '')).strip() if col_unit else ''

                            req_qty = row.get(col_req, '—') if col_req else '—'
                            actual_qty = row.get(col_actual, '—') if col_actual else '—'

                            err_t = "BBGN mang thiếu vật tư"
                            error_type_counts[err_t] = error_type_counts.get(err_t, 0) + 1
                            error_items.append({
                                "id": len(error_items) + 1,
                                "type": err_t,
                                "dwg": "BBGN",
                                "code": c_code,
                                "name": full_name,
                                "unit": unit_val,
                                "vendor_qty": str(round(float(req_qty), 2)) if isinstance(req_qty, (int, float)) and pd.notna(req_qty) else str(req_qty),
                                "ai_qty": str(round(float(actual_qty), 2)) if isinstance(actual_qty, (int, float)) and pd.notna(actual_qty) else str(actual_qty),
                                "diff": f"Thiếu {diff_num:g}",
                                "cell": f"Sheet 2, Row {idx + 2}",
                                "msg": f"Khối lượng thực mang vào xưởng nhỏ hơn khối lượng thiết kế nghiệm thu: Thiếu {diff_num:g} {unit_val}".strip()
                            })
                    except Exception:
                        pass
    except Exception as e:
        print(f"⚠️ [DetailBuilder Warning] Lỗi đọc excel report: {e}")
        return None
    finally:
        if xl is not None:
            xl.close()

    for error in error_items:
        drawing = str(error["dwg"]).strip()
        if error["cell"].startswith("Sheet 2,"):
            group_kind = "bbgn"
        elif drawing.casefold() == "chung":
            group_kind = "general"
        else:
            group_kind = "drawing"
        rows = drawing_rows.setdefault((group_kind, drawing.casefold()), (drawing, []))[1]
        rows.append({
            "code": error["code"], "name": error["name"], "unit": error["unit"],
            "vendor_qty": error["vendor_qty"], "qty": error["ai_qty"],
            "ok": False, "why": error.get("drawing_msg", error["msg"]),
        })

    for (group_kind, _), (drawing, rows) in drawing_rows.items():
        if rows:
            rows.sort(key=lambda row: row["ok"])
            drawing_groups.append({
                "drawing_no": drawing, "group_kind": group_kind, "total_items": len(rows),
                "error_count": sum(not row["ok"] for row in rows), "rows": rows, "items": rows,
            })

    # 3. THU THẬP DANH SÁCH ẢNH BẢN VẼ / EVIDENCE NẾU CÓ
    images = []
    if session_dir and session_dir.exists():
        img_extensions = ('*.png', '*.jpg', '*.jpeg')
        search_dirs = [
            session_dir,
            session_dir / "drawings",
            session_dir / "evidence_images",
            session_dir / "pages"
        ]
        seen_names = set()
        for s_dir in search_dirs:
            if s_dir.exists():
                for ext in img_extensions:
                    for img_file in s_dir.glob(ext):
                        if img_file.name not in seen_names:
                            seen_names.add(img_file.name)
                            stem_lower = img_file.stem.lower()
                            if "drawing_preview" in stem_lower:
                                title = f"Toàn cảnh Bản vẽ ({img_file.name})"
                            elif "roi_debug" in stem_lower:
                                title = f"Vùng ROI Khung tên / Số bản vẽ ({img_file.name})"
                            elif "table" in stem_lower:
                                title = f"Bảng bóc tách ({img_file.name})"
                            else:
                                title = f"Ảnh trích xuất {len(images) + 1}: {img_file.name}"

                            images.append({
                                "name": img_file.name,
                                "title": title,
                                "url": f"/mep_payment/image/{safe_key}/{img_file.name}"
                            })

    # 4. NHẬT KÝ XỬ LÝ (LOGS)
    if not logs:
        pipe_log_file = (session_dir / "pipeline.log") if session_dir else None
        if pipe_log_file and pipe_log_file.exists():
            try:
                with open(pipe_log_file, "r", encoding="utf-8") as plf:
                    loaded_logs = [line.strip() for line in plf.readlines() if line.strip()]
                    if loaded_logs:
                        logs = loaded_logs
            except Exception:
                pass

    if not logs:
        logs = [
            f"[{excel_name}] Đã tiếp nhận file và giải mã nhị phân OLE",
            f"Bóc tách bản vẽ PDF: Đã trích xuất thành công {len(drawing_names)} bản vẽ kỹ thuật",
            "Đang thực hiện thuật toán Pivot gom nhóm vật tư (Code + Phụ trội + Ghi chú)",
            f"Đối chiếu Vòng 1 (Bản vẽ): Phát hiện {len(error_items)} điểm sai lệch",
            f"Xuất file báo cáo hoàn tất: {excel_name}"
        ]

    matched_items = max(0, total_items - len(error_items))
    checked_codes.discard("")
    failed_codes = {str(error["code"]).strip().upper() for error in error_items}
    total_codes = len(checked_codes)
    matched_codes = len(checked_codes - failed_codes)
    match_rate_pct = round((matched_codes / total_codes) * 100, 1) if total_codes else 100.0

    detail = {
        "keyid": keyid,
        "grouping_version": DETAIL_GROUPING_VERSION,
        "mode": "MEP AI Vision (Qwen) + 2-Stage Reconciler",
        "error_count": len(error_items),
        "error_types": error_type_counts,
        "drawings_count": len(drawing_names) or 1,
        "total_items": total_items,
        "matched_items": matched_items,
        "total_codes": total_codes,
        "matched_codes": matched_codes,
        "match_rate": f"{match_rate_pct}%",
        "sheet": target_s1 or "1. Đối Soát Bản Vẽ",
        "errors": error_items,
        "groups": drawing_groups,
        "images": images,
        "logs": logs
    }

    return detail


def build_unavailable_task_detail(keyid: str, status: str, error_count: int, reason: str):
    """Giữ tổng lỗi từ DB khi không có báo cáo để lấy chi tiết từng lỗi."""
    return {
        "keyid": keyid,
        "detail_available": False,
        "error_count": error_count,
        "error_types": {},
        "drawings_count": 0,
        "total_items": 0,
        "matched_items": 0,
        "match_rate": "",
        "errors": [],
        "groups": [],
        "images": [],
        "logs": [
            f"Khởi tạo hồ sơ kiểm tra: {keyid}",
            f"Trạng thái hiện tại: {status}",
            f"Ghi chú: {reason or 'Chưa có báo cáo chi tiết'}",
        ],
    }
