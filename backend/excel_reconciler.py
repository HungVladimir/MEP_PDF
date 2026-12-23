import os
import re
import glob
import json
import math
import unicodedata
from collections import defaultdict
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import PatternFill, Alignment, Border, Side, Font
from openpyxl.utils import get_column_letter
import config
from utils import LABOR_DRAWING_DETAILS_COLUMN, drawing_number_key, format_labor_drawing


G_CODE = re.compile(r"G[0-9]{2}-[0-9]{8}")
NOTE_COLUMN_WIDTH = 58


def get_unique_path(base_path):
    """Tự động đổi tên file báo cáo nếu file cũ đang mở để chống lỗi PermissionError."""
    if not os.path.exists(base_path):
        return base_path

    folder, filename = os.path.split(base_path)
    name, ext = os.path.splitext(filename)
    counter = 1

    while True:
        new_path = os.path.join(folder, f"{name}_{counter}{ext}")
        if not os.path.exists(new_path):
            return new_path
        counter += 1


# ==========================================
# 0. HÀM CHUẨN HÓA PHỤ TRỘI & GHI CHÚ TOÀN CỤC
# ==========================================

def norm_extra(val):
    """
    Chuẩn hóa giá trị cột Phụ trội:
    - Rỗng / 0 / NaN / None -> ""
    - Quy ước mã phân loại Vendor: CR-A / CRA -> "20%", CR-B / CRB -> "30%"
    - Dạng phần trăm: "20%" -> "20%"
    - Dạng số thực / số nguyên: 0.2 -> "20%", 20 -> "20%"
    """
    if pd.isna(val):
        return ""
    s = str(val).strip().replace(" ", "")
    if s.lower() in ['nan', 'none', '', '-', '0', '0.0', '0%', '0.0%']:
        return ""

    # Quy đổi ký hiệu Vendor: CR-A -> 20%, CR-B -> 30%
    s_upper = s.upper().replace("_", "-")
    if s_upper in ['CR-A', 'CRA']:
        return "20%"
    if s_upper in ['CR-B', 'CRB']:
        return "30%"

    if s.endswith('%'):
        try:
            f = float(s[:-1])
            if f == 0:
                return ""
            return f"{int(f)}%" if f.is_integer() else f"{f}%"
        except:
            return s.upper()
    try:
        f = float(s)
        if f == 0:
            return ""
        if 0 < abs(f) <= 1.0:
            pct = round(f * 100, 2)
            return f"{int(pct)}%" if pct.is_integer() else f"{pct}%"
        return f"{int(f)}%" if f.is_integer() else f"{f}%"
    except:
        return s.upper()


# ==========================================
# 1A. HÀM GOM NHÓM DỮ LIỆU BẢN VẼ TỪ NHIỀU FILE CSV (PIVOT)
# ==========================================


def norm_remark(val):
    if pd.isna(val):
        return ""
    return "SDV" if "SDV" in str(val).upper() else ""


def aggregate_ai_data(csv_dir):
    """Đọc hàng loạt file CSV Bản vẽ từ AI bóc ra, gom chung lại thành 1 bảng ngang (Pivot)."""
    if not os.path.exists(csv_dir):
        raise FileNotFoundError(f"❌ Thư mục {csv_dir} không tồn tại!")

    print("🔄 Đang gom nhóm dữ liệu Bản vẽ (Tách dòng chi tiết theo Code + Phụ trội + Ghi chú)...")

    # Lọc bỏ các file GATEPASS_ nếu vô tình lưu chung thư mục
    raw_files = [
        f for f in glob.glob(os.path.join(csv_dir, "*.csv"))
        if not os.path.basename(f).upper().startswith("GATEPASS_")
    ]

    all_files = sorted(
        raw_files,
        key=lambda x: [int(s) if s.isdigit() else s.lower()
                       for s in re.split(r'(\d+)', os.path.basename(x))]
    )

    if not all_files:
        raise FileNotFoundError(
            f"❌ Không tìm thấy file CSV Bản vẽ nào trong {csv_dir}")

    df_list = []
    drawing_names = []

    for file in all_files:
        base_name = os.path.splitext(os.path.basename(file))[0]
        new_drawing_name = f"{base_name}"
        drawing_names.append(new_drawing_name)

        df = pd.read_csv(file, dtype={'SDAC_CODE': str})
        df['Ban_Ve'] = new_drawing_name
        df['QTY'] = pd.to_numeric(df['QTY'], errors='coerce').fillna(0)

        for col in ['PHU_TROI', 'REMARK']:
            if col not in df.columns:
                df[col] = ""
            df[col] = df[col].fillna("").astype(str).str.strip()
            df.loc[df[col].str.lower().isin(['nan', 'none']), col] = ""
        df['PHU_TROI'] = df['PHU_TROI'].apply(norm_extra)

        df_list.append(df)

    df_combined = pd.concat(df_list, ignore_index=True)
    codes = df_combined['SDAC_CODE'].str.strip().str.upper()
    g_rows = codes.str.fullmatch(G_CODE, na=False)
    df_combined.loc[g_rows, 'SDAC_CODE'] = codes[g_rows]
    df_combined.loc[g_rows, 'REMARK'] = df_combined.loc[g_rows, 'REMARK'].map(norm_remark)

    df_final_pivot = df_combined.pivot_table(
        index=['SDAC_CODE', 'PHU_TROI', 'REMARK'],
        columns='Ban_Ve',
        values='QTY',
        aggfunc='sum'
    ).fillna(0).reset_index()

    for d_name in drawing_names:
        if d_name not in df_final_pivot.columns:
            df_final_pivot[d_name] = 0.0

    ordered_cols = ['SDAC_CODE', 'PHU_TROI', 'REMARK'] + drawing_names
    return df_final_pivot[ordered_cols], drawing_names

# ==========================================
# 1B. HÀM GOM NHÓM DỮ LIỆU GATE PASS (VẬT TƯ MANG VÀO)
# ==========================================


def aggregate_gate_pass_data(gatepass_csv_dir):
    """
    Đọc tất cả các file CSV bóc từ Biên bản vật tư mang vào (Gate Pass).
    Cộng dồn (SUM) cột Số lượng theo từng Item code.
    Trả về Dictionary: { 'M03-00726974': 15.0, ... }
    """
    if not gatepass_csv_dir or not os.path.exists(gatepass_csv_dir):
        print("ℹ️ Không tìm thấy thư mục CSV Gate Pass. Bỏ qua dữ liệu Gate Pass.")
        return {}

    # Tìm tất cả file CSV trong thư mục Gate Pass (hoặc file có tiền tố GATEPASS_)
    all_files = glob.glob(os.path.join(gatepass_csv_dir, "*.csv"))
    if gatepass_csv_dir == config.DIR_CSV_EXTRACTED:
        all_files = [f for f in all_files if os.path.basename(
            f).upper().startswith("GATEPASS_")]

    if not all_files:
        print("ℹ️ Chưa có file CSV BBGN nào để đối soát Vòng 2.")
        return {}

    print(
        f"📦 Đang gom nhóm dữ liệu từ {len(all_files)} trang BBGN CSV...")
    df_list = []
    for f in all_files:
        try:
            df = pd.read_csv(f, dtype={'SDAC_CODE': str})
            if 'SDAC_CODE' in df.columns and 'QTY' in df.columns:
                df['SDAC_CODE'] = df['SDAC_CODE'].astype(
                    str).str.strip().str.upper()
                df['QTY'] = pd.to_numeric(
                    df['QTY'], errors='coerce').fillna(0.0)
                df_list.append(df[['SDAC_CODE', 'QTY']])
        except Exception as e:
            print(f"   ⚠️ Lỗi đọc file BBGN {f}: {e}")

    if not df_list:
        return {}

    df_gp_all = pd.concat(df_list, ignore_index=True)
    gp_grouped = df_gp_all.groupby('SDAC_CODE')['QTY'].sum().round(2)
    return gp_grouped.to_dict()


def get_actual_sheet_name(excel_path, target_sheet_name):
    """Hàm so khớp mờ (Fuzzy Match) tên Sheet."""
    try:
        if isinstance(excel_path, pd.ExcelFile):
            all_sheets = excel_path.sheet_names
        else:
            with pd.ExcelFile(excel_path, engine="calamine") as workbook:
                all_sheets = workbook.sheet_names
        target_clean = str(target_sheet_name).lower().replace(" ", "")

        for sheet in all_sheets:
            sheet_clean = str(sheet).lower().replace(" ", "")
            if target_clean == sheet_clean:
                if sheet != target_sheet_name:
                    print(
                        f"💡 Tự động nắn tên Sheet từ '{target_sheet_name}' thành '{sheet}'")
                return sheet
        return target_sheet_name
    except Exception:
        return target_sheet_name

# ==========================================
# 2. HÀM QUÉT RADAR ĐỘNG (BẢNG KHỐI LƯỢNG VENDOR)
# ==========================================


DRAWING_TITLE_RE = re.compile(r"(?:bảnvẽ|bv|drawingno)[.:\-]?\w|(?:drawing|draw)[.:\-]?[0-9]+\w*$|dw[0-9]+$")
DRAWING_HEADINGS = {"bảnvẽ", "sốbảnvẽ", "bv", "draw", "drawing", "drawings", "drawingno", "drawingno.",
                    "khốilượngtheobảnvẽ"}
NON_DRAWING_HEADINGS = (
    "stt", "no", "no.", "sốtt", "description", "tênhànghóa", "tênvậttư", "têntiếngviệt",
    "specification", "quycách", "thôngsố", "unit", "đơnvị", "đvt", "local", "import", "inport",
    "phânloạicôngviệc", "sốlượng", "khốilượng", "khốilượngtổng", "tổngkhốilượng", "total",
    "materialcost", "laborcost", "đơngiá", "giávậttư", "giánhâncông", "ghichú",
)


def _header_label(value):
    return "" if pd.isna(value) else "".join(unicodedata.normalize("NFC", str(value)).casefold().split())


def _is_whole_header_token(raw, key, accepted_keys):
    if key in accepted_keys:
        return True
    if isinstance(raw, bool):
        return False
    if isinstance(raw, float):
        return math.isfinite(raw) and raw.is_integer() and key.isdigit()
    return bool(key and key.isdigit() and "." not in str(raw))


def _is_metadata_heading(text, extra_label, remark_label):
    if not text or text in DRAWING_HEADINGS or any(kw in text for kw in ("bảnvẽ", "drawing", "draw")):
        return False
    if extra_label in text or remark_label in text:
        return True
    return any(term == text or text.startswith(term) for term in NON_DRAWING_HEADINGS)


def _validated_drawing_span(cols, next_labels, next_raw, accepted_keys):
    """Chỉ nhận vùng cột con làm tiêu đề bản vẽ khi không lẫn số thập phân hay mã trùng kiểu dữ liệu."""
    cells = [
        (col, next_labels[col], next_raw[col])
        for col in cols if col < len(next_labels) and next_labels[col]
    ]
    if not cells:
        return ()
    keys = [drawing_number_key(raw) for _, _, raw in cells]
    if len(set(keys)) != len(keys):
        return ()
    all_valid = all(
        DRAWING_TITLE_RE.match(lbl)
        or (key and (key in accepted_keys or key.isdigit()) and _is_whole_header_token(raw, key, accepted_keys))
        for (_, lbl, raw), key in zip(cells, keys)
    )
    has_known = any(DRAWING_TITLE_RE.match(lbl) or key in accepted_keys for (_, lbl, _), key in zip(cells, keys))
    return tuple(cols) if (all_valid and has_known) else ()


def _allows_explicit_drawing_subcol(col, code_col, above, in_horizontal_group, top_has_drawings, extra_label, remark_label):
    return col > code_col and (
        in_horizontal_group or not above
        or (not _is_metadata_heading(above, extra_label, remark_label)
            and not (above in DRAWING_HEADINGS and top_has_drawings))
    )


def vendor_header_layout(header, merges, drawing_names, code_col_name):
    """Chọn cột bản vẽ trong vùng tiêu đề Sheet 3 và kiểm tra mã trùng."""
    labels = [[_header_label(value) for value in row] for row in header]
    code_label = _header_label(code_col_name)
    code_candidates = [(row, col) for row, cells in enumerate(labels)
                       for col, value in enumerate(cells) if code_label in value]
    if not code_candidates:
        raise ValueError(f"Không tìm thấy cột '{code_col_name}' trong 20 dòng đầu của file Vendor.")
    code_row, code_col = next(((row, col) for row, col in code_candidates if labels[row][col] == code_label),
                              code_candidates[0])

    pdf_drawings = {}
    ocr_alternatives = {}
    for name in drawing_names:
        key = drawing_number_key(name)
        if key in pdf_drawings:
            raise ValueError(f"Hai bản vẽ PDF '{pdf_drawings[key]}' và '{name}' cùng số '{key}'.")
        pdf_drawings[key] = name
        if re.fullmatch(r"DW[0-9O]+", key) and "O" in key and any(char.isdigit() for char in key):
            ocr_alternatives[key] = drawing_number_key(key.replace("O", "0"))
    accepted_keys = set(pdf_drawings) | set(ocr_alternatives.values())

    extra_label = _header_label(config.VENDOR_COL_EXTRA)
    remark_label = _header_label(config.VENDOR_COL_REMARK)
    upper_labels = labels[code_row].copy()
    merged_header = False
    code_merged_down = False
    horizontal_groups = {}
    previous_columns = set()
    prev_banner_cols = set()
    for (first_row, first_col), (last_row, last_col) in merges:
        if first_row == code_row - 1:
            if last_row >= code_row and first_col < len(upper_labels):
                previous_columns.add(first_col)
                if first_col == code_col and last_row > code_row:
                    code_merged_down = True
                    merged_header = True
            elif first_col <= code_col < last_col and last_row == code_row - 1:
                prev_banner_cols.update(range(first_col, last_col + 1))
        if first_row != code_row or first_col >= len(upper_labels):
            continue
        heading = upper_labels[first_col]
        if last_col > first_col and first_col > code_col:
            group_span = (first_col, min(last_col, len(upper_labels) - 1), heading)
            for col in range(group_span[0], group_span[1] + 1):
                horizontal_groups[col] = group_span
        for col in range(first_col + 1, min(last_col + 1, len(upper_labels))):
            upper_labels[col] = heading
        if last_row > code_row and (first_col == code_col or heading in DRAWING_HEADINGS or
                                   extra_label in heading or remark_label in heading or DRAWING_TITLE_RE.match(heading)):
            if first_col == code_col:
                code_merged_down = True
            merged_header = True

    top_candidates = [(code_row, col) for col in range(len(upper_labels)) if col != code_col]
    top_candidates += [(code_row - 1, col) for col in sorted(previous_columns) if col != code_col]
    top_has_drawings = any(
        col < len(labels[row]) and labels[row][col]
        and extra_label not in labels[row][col] and remark_label not in labels[row][col]
        and labels[row][col] not in DRAWING_HEADINGS
        and (DRAWING_TITLE_RE.match(labels[row][col])
             or (col > code_col and drawing_number_key(header[row][col]) in accepted_keys))
        for row, col in top_candidates
    )

    drawing_group_cols = set()
    metadata_row_next_empty = False
    header_end = code_row
    if code_row + 1 < len(labels) and (code_col >= len(labels[code_row + 1]) or not labels[code_row + 1][code_col]):
        next_labels = labels[code_row + 1]
        next_raw = header[code_row + 1]
        metadata_cols = [
            col for col, heading in enumerate(upper_labels)
            if col != code_col and col not in horizontal_groups and _is_metadata_heading(heading, extra_label, remark_label)
        ]
        metadata_row_next_empty = all(col >= len(next_labels) or not next_labels[col] for col in metadata_cols)
        max_metadata_col = max(metadata_cols, default=code_col)

        if not top_has_drawings:
            for g_start, g_end, g_heading in set(horizontal_groups.values()):
                if extra_label in g_heading or remark_label in g_heading:
                    continue
                span_cols = list(range(g_start, min(g_end + 1, len(next_labels))))
                if _is_metadata_heading(g_heading, extra_label, remark_label) and not any(
                    col < len(next_labels) and DRAWING_TITLE_RE.match(next_labels[col]) for col in span_cols
                ):
                    continue
                drawing_group_cols.update(_validated_drawing_span(span_cols, next_labels, next_raw, accepted_keys))

            if metadata_row_next_empty:
                start_col = max(code_col, max_metadata_col) + 1
                trailing_cols = [col for col in range(start_col, len(next_labels))
                                 if col not in horizontal_groups and next_labels[col]]
                if trailing_cols:
                    drawing_group_cols.update(_validated_drawing_span(trailing_cols, next_labels, next_raw, accepted_keys))

        split_header = any(
            col < len(next_labels) and next_labels[col] and col != code_col and (
                (DRAWING_TITLE_RE.match(next_labels[col]) and _allows_explicit_drawing_subcol(
                    col, code_col, above, col in horizontal_groups, top_has_drawings, extra_label, remark_label))
                or ((not above or above in DRAWING_HEADINGS or col in horizontal_groups
                     or not _is_metadata_heading(above, extra_label, remark_label)) and (
                    extra_label in next_labels[col] or remark_label in next_labels[col]
                ))
            )
            for col, above in enumerate(upper_labels)
        )
        if merged_header or split_header or drawing_group_cols:
            header_end += 1

    has_subrow_drawings = bool(drawing_group_cols) or (
        header_end > code_row and any(
            col > code_col and col < len(labels[header_end]) and labels[header_end][col]
            and DRAWING_TITLE_RE.match(labels[header_end][col])
            and _allows_explicit_drawing_subcol(
                col, code_col, upper_labels[col], col in horizontal_groups,
                top_has_drawings, extra_label, remark_label
            )
            for col in range(len(upper_labels))
        )
    )

    candidate_cells = list(top_candidates)
    prev_drawing_cols = set()
    if code_row > 0 and not top_has_drawings and not has_subrow_drawings:
        prev_row = code_row - 1
        prev_labels = labels[prev_row]
        prev_raw = header[prev_row]
        last_text_col = code_col
        for col in range(code_col + 1, len(prev_labels)):
            lbl = prev_labels[col]
            key = drawing_number_key(prev_raw[col]) if lbl else ""
            if col in prev_banner_cols or (lbl and (
                extra_label in lbl or remark_label in lbl or lbl in DRAWING_HEADINGS
                or not (key and (key in accepted_keys or key.isdigit()) and _is_whole_header_token(prev_raw[col], key, accepted_keys))
            )):
                last_text_col = col
        prev_bare_cols = [
            col for col in range(last_text_col + 1, len(prev_labels))
            if col not in previous_columns and col not in prev_banner_cols
            and (col >= len(upper_labels) or not upper_labels[col])
            and prev_labels[col] and not DRAWING_TITLE_RE.match(prev_labels[col])
        ]
        if len(prev_bare_cols) >= 2 or (len(prev_bare_cols) == 1 and len(accepted_keys) <= 1):
            prev_drawing_cols.update(_validated_drawing_span(prev_bare_cols, prev_labels, prev_raw, accepted_keys))

        for col in range(len(prev_labels)):
            if col == code_col or col in previous_columns or col in prev_banner_cols or not prev_labels[col]:
                continue
            below = upper_labels[col] if col < len(upper_labels) else ""
            if extra_label in prev_labels[col] or remark_label in prev_labels[col]:
                if not below:
                    candidate_cells.append((prev_row, col))
            elif col > code_col and (
                (DRAWING_TITLE_RE.match(prev_labels[col]) and not _is_metadata_heading(below, extra_label, remark_label))
                or col in prev_drawing_cols
            ):
                candidate_cells.append((prev_row, col))

    if header_end > code_row:
        next_labels = labels[header_end]
        candidate_cells += [
            (header_end, col) for col, above in enumerate(upper_labels)
            if col != code_col and col < len(next_labels) and (
                col in drawing_group_cols or col in horizontal_groups
                or not above or above in DRAWING_HEADINGS
                or (col > code_col and not _is_metadata_heading(above, extra_label, remark_label))
            )
        ]

    columns = {code_col: config.VENDOR_COL_CODE}
    drawing_columns = {}
    for row, col in candidate_cells:
        if col >= len(labels[row]):
            continue
        value = labels[row][col]
        if not value or col in columns or col in drawing_columns.values():
            continue
        allow_split_meta = (
            row <= code_row or not upper_labels[col] or upper_labels[col] in DRAWING_HEADINGS
            or col in horizontal_groups or not _is_metadata_heading(upper_labels[col], extra_label, remark_label)
        )
        if extra_label in value and allow_split_meta:
            if 'VENDOR_EXTRA' not in columns.values():
                columns[col] = 'VENDOR_EXTRA'
        elif remark_label in value and allow_split_meta:
            if 'VENDOR_REMARK' not in columns.values():
                columns[col] = 'VENDOR_REMARK'
        else:
            raw = header[row][col]
            key = drawing_number_key(raw)
            if value in DRAWING_HEADINGS or not key:
                continue
            if row < code_row:
                allowed = bool(DRAWING_TITLE_RE.match(value)) or (
                    col > code_col and ((col in previous_columns and key in accepted_keys) or col in prev_drawing_cols)
                )
            elif row == code_row:
                allowed = bool(DRAWING_TITLE_RE.match(value)) or (col > code_col and key in accepted_keys)
            elif DRAWING_TITLE_RE.match(value):
                allowed = _allows_explicit_drawing_subcol(
                    col, code_col, upper_labels[col], col in horizontal_groups,
                    top_has_drawings, extra_label, remark_label
                )
            else:
                in_group = (
                    col in drawing_group_cols
                    or (upper_labels[col] in DRAWING_HEADINGS and col not in horizontal_groups and metadata_row_next_empty)
                    or (not upper_labels[col] and code_merged_down and metadata_row_next_empty)
                )
                allowed = (
                    not top_has_drawings and col > code_col and in_group
                    and _is_whole_header_token(raw, key, accepted_keys)
                    and (key in accepted_keys or (col in drawing_group_cols and key.isdigit()))
                )
            if not allowed:
                continue
            previous_col = drawing_columns.get(key)
            if previous_col is not None and previous_col != col:
                raise ValueError(f"Sheet 3 có hai cột {get_column_letter(previous_col + 1)} và "
                                 f"{get_column_letter(col + 1)} cùng số bản vẽ '{key}'.")
            drawing_columns[key] = col

    matched_drawings = {key: pdf_drawings.get(key, key) for key in drawing_columns}
    for original, corrected in ocr_alternatives.items():
        if original in drawing_columns or corrected not in drawing_columns:
            continue
        if corrected in pdf_drawings or matched_drawings[corrected] != corrected:
            raise ValueError(f"Bản vẽ PDF '{pdf_drawings[original]}' trùng cột Excel với số '{corrected}'.")
        matched_drawings[corrected] = pdf_drawings[original]

    for key, col in drawing_columns.items():
        columns[col] = matched_drawings[key]
    return columns, list(matched_drawings.values()), header_end


def _format_drawing_tag(name):
    text = str(name).strip()
    return f"BV{text}" if text.isdigit() else text


def _format_drawing_list(names, limit=15):
    items = [_format_drawing_tag(name) for name in names]
    if len(items) > limit:
        return ", ".join(items[:limit]) + f", ... (+{len(items) - limit})"
    return ", ".join(items)


def validate_vendor_drawings(drawing_names, vendor_drawings, sheet_name=""):
    """So danh sách số bản vẽ PDF và Excel trước khi đối soát."""
    pdf_list = list(dict.fromkeys(drawing_names or ()))
    if not pdf_list:
        return
    location = f" trong sheet '{sheet_name}'" if sheet_name else ""
    if not vendor_drawings:
        raise ValueError(f"Không tìm thấy cột bản vẽ nào{location} của file Vendor.")

    vendor_set = set(vendor_drawings)
    matched = [name for name in pdf_list if name in vendor_set]
    if not matched:
        raise ValueError(
            f"Không có số bản vẽ nào khớp PDF{location} "
            f"(PDF: {_format_drawing_list(pdf_list)} | Excel: {_format_drawing_list(vendor_drawings)})."
        )

    missing = [name for name in pdf_list if name not in vendor_set]
    if missing:
        pdf_set = set(pdf_list)
        extra = [name for name in vendor_drawings if name not in pdf_set]
        info_parts = [f"sheet '{sheet_name}'"] if sheet_name else []
        if extra:
            info_parts.append(f"Excel có cột không khớp PDF: {_format_drawing_list(extra)}")
        detail = f" ({'; '.join(info_parts)})" if info_parts else ""
        raise ValueError(f"Excel thiếu {_format_drawing_list(missing, limit=20)}{detail}.")


def load_vendor_data_dynamic(excel_path, sheet_name, drawing_names, code_col_name):
    """Tìm vị trí cột và đọc khối lượng Sheet 3."""
    with pd.ExcelFile(excel_path, engine="calamine") as workbook:
        actual_sheet = get_actual_sheet_name(workbook, sheet_name)
        print(f"-> Đang tìm cột khối lượng trong sheet '{actual_sheet}'...")
        sheet = workbook.book.get_sheet_by_name(actual_sheet)
        header = sheet.to_python(skip_empty_area=False, nrows=20)
        merges = getattr(sheet, "merged_cell_ranges", None) or ()
        columns, vendor_drawings, header_end = vendor_header_layout(header, merges, drawing_names, code_col_name)
        validate_vendor_drawings(drawing_names, vendor_drawings, sheet_name=actual_sheet)
        usecols = sorted(columns)
        df_vendor = workbook.parse(
            sheet_name=actual_sheet, header=None, usecols=usecols, skiprows=header_end + 1,
            names=[columns[col] for col in usecols], dtype={config.VENDOR_COL_CODE: str},
        )

    df_vendor = df_vendor.dropna(subset=[config.VENDOR_COL_CODE])
    df_vendor.attrs["vendor_drawings"] = vendor_drawings
    df_vendor.attrs["sheet_name"] = actual_sheet
    return df_vendor

# ==========================================
# 3. ĐỊNH DẠNG FORM & ÁNH XẠ SINGLE MAPPING (MAPDATA)
# ==========================================


BOQ_COLUMN_ALIASES = {
    "Description": ("Tên hàng hóa", "Tên vật tư"),
    "Specification": ("Quy cách", "Thông số kỹ thuật"),
    "Unit": ("Đơn vị", "Đơn vị tính", "ĐVT"),
    "Material Cost": ("Giá vật tư", "Đơn giá vật tư"),
    "Labor Cost": ("Labour Cost", "Giá nhân công", "Đơn giá nhân công"),
}


def _boq_header_key(value):
    text = unicodedata.normalize("NFKD", str(value).casefold()).replace("đ", "d")
    return re.sub(r"[^a-z0-9]", "", text)


def _boq_header_forms(value):
    label = str(value).strip()
    return tuple(dict.fromkeys(_boq_header_key(text) for text in (
        label, label.split("(", 1)[0], label.split("\n", 1)[0],
    )))


def _resolve_boq_columns(columns):
    normalized = {}
    for column in columns:
        for form in _boq_header_forms(column):
            normalized.setdefault(form, column)

    resolved = {}
    for field, header in config.MASTER_COL_MAP.items():
        if header in columns:
            resolved[field] = header
            continue
        for candidate in (header, *BOQ_COLUMN_ALIASES.get(field, ())):
            column = normalized.get(_boq_header_key(candidate))
            if column is not None:
                resolved[field] = column
                break
    return resolved


def format_master_report(df_pivot, drawing_columns, master_data_path):
    """Đắp thêm các cột Thông tin (Mô tả, Đơn giá...) từ file MapData.xlsx."""
    print("📝 Đang thiết lập Form Báo cáo và Ánh xạ Master Mapping...")

    base_cols = [
        "No (STT)", "SDAC Code", "SDAC Code nhân công", "Description",
        "Specification", "Unit", "Material Cost", "Labor Cost"
    ]

    df_report = df_pivot.copy()
    df_report['SDAC Code'] = df_report['SDAC_CODE'].astype(
        str).str.strip().str.upper()
    valid_codes = {code for code in df_report['SDAC Code'].unique() if not G_CODE.fullmatch(code)}
    labor_pairs = set()
    boq_material_codes = None

    if master_data_path and os.path.exists(master_data_path):
        print("-> Đang ánh xạ thông tin vật tư & Giá từ MapData...")
        target_master_sheet = getattr(config, 'MASTER_SHEET_NAME', 0)
        actual_master_sheet = get_actual_sheet_name(
            master_data_path, target_master_sheet)
        print(
            f"   [+] Radar dò Master: Chốt đọc dữ liệu từ Sheet '{actual_master_sheet}'")

        master_key_col = config.MASTER_COL_MAP.get(
            "Code_Master", "Code_Master")
        search_key = _boq_header_key(master_key_col)

        header_row_idx = 0
        is_header_found = False

        try:
            df_raw = pd.read_excel(
                master_data_path, sheet_name=actual_master_sheet, header=None, nrows=20, engine="calamine")
            for r_idx in range(len(df_raw)):
                for c_idx in range(len(df_raw.columns)):
                    if search_key in _boq_header_forms(df_raw.iloc[r_idx, c_idx]):
                        header_row_idx = r_idx
                        is_header_found = True
                        print(
                            f"   [+] Radar Master: Chốt cột '{master_key_col}' nằm tại dòng số {r_idx + 1}")
                        break
                if is_header_found:
                    break
        except Exception as e:
            print(f"   ⚠️ Lỗi khi quét Radar Master: {e}")

        # Đọc trực tiếp từ Excel bằng Calamine Rust Engine (nhanh, chuẩn xác và không tạo file rác .pkl)
        df_master = pd.read_excel(
            master_data_path,
            sheet_name=actual_master_sheet,
            header=header_row_idx,
            engine="calamine"
        )
        df_master.columns = df_master.columns.astype(str).str.strip()
        master_columns = _resolve_boq_columns(df_master.columns)
        key_col = master_columns.get("Code_Master")

        if key_col is not None:
            df_master[key_col] = df_master[key_col].astype(
                str).str.strip().str.upper()
            boq_material_codes = {code for code in df_master[key_col].dropna() if code.startswith("M")}
            labor_col = master_columns.get("SDAC Code nhân công")
            if labor_col is not None:
                mapping = df_master[[key_col, labor_col]].dropna()
                labor_codes = mapping[labor_col].astype(str).str.strip().str.upper()
                labor_pairs = {
                    (material, labor)
                    for material, labor in zip(mapping[key_col], labor_codes)
                    if material.startswith("M") and labor.startswith("L")
                }
            df_master = df_master.drop_duplicates(
                subset=[key_col], keep='first')

            rename_dict = {actual: field for field, actual in master_columns.items() if field != "Code_Master"}
            df_master_sub = df_master.loc[df_master[key_col].isin(valid_codes), [key_col, *rename_dict]]
            df_master_sub = df_master_sub.rename(columns=rename_dict)

            df_report = pd.merge(
                df_report, df_master_sub, left_on='SDAC Code', right_on=key_col, how='left')
            missing = [field for field in base_cols[2:] if field not in master_columns]
            if missing:
                print(f"⚠️ Không tìm thấy cột BOQ: {', '.join(missing)}")
        else:
            print(
                f"⚠️ Lỗi: Không tìm thấy cột khóa '{master_key_col}' trong file Master!")
    else:
        print("⚠️ Chưa có file MapData. Bỏ qua bước ánh xạ giá.")

    for col in base_cols:
        if col not in df_report.columns:
            df_report[col] = ""
        else:
            df_report[col] = df_report[col].fillna("")

    df_report['Khối lượng tổng'] = df_report[drawing_columns].sum(axis=1)

    def format_qty(val):
        try:
            f_val = float(val)
            return "-" if f_val == 0 else f_val
        except Exception:
            return "-"

    for col in drawing_columns + ['Khối lượng tổng']:
        df_report[col] = df_report[col].apply(format_qty)

    df_report['Phụ trội'] = df_report.get('PHU_TROI', "")
    df_report['Remark'] = df_report.get('REMARK', "")
    df_report['Note'] = ""
    df_report['No (STT)'] = range(1, len(df_report) + 1)

    # Đổi vị trí 4 cột: Đưa các cột Khối lượng tổng, Phụ trội, Remark, Note lên trước,
    # toàn bộ các cột bản vẽ CAD (0105, 0205...) sẽ để ở cuối cùng theo đúng yêu cầu
    summary_cols = ["Khối lượng tổng", "Phụ trội", "Remark", "Note"]
    final_columns = base_cols + summary_cols + drawing_columns
    report = df_report[final_columns].copy()
    report.attrs["labor_pairs"] = labor_pairs
    report.attrs["boq_material_codes"] = boq_material_codes
    return report

# ==========================================
# 4. ĐỐI SOÁT VÒNG 2: BẢN VẼ CHUẨN AI VS GATE PASS PDF
# ==========================================


def build_gate_pass_reconciliation_df(df_ai, drawing_columns, dict_gatepass):
    """
    Tạo bảng đối soát Vòng 2 (Sheet 2):
    - Cộng tổng tất cả các dòng có cùng SDAC Code (KHÔNG tính dòng có Remark = SDV).
    - Trường hợp chỉ có dòng Remark = SDV -> KL yêu cầu Vendor mang vào = 0.
    - So sánh với KL trên Biên bản vật tư (Gate Pass):
    + Nếu KL Bản vẽ (Vendor) <= KL Gate Pass -> ĐÚNG (Hợp lệ).
    + Nếu KL Bản vẽ (Vendor) > KL Gate Pass  -> SAI (Tô đỏ).
    """
    def safe_float(val):
        try:
            return round(float(val), 2)
        except Exception:
            return 0.0

    # Thu thập thông tin mô tả và tính toán khối lượng theo từng mã trên Bản vẽ
    drawing_summary = {}
    for _, row in df_ai.iterrows():
        code = str(row['SDAC Code']).strip().upper()
        remark = "SDV" if "SDV" in str(row.get('Remark', '')).upper() else ""
        row_qty = sum(safe_float(row[col]) for col in drawing_columns)

        if code not in drawing_summary:
            drawing_summary[code] = {
                "Description": row.get("Description", ""),
                "Specification": row.get("Specification", ""),
                "Unit": row.get("Unit", ""),
                "total_drawing_qty": 0.0,
                "sdv_qty": 0.0,
                "vendor_req_qty": 0.0
            }

        drawing_summary[code]["total_drawing_qty"] = round(
            drawing_summary[code]["total_drawing_qty"] + row_qty, 2)
        if remark == "SDV":
            drawing_summary[code]["sdv_qty"] = round(
                drawing_summary[code]["sdv_qty"] + row_qty, 2)
        else:
            # Chỉ cộng các dòng KHÔNG phải SDV
            drawing_summary[code]["vendor_req_qty"] = round(
                drawing_summary[code]["vendor_req_qty"] + row_qty, 2)

    # Logic so sánh với tất cả các code trong file excel
    # # Hợp nhất danh sách mã từ cả Bản vẽ và Gate Pass (để không sót mã nào)
    # all_codes = list(drawing_summary.keys())
    # for gp_code in dict_gatepass.keys():
    #     if gp_code not in drawing_summary:
    #         all_codes.append(gp_code)

    # Logic so sánh với những code có trên file pdf BBVT
    all_codes = [code for code in dict_gatepass if not G_CODE.fullmatch(code)]

    gp_rows = []
    # Lưu dòng bị lỗi (bắt đầu từ dòng 2 trên Excel) để tô đỏ
    gp_error_row_indices = []

    for idx, code in enumerate(all_codes, start=1):
        info = drawing_summary.get(code, {
            "Description": "(Không có trên bản vẽ)",
            "Specification": "",
            "Unit": "",
            "total_drawing_qty": 0.0,
            "sdv_qty": 0.0,
            "vendor_req_qty": 0.0
        })

        total_bv = info["total_drawing_qty"]
        sdv_q = info["sdv_qty"]
        # Đã loại trừ SDV (Nếu chỉ có SDV thì tự động = 0.0)
        ven_req = info["vendor_req_qty"]
        gp_actual = round(float(dict_gatepass.get(code, 0.0)), 2)
        diff = round(gp_actual - ven_req, 2)

        # Đánh giá theo đúng quy tắc: ven_req <= gp_actual là ĐÚNG, ven_req > gp_actual là SAI (Tô đỏ)
        if ven_req > gp_actual:
            missing_qty = round(ven_req - gp_actual, 2)
            status = f"SAI LỆCH: Mang vào thiếu {missing_qty} (Cần: {ven_req} | BBGN: {gp_actual})"
            gp_error_row_indices.append(idx + 1)  # +1 vì dòng 1 là Header
        else:
            if ven_req == 0 and sdv_q > 0:
                status = "Hợp lệ (100% Vật tư kho SDV cấp -> Vendor = 0)"
            elif total_bv == 0 and gp_actual > 0:
                status = "Hợp lệ (Vật tư mang dư/ngoài bản vẽ)"
            elif gp_actual == ven_req:
                status = "Hợp lệ (Khớp 100%)"
            else:
                status = f"Hợp lệ (Mang dư {diff} so với bản vẽ)"

        gp_rows.append({
            "No (STT)": idx,
            "SDAC Code": code,
            "Description": info["Description"],
            "Specification": info["Specification"],
            "Unit": info["Unit"],
            "Tổng KL Bản Vẽ": total_bv,
            "KL Vật Tư SDV": sdv_q,
            "KL Vendor Cần Mang Vào (Trừ SDV)": ven_req,
            "KL Thực Tế BBGN": gp_actual,
            "Chênh Lệch (BBGN - Cần Mang)": diff,
            "Kết Luận Đối Soát": status
        })

    return pd.DataFrame(gp_rows), gp_error_row_indices

def auto_fit_columns_and_rows(ws, default_row_height=24, header_row_height=28):
    """
    Tự động căn chỉnh độ rộng cột và chiều cao hàng tối ưu (chuẩn hóa hiển thị giống Excel 2):
    1. Cột Specification (quy cách) được mở rộng rộng rãi (~50 ký tự) như thao tác kéo chuột thủ công.
    2. Các cột khác tự động tính toán độ rộng theo nội dung và tiêu đề dài nhất (+ padding 3-4 ký tự).
    3. Toàn bộ hàng dữ liệu được đặt chiều cao chuẩn 24pt (thanh thoát, 1 dòng gọn gàng như excel2),
       hàng tiêu đề đặt 28pt.
    """
    # 1. Chiều cao hàng tiêu đề (Header row)
    ws.row_dimensions[1].height = header_row_height

    # 2. Bảng cấu hình độ rộng ưu tiên cho các cột phổ biến
    column_width_presets = {
        "sdac code nhân công": 19,
        "sdac code": 16,
        "no (stt)": 8,
        "stt": 8,
        "no": 8,
        "description": 28,
        "specification": 50,  # Kéo dài cột Specification ra một đoạn để chữ nằm gọn 1 dòng
        "unit": 8,
        "đvt": 8,
        "material cost": 14,
        "labor cost": 14,
        "khối lượng tổng": 16,
        "tổng kl bản vẽ": 16,
        "kl vật tư sdv": 15,
        "kl vendor cần mang vào (trừ sdv)": 22,
        "kl thực tế bbgn": 18,
        "chênh lệch (bbgn - cần mang)": 20,
        "kl thực tế gate pass": 18,
        "chênh lệch (gate pass - cần mang)": 20,
        "phụ trội": 10,
        "remark": 10,
        "chi phí vật tư": 18,
        "chi phí nhân công": 20,
        "note": NOTE_COLUMN_WIDTH,
        "kết luận đối soát": 38,
    }

    # 3. Tính toán và gán độ rộng cho từng cột
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        header_val = str(col[0].value or "").strip().lower()

        # Kiểm tra xem có cấu hình preset cho tiêu đề cột này không (ưu tiên so khớp chuỗi dài trước)
        preset_w = None
        for key in sorted(column_width_presets.keys(), key=len, reverse=True):
            if key in header_val:
                preset_w = column_width_presets[key]
                break

        if header_val == "note":
            longest = max((len(line) for cell in col for line in str(cell.value or "").splitlines()), default=0)
            ws.column_dimensions[col_letter].width = min(80, max(NOTE_COLUMN_WIDTH, longest + 3))
        elif preset_w is not None:
            ws.column_dimensions[col_letter].width = preset_w
        else:
            # Tự động tính độ dài lớn nhất trong cột
            max_len = 0
            for cell in col:
                if cell.value is not None:
                    lines = str(cell.value).split('\n')
                    for line in lines:
                        max_len = max(max_len, len(str(line).strip()))
            # Thêm 3 ký tự padding cho thoáng, tối thiểu 9 ký tự
            ws.column_dimensions[col_letter].width = max(max_len + 3, 9)

    # 4. Đặt chiều cao cho từng hàng dữ liệu (Data rows)
    note_idx = next((cell.column for cell in ws[1] if str(cell.value).strip().lower() == "note"), None)
    for row_idx in range(2, ws.max_row + 1):
        max_lines = 1
        for col_idx in range(1, ws.max_column + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            if cell.data_type == 'f':
                continue
            col_letter = get_column_letter(col_idx)
            w = ws.column_dimensions[col_letter].width or 10
            val = str(cell.value or '')
            if '\n' in val or col_idx == note_idx:
                lines = sum(
                    max(1, math.ceil(len(part) / max(1, w * 0.9)))
                    for part in val.split('\n')
                )
                max_lines = max(max_lines, lines)
            else:
                # Nếu chuỗi dài gấp rưỡi độ rộng cột (thường là Note hoặc Spec rất dài)
                if len(val) > w * 1.4 and col_idx not in [1, 2, 3]:
                    estimated = max(1, int(len(val) / w) + 1)
                    max_lines = max(max_lines, min(estimated, 3))

        if max_lines > 1:
            ws.row_dimensions[row_idx].height = min(409, max(default_row_height, max_lines * 18))
        else:
            ws.row_dimensions[row_idx].height = default_row_height


# ==========================================
# 5. ĐỐI SOÁT CHÉO ĐA ĐIỀU KIỆN & XUẤT BÁO CÁO 2 SHEET
# ==========================================


def add_report_costs(ws, border):
    columns = {cell.value: cell.column for cell in ws[1]}
    material_cost = columns["Remark"] + 1
    labor_cost = material_cost + 1
    ws.insert_cols(material_cost, 2)
    ws.insert_rows(2)
    ws.cell(2, 1, "Tổng chi phí")
    ws.cell(1, material_cost, "Chi phí vật tư")
    ws.cell(1, labor_cost, "Chi phí nhân công")
    for column in (material_cost, labor_cost):
        heading = ws.cell(1, column)
        heading._style = ws.cell(1, columns["Remark"])._style
        letter = get_column_letter(column)
        total = f"=SUM({letter}3:{letter}{ws.max_row})" if ws.max_row >= 3 else "=0"
        ws.cell(2, column, total).font = Font(bold=True)
        for row in range(2, ws.max_row + 1):
            cell = ws.cell(row, column)
            cell.border = border
            cell.number_format = '#,##0;-#,##0;"-"'

    for row in range(3, ws.max_row + 1):
        price_m, price_l, qty, extra, remark = (
            f"{get_column_letter(columns[name])}{row}"
            for name in ("Material Cost", "Labor Cost", "Khối lượng tổng", "Phụ trội", "Remark")
        )
        ws.cell(row, material_cost, f'=IF(AND({remark}="",COUNT({price_m},{qty})=2),{price_m}*{qty},"")')
        ws.cell(row, labor_cost,
                f'=IF(COUNT({price_l},{qty})=2,{price_l}*{qty}*(1+IFERROR(VALUE({extra}),0)),"")')


def payment_quantity(value):
    """Đọc khối lượng và phân biệt ô trống với ô có số 0."""
    try:
        qty = float(value)
    except (TypeError, ValueError):
        return None
    return qty if math.isfinite(qty) else None


def format_labor_note(material_qty, labor_qty, material_detail, labor_detail, result=""):
    note = f"PDF {material_qty:g} ({material_detail}) | Sheet 3 {labor_qty:g} ({labor_detail})"
    return f"{note} | {result}" if result else note


def format_labor_amounts(groups, *, include_zero=False):
    return " + ".join(
        f"{code} [PT:{extra or '0%'}, RM:{remark or 'Trống'}] = {qty:g}"
        for extra, amounts in groups
        for (code, remark), qty in sorted(amounts.items())
        if include_zero or round(qty, 2)
    )


def labor_totals_by_extra(quantities):
    totals = defaultdict(lambda: defaultdict(float))
    for (labor, extra, _), amounts in quantities.items():
        for item, qty in amounts.items():
            totals[labor, extra][item] += qty
    return totals


def format_labor_summary(totals, labor, extras):
    parts = []
    for extra in extras:
        amounts_by_code = defaultdict(list)
        for (code, remark), qty in sorted(totals[labor, extra].items()):
            amounts_by_code[code].append((remark, qty))
        for code, amounts in amounts_by_code.items():
            qty = round(sum(qty for _, qty in amounts), 2)
            remarks = ", ".join(f"{remark}: {round(amount, 2):g}"
                                for remark, amount in amounts if remark and round(amount, 2))
            detail = f"{code} [PT:{extra or '0%'}] = {qty:g}"
            parts.append(f"{detail} ({remarks})" if remarks else detail)
    return " + ".join(parts)


def compact_labor_rows(kind, labor, extra, header, issues):
    drawings, segments, quantities = [], [], []
    length = len(header)
    for drawing, pdf_qty, vendor_qty in issues:
        segment = format_labor_drawing(drawing, pdf_qty, vendor_qty)
        if segments and length + len(segment) + 3 > 20 * NOTE_COLUMN_WIDTH * 0.9:
            yield labor, drawings, " | ".join([header, *segments]), extra, "", (kind, quantities)
            drawings, segments, quantities = [], [], []
            length = len(header)
        drawings.append(drawing)
        segments.append(segment)
        quantities.append((drawing, pdf_qty, vendor_qty))
        length += len(segment) + 3
    if segments:
        yield labor, drawings, " | ".join([header, *segments]), extra, "", (kind, quantities)


def material_labor_rows(df_ai, df_vendor, drawing_columns, vendor_drawings):
    """Suy khối lượng nhân công từ bản vẽ rồi so với dòng L trong Sheet 3."""
    labor_by_material = defaultdict(set)
    for material, labor in df_ai.attrs.get("labor_pairs", ()):
        labor_by_material[material].add(labor)
    # Một mã M có một mã L. Nhiều mã M có thể dùng chung mã L.
    labor_by_material = {material: next(iter(labors)) for material, labors in labor_by_material.items()
                         if len(labors) == 1}
    materials_by_labor = defaultdict(list)
    for material, labor in sorted(labor_by_material.items()):
        materials_by_labor[labor].append(material)
    boq_materials = df_ai.attrs.get("boq_material_codes")

    expected = defaultdict(lambda: defaultdict(float))
    pdf_labors = defaultdict(float)
    missing_boq = defaultdict(float)
    for _, row in df_ai.iterrows():
        code = str(row["SDAC Code"]).strip().upper()
        labor = labor_by_material.get(code)
        missing_material = boq_materials is not None and code.startswith("M") and code not in boq_materials
        if not labor and code not in materials_by_labor and not missing_material:
            continue
        extra = norm_extra(row.get("Phụ trội", ""))
        remark = norm_remark(row.get("Remark", ""))
        for drawing in drawing_columns:
            qty = payment_quantity(row[drawing])
            if not qty:
                continue
            if labor:
                expected[labor, extra, drawing][code, remark] += qty
            elif missing_material:
                missing_boq[code, extra, drawing] += qty
            else:
                pdf_labors[code, extra, drawing] += qty

    paid = defaultdict(lambda: defaultdict(float))
    for _, row in df_vendor.iterrows():
        labor = str(row[config.VENDOR_COL_CODE]).strip().upper()
        if labor not in materials_by_labor:
            continue
        extra = norm_extra(row.get("VENDOR_EXTRA", ""))
        remark = norm_remark(row.get("VENDOR_REMARK", ""))
        for drawing in vendor_drawings:
            qty = payment_quantity(row[drawing])
            if qty is not None:
                paid[labor, extra, drawing][labor, remark] += qty

    notes = defaultdict(dict)
    mismatches = defaultdict(list)
    for (material, extra, drawing), qty in missing_boq.items():
        if round(qty, 2):
            notes[material, extra, "Chưa có code M trong BOQ"][drawing] = (
                f"{material} trên PDF = {qty:g} (Ven:—)"
            )

    drawings = dict.fromkeys([*drawing_columns, *vendor_drawings])
    drawing_order = {drawing: index for index, drawing in enumerate(drawings)}
    keys = expected.keys() | paid.keys() | pdf_labors.keys()
    def sort_key(key):
        labor, extra, drawing = key
        return labor, drawing_order[drawing], extra

    pdf_only, sheet_only = defaultdict(list), defaultdict(list)
    for key in sorted(expected.keys() - paid.keys(), key=sort_key):
        if round(sum(expected[key].values()), 2):
            pdf_only[key[0], key[2]].append(key)
    for key in sorted(paid.keys() - expected.keys(), key=sort_key):
        if round(sum(paid[key].values()), 2):
            sheet_only[key[0], key[2]].append(key)

    for labor, drawing in sorted(pdf_only.keys() & sheet_only.keys(),
                                 key=lambda item: (item[0], drawing_order[item[1]])):
        pdf_keys = pdf_only[labor, drawing]
        sheet_keys = sheet_only[labor, drawing]
        pdf_extras = tuple(key[1] for key in pdf_keys)
        sheet_extras = tuple(key[1] for key in sheet_keys)
        m_qty = round(sum(sum(expected[key].values()) for key in pdf_keys), 2)
        l_qty = round(sum(sum(paid[key].values()) for key in sheet_keys), 2)
        mismatches[labor, pdf_extras, sheet_extras, "Lệch phụ trội M–L"].append((drawing, m_qty, l_qty))
        keys.difference_update(pdf_keys, sheet_keys)

    for key in sorted(keys, key=sort_key):
        labor, extra, drawing = key
        source = expected.get(key, {})
        actual = paid.get(key, {})
        m_qty = round(sum(source.values()), 2)
        l_qty = round(sum(actual.values()), 2)
        pdf_l_qty = round(pdf_labors.get(key, 0.0), 2)
        if m_qty == l_qty and (source or not pdf_l_qty):
            continue

        material_detail = format_labor_amounts([(extra, source)])
        labor_detail = format_labor_amounts([(extra, actual)])
        if not source:
            kind = "Thiếu khối lượng code M"
            materials = ", ".join(materials_by_labor[labor])
            material_detail = f"Thiếu {materials} [PT:{extra or '0%'}] theo BOQ"
            if not l_qty:
                material_detail += f", PDF có {labor} = {pdf_l_qty:g}"
            result = f"Thiếu vật tư tương ứng với {labor}"
        else:
            if key not in paid:
                kind = "Thiếu item nhân công"
                labor_detail = f"{labor} chưa kê khối lượng"
            elif not l_qty:
                kind = "Thiếu khối lượng code L"
                labor_detail = format_labor_amounts([(extra, actual)], include_zero=True)
            else:
                mismatches[labor, (extra,), (extra,), "Lệch khối lượng M–L"].append((drawing, m_qty, l_qty))
                continue
            delta = round(m_qty - l_qty, 2)
            result = f"Nhân công {'thiếu' if delta > 0 else 'thừa'} {abs(delta):g}"
        notes[labor, extra, kind][drawing] = format_labor_note(
            m_qty, l_qty, material_detail, labor_detail or f"{labor} chưa kê khối lượng", result
        )

    rows = []
    for (code, extra, kind), issues in notes.items():
        batch_drawings, lines = [], []
        wrapped_lines = 0
        for drawing, message in sorted(issues.items(), key=lambda item: drawing_order[item[0]]):
            line = f"{kind} BV {drawing} [PT:{extra or '0%'}]: {message}"
            line_height = math.ceil(len(line) / (NOTE_COLUMN_WIDTH * 0.9))
            # Chia ghi chú theo dòng hoàn chỉnh để Excel không cắt mất lỗi của bản vẽ.
            if lines and wrapped_lines + line_height > 20:
                rows.append((code, batch_drawings, "\n".join(lines), extra, "", None))
                batch_drawings, lines = [], []
                wrapped_lines = 0
            batch_drawings.append(drawing)
            lines.append(line)
            wrapped_lines += line_height
        if lines:
            rows.append((code, batch_drawings, "\n".join(lines), extra, "", None))
    if mismatches:
        pdf_totals = labor_totals_by_extra(expected)
        sheet_totals = labor_totals_by_extra(paid)
        for (labor, pdf_extras, sheet_extras, kind), issues in mismatches.items():
            pdf_summary = format_labor_summary(pdf_totals, labor, pdf_extras)
            sheet_summary = format_labor_summary(sheet_totals, labor, sheet_extras)
            header = f"{kind} — PDF {pdf_summary} | Sheet 3 {sheet_summary}"
            extra = pdf_extras[0] if pdf_extras == sheet_extras else ""
            rows.extend(compact_labor_rows(kind, labor, extra, header, issues))
    return rows


def additional_payment_rows(df_ai, df_vendor, drawing_columns):
    """Bổ sung lỗi khi kiểm tra ngược Sheet 3 và đối soát M–L."""
    vendor_drawings = df_vendor.attrs.get("vendor_drawings", [col for col in drawing_columns if col in df_vendor])
    paid_qty = {}
    for _, row in df_vendor.iterrows():
        code = str(row[config.VENDOR_COL_CODE]).strip().upper()
        is_g_code = bool(G_CODE.fullmatch(code))
        if not (code.startswith("M") or is_g_code):
            continue
        extra = norm_extra(row.get("VENDOR_EXTRA", "")) if is_g_code else ""
        remark = norm_remark(row.get("VENDOR_REMARK", "")) if is_g_code else ""
        amounts = paid_qty.setdefault((code, extra, remark), dict.fromkeys(vendor_drawings, 0.0))
        for drawing in vendor_drawings:
            amounts[drawing] += payment_quantity(row[drawing]) or 0.0

    pdf_codes = set(df_ai["SDAC Code"].astype(str).str.strip().str.upper())
    pdf_drawings = set(drawing_columns)
    pdf_g_groups = {
        (str(row["SDAC Code"]).strip().upper(), norm_extra(row.get("Phụ trội", "")),
         norm_remark(row.get("Remark", "")))
        for _, row in df_ai.iterrows() if G_CODE.fullmatch(str(row["SDAC Code"]).strip().upper())
    }

    rows = []
    for code, extra, remark in sorted(paid_qty):
        is_g_code = bool(G_CODE.fullmatch(code))
        absent_from_pdf = (code, extra, remark) not in pdf_g_groups if is_g_code else code not in pdf_codes
        if not (is_g_code or (absent_from_pdf and code.startswith("M"))):
            continue
        label = "Thừa item thanh toán" if is_g_code else "Thừa item vật tư"
        subject = f"{code} [PT:{extra or 'Trống'}, RM:{remark or 'Trống'}]" if is_g_code else code
        quantities = [(drawing, round(amount, 2)) for drawing, amount in paid_qty[(code, extra, remark)].items()
                      if (absent_from_pdf or drawing not in pdf_drawings) and round(amount, 2) != 0]
        if len(quantities) == 1:
            drawing, amount = quantities[0]
            rows.append((code, [drawing],
                         f"{label} BV {drawing}: {subject} có trong Sheet 3, không có trên bản vẽ "
                         f"(AI:0 | Ven:{amount:g})", extra, remark, None))
        elif quantities:
            amounts = [f"BV {drawing} = {amount:g}" for drawing, amount in quantities]
            lines = [" | ".join(amounts[i:i + 2]) for i in range(0, len(amounts), 2)]
            note = f"{label} (không có trên PDF):\n" + "\n".join(lines)
            rows.append((code, [drawing for drawing, _ in quantities], note, extra, remark, None))

    rows.extend(material_labor_rows(df_ai, df_vendor, drawing_columns, vendor_drawings))
    return rows



def reconcile_and_highlight(df_ai, df_vendor, output_excel_path, drawing_columns, dict_gatepass=None):
    """
    Thực hiện đồng thời:
    - Vòng 1 (Sheet 1): Bản vẽ AI vs Sheet 3. Bảng khối lượng Vendor.
    - Vòng 2 (Sheet 2): Bản vẽ AI (đã trừ SDV) vs Biên bản vật tư Gate Pass PDF.
    """
    vendor_drawings = df_vendor.attrs.get(
        "vendor_drawings", [col for col in drawing_columns if col in df_vendor]
    )
    validate_vendor_drawings(
        drawing_columns, vendor_drawings, sheet_name=df_vendor.attrs.get("sheet_name", "")
    )
    use_extra = 'VENDOR_EXTRA' in df_vendor.columns
    use_remark = 'VENDOR_REMARK' in df_vendor.columns

    mode_desc = ["Code"]
    if use_extra:
        mode_desc.append("Phụ trội")
    if use_remark:
        mode_desc.append("Remark")
    print(
        f"🔍 [Vòng 1] Bắt đầu đối soát Bản vẽ vs Excel theo tổ hợp khóa: [{' + '.join(mode_desc)}]...")

    def safe_float(val, precision=2):
        try:
            value = float(val)
        except Exception:
            return 0.0
        return round(value, precision) if precision is not None else value

    def build_key(code, extra_val="", remark_val=""):
        c = str(code).strip().upper()
        is_g_code = bool(G_CODE.fullmatch(c))
        e = norm_extra(extra_val) if use_extra or is_g_code else ""
        r = norm_remark(remark_val) if use_remark or is_g_code else ""
        return (c, e, r)

    def format_cond_label(e_val, r_val, is_g_code=False):
        parts = []
        if use_extra or is_g_code:
            parts.append(f"PT:{e_val if e_val else 'Trống'}")
        if use_remark or is_g_code:
            parts.append(f"RM:{r_val if r_val else 'Trống'}")
        return ", ".join(parts)

    vendor_dict = {}
    vendor_code_details = {}

    for _, row in df_vendor.iterrows():
        raw_code = str(row[config.VENDOR_COL_CODE]).strip().upper()
        precision = None if G_CODE.fullmatch(raw_code) else 2
        key = build_key(raw_code, row.get('VENDOR_EXTRA', ""),
                        row.get('VENDOR_REMARK', ""))

        if key not in vendor_dict:
            vendor_dict[key] = {col: 0.0 for col in drawing_columns}

        for col in drawing_columns:
            if pd.notnull(row.get(col)):
                total = vendor_dict[key][col] + safe_float(row[col], precision)
                vendor_dict[key][col] = total if precision is None else round(total, precision)

        if raw_code not in vendor_code_details:
            vendor_code_details[raw_code] = {}
        vendor_code_details[raw_code][key] = vendor_dict[key]

    ai_group_totals = {}
    for _, row in df_ai.iterrows():
        key = build_key(row['SDAC Code'], row.get(
            'Phụ trội', ""), row.get('Remark', ""))
        if key not in ai_group_totals:
            ai_group_totals[key] = {col: 0.0 for col in drawing_columns}
        for col_name in drawing_columns:
            ai_group_totals[key][col_name] = round(
                ai_group_totals[key][col_name] + safe_float(row[col_name]), 2)

    error_cells = []

    for index, row in df_ai.iterrows():
        code = str(row['SDAC Code']).strip().upper()
        is_g_code = bool(G_CODE.fullmatch(code))
        key = build_key(code, row.get('Phụ trội', ""), row.get('Remark', ""))
        _, ai_e, ai_r = key
        reconcile_logs = []

        if code not in vendor_code_details:
            if is_g_code:
                reconcile_logs.extend(
                    f"Lệch BV {drawing} (AI:{amount:g} | Ven:0) - Chỉ có ở bản vẽ [{format_cond_label(ai_e, ai_r, True)}]"
                    for drawing, amount in ai_group_totals[key].items() if amount
                )
            if not reconcile_logs:
                reconcile_logs.append("Chỉ có ở bản vẽ")
            error_cells.append(f"ROW:{index + 2}")
        else:
            vendor_row_data = vendor_dict.get(
                key, {col: 0.0 for col in drawing_columns})
            for col_name in drawing_columns:
                total_ai_qty = ai_group_totals[key][col_name]
                vendor_qty = vendor_row_data.get(col_name, 0.0)
                if is_g_code:
                    vendor_qty = round(vendor_qty, 2)

                if total_ai_qty != vendor_qty:
                    if (is_g_code or use_extra or use_remark) and vendor_qty == 0.0:
                        ai_cond_str = format_cond_label(ai_e, ai_r, is_g_code)
                        ven_variants = []
                        for v_key, v_cols in vendor_code_details[code].items():
                            _, v_e, v_r = v_key
                            v_q = v_cols.get(col_name, 0.0)
                            if v_q != 0 and (not is_g_code or not ai_group_totals.get(v_key, {}).get(col_name)):
                                ven_variants.append(
                                    f"[{format_cond_label(v_e, v_r, is_g_code)}]={v_q}")

                        if ven_variants:
                            ven_info = ", ".join(ven_variants)
                            reconcile_logs.append(
                                f"Lệch BV {col_name}: AI [{ai_cond_str}]={total_ai_qty} | Vendor {ven_info}")
                        elif key not in vendor_code_details[code]:
                            reconcile_logs.append(
                                f"Lệch BV {col_name}: AI [{ai_cond_str}]={total_ai_qty} | Ven=0.0 (Không có dòng [{ai_cond_str}])")
                        else:
                            reconcile_logs.append(
                                f"Lệch BV {col_name} (AI:{total_ai_qty} | Ven:0.0) [{ai_cond_str}]")
                    else:
                        note = f"Lệch BV {col_name} (AI:{total_ai_qty} | Ven:{vendor_qty})"
                        if is_g_code:
                            note += f" [{format_cond_label(ai_e, ai_r, True)}]"
                        reconcile_logs.append(note)

                    col_excel_idx = df_ai.columns.get_loc(col_name) + 1
                    error_cells.append((index + 2, col_excel_idx))

        df_ai.at[index, 'Note'] = " | ".join(reconcile_logs)

    # Chuẩn bị bảng đối soát Vòng 2 (Gate Pass)
    df_gp_report = None
    gp_error_rows = []
    if dict_gatepass is not None:
        print(
            "🔍 [Vòng 2] Đang tính toán khối lượng chuẩn (Trừ SDV) và đối soát với BBGN...")
        df_gp_report, gp_error_rows = build_gate_pass_reconciliation_df(
            df_ai, drawing_columns, dict_gatepass)

    extra_rows = []
    labor_details = {}
    for code, affected_drawings, note, extra, remark, detail in additional_payment_rows(df_ai, df_vendor, drawing_columns):
        row_num = len(df_ai) + len(extra_rows) + 2
        extra_rows.append({"No (STT)": row_num - 1, "SDAC Code": code, "Khối lượng tổng": "-",
                           "Phụ trội": extra, "Remark": remark, "Note": note})
        if detail:
            labor_details[row_num] = detail
        affected_columns = [df_ai.columns.get_loc(drawing) + 1 for drawing in affected_drawings
                            if drawing in drawing_columns]
        if affected_columns:
            error_cells.extend((row_num, column) for column in affected_columns)
        else:
            error_cells.append(f"ROW:{row_num}")
    if extra_rows:
        df_ai = pd.concat([df_ai, pd.DataFrame(extra_rows).reindex(columns=df_ai.columns)], ignore_index=True)

    # Xuất cả 2 bảng ra cùng 1 file Excel
    with pd.ExcelWriter(output_excel_path, engine='openpyxl') as writer:
        df_ai.to_excel(writer, sheet_name="1. Đối Soát Bản Vẽ", index=False)
        if df_gp_report is not None and not df_gp_report.empty:
            df_gp_report.to_excel(
                writer, sheet_name="2. Đối Soát BBGN", index=False)

    print("🎨 Đang trang trí (Center, Borders, tô màu Group Code & Highlight lỗi 2 Sheet)...")
    wb = load_workbook(output_excel_path)

    red_fill = PatternFill(start_color="FFC7CE",
                           end_color="FFC7CE", fill_type="solid")
    yellow_fill = PatternFill(start_color="FFFF00",
                              end_color="FFFF00", fill_type="solid")
    green_fill = PatternFill(start_color="E2EFDA",
                             end_color="E2EFDA", fill_type="solid")
    group_fills = [
        PatternFill(start_color="FCE4D6",
                    end_color="FCE4D6", fill_type="solid"),
        PatternFill(start_color="E2EFDA",
                    end_color="E2EFDA", fill_type="solid")
    ]
    bold_font = Font(bold=True)
    center_middle = Alignment(
        horizontal='center', vertical='center', wrap_text=True)
    thin_border = Border(
        left=Side(style='thin'), right=Side(style='thin'),
        top=Side(style='thin'), bottom=Side(style='thin')
    )

    # --- TRANG TRÍ SHEET 1: ĐỐI SOÁT BẢN VẼ ---
    ws1 = wb["1. Đối Soát Bản Vẽ"]
    code_counts = df_ai['SDAC Code'].astype(str).str.strip().value_counts()
    duplicated_codes = set(code_counts[code_counts > 1].index)

    code_color_map = {}
    color_toggle = 0
    for code_val in df_ai['SDAC Code'].astype(str).str.strip():
        if code_val in duplicated_codes and code_val not in code_color_map:
            code_color_map[code_val] = group_fills[color_toggle % 2]
            color_toggle += 1

    cols_to_format_float = drawing_columns + ['Khối lượng tổng']
    format_col_indices = [df_ai.columns.get_loc(
        c) + 1 for c in cols_to_format_float]
    price_col_indices = [df_ai.columns.get_loc(
        c) + 1 for c in ['Material Cost', 'Labor Cost'] if c in df_ai.columns]

    for row_idx in range(1, len(df_ai) + 2):
        row_group_fill = None
        if row_idx > 1:
            current_code = str(df_ai.iloc[row_idx - 2]['SDAC Code']).strip()
            row_group_fill = code_color_map.get(current_code, None)

        for col_idx in range(1, len(df_ai.columns) + 1):
            cell = ws1.cell(row=row_idx, column=col_idx)
            cell.alignment = center_middle
            cell.border = thin_border

            if row_idx == 1:
                cell.fill = yellow_fill
                cell.font = bold_font
                continue

            if row_group_fill is not None:
                cell.fill = row_group_fill

            if col_idx in format_col_indices and isinstance(cell.value, (int, float)):
                cell.number_format = '0.00'
            elif col_idx in price_col_indices and isinstance(cell.value, (int, float)):
                cell.number_format = '#,##0'

    for err in error_cells:
        if isinstance(err, str) and err.startswith("ROW:"):
            row_idx = int(err.split(":")[1])
            for col_idx in range(1, len(df_ai.columns) + 1):
                ws1.cell(row=row_idx, column=col_idx).fill = red_fill
        else:
            r_idx, c_idx = err
            ws1.cell(row=r_idx, column=c_idx).fill = red_fill
            note_col_idx = df_ai.columns.get_loc('Note') + 1 if 'Note' in df_ai.columns else len(df_ai.columns)
            ws1.cell(row=r_idx, column=note_col_idx).fill = red_fill

    add_report_costs(ws1, thin_border)
    # Tự động căn chỉnh độ rộng cột và chiều cao hàng (Auto-fit chuẩn layout excel2)
    auto_fit_columns_and_rows(ws1)
    if labor_details:
        detail_col = ws1.max_column + 1
        ws1.cell(1, detail_col, LABOR_DRAWING_DETAILS_COLUMN)
        ws1.column_dimensions[get_column_letter(detail_col)].hidden = True
        for row_num, detail in labor_details.items():
            # Dòng tổng chi phí đã được chèn ở trên các dòng dữ liệu.
            ws1.cell(row_num + 1, detail_col, json.dumps(detail, ensure_ascii=False))

    # --- TRANG TRÍ SHEET 2: ĐỐI SOÁT BBGN ---
    if "2. Đối Soát BBGN" in wb.sheetnames and df_gp_report is not None:
        ws2 = wb["2. Đối Soát BBGN"]
        gp_float_cols = [6, 7, 8, 9, 10]  # Các cột Khối lượng trên Sheet 2

        for row_idx in range(1, len(df_gp_report) + 2):
            is_err_row = row_idx in gp_error_rows
            for col_idx in range(1, len(df_gp_report.columns) + 1):
                cell = ws2.cell(row=row_idx, column=col_idx)
                cell.alignment = center_middle
                cell.border = thin_border

                if row_idx == 1:
                    cell.fill = yellow_fill
                    cell.font = bold_font
                    continue

                if col_idx in gp_float_cols and isinstance(cell.value, (int, float)):
                    cell.number_format = '0.00'

                # Nếu Vendor mang thiếu (KL Bản vẽ > KL Gate Pass) -> Bôi đỏ dòng cảnh báo
                if is_err_row:
                    cell.fill = red_fill
                elif col_idx == 11:
                    cell.fill = green_fill

        auto_fit_columns_and_rows(ws2)

    wb.save(output_excel_path)
    print(f"✅ Hoàn tất! Báo cáo Final (2 Sheet) lưu tại: {output_excel_path}")
    return output_excel_path


def run_reconciliation_pipeline():
    """Hàm khởi chạy toàn bộ quy trình đối soát Vòng 1 + Vòng 2."""
    vendor_excel_path = os.path.join(
        config.DIR_VENDOR_EXCEL, config.VENDOR_FILE_NAME)
    master_data_path = os.path.join(
        config.DIR_VENDOR_EXCEL, config.MASTER_DATA_FILE_NAME)
    gatepass_csv_dir = getattr(
        config, 'DIR_GATEPASS_CSV', config.DIR_CSV_EXTRACTED)

    os.makedirs(config.DIR_FINAL_REPORT, exist_ok=True)
    base_output_path = os.path.join(
        config.DIR_FINAL_REPORT, "Consolidated_Report.xlsx")
    output_excel_path = get_unique_path(base_output_path)

    try:
        # 1. Gom dữ liệu Bản vẽ (Pivot)
        df_pivot, drawing_list = aggregate_ai_data(config.DIR_CSV_EXTRACTED)

        # 2. Gom dữ liệu Gate Pass (Groupby SUM)
        dict_gatepass = aggregate_gate_pass_data(gatepass_csv_dir)

        # 3. Đọc file Excel thanh toán của Vendor
        df_vendor = load_vendor_data_dynamic(
            vendor_excel_path,
            config.VENDOR_SHEET_NAME,
            drawing_list,
            config.VENDOR_COL_CODE
        )

        # 4. Ánh xạ MapData & Định dạng chuẩn
        df_formatted = format_master_report(
            df_pivot, drawing_list, master_data_path)

        # 5. Đối soát 2 Vòng & Xuất 2 Sheet Excel
        reconcile_and_highlight(df_formatted, df_vendor,
                                output_excel_path, drawing_list, dict_gatepass)

    except Exception as e:
        print(f"\n❌ LỖI HỆ THỐNG: {e}")


if __name__ == "__main__":
    run_reconciliation_pipeline()
