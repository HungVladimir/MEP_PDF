# ==========================================
# CÔNG CỤ PHỤ TRỢ (UTILS)
# ==========================================
import unicodedata
import re

LABOR_DRAWING_DETAILS_COLUMN = "_MEP_LABOR_DRAWING_DETAILS"


def format_labor_drawing(drawing, pdf_qty, vendor_qty):
    delta = round(pdf_qty - vendor_qty, 2)
    if not delta:
        return f"BV {drawing} lệch PT"
    difference = "thiếu" if delta > 0 else "thừa"
    return f"BV {drawing} {difference} {abs(delta):g}"


def clean_vietnamese_filename(text):
    """
    Xóa dấu tiếng Việt, thay khoảng trắng bằng dấu gạch dưới,
    xóa các ký tự cấm của Windows file system để tránh crash OpenCV/OS.
    """
    if not text:
        return "Unknown"
    # 1. Bỏ dấu Tiếng Việt
    text = unicodedata.normalize('NFKD', str(text)).encode('ASCII', 'ignore').decode('utf-8')
    # 2. Xóa các ký tự cấm của Windows file system
    text = re.sub(r'[\\/*?:"<>|]', "", text)
    # 3. Thay khoảng trắng bằng gạch dưới
    text = text.replace(" ", "_").strip("_")
    return text


def numeric_drawing_number(value):
    """Chuẩn hóa 1, 01, Bản vẽ 1, Bản vẽ 01, Bản vẽ -1, BV1, BV01 và BV 01 thành 1.

    Tiền tố được nhận diện không phân biệt hoa thường. Mã như 0105 được giữ nguyên.
    """
    text = unicodedata.normalize("NFC", str(value)).strip()
    match = re.fullmatch(r"(?:(?:BẢN\s*VẼ|BV)\s*[:.\-]?\s*|-\s*)?([0-9]+)", text, re.IGNORECASE)
    if not match:
        return None
    number = match[1]
    return number[1:] if len(number) == 2 and number.startswith("0") else number


def drawing_number_key(value):
    """Dùng cùng một mã để ghép số bản vẽ trên PDF và tiêu đề Excel."""
    text = unicodedata.normalize("NFC", str(value)).strip().upper()
    text = re.sub(r"^(?:BẢN\s*VẼ|DRAWING(?:\s*NO\.?)?|DRAW|BV)\s*[:.\-]?\s*", "", text)
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    dw_number = re.fullmatch(r"DW\s*([0-9]+)", text)
    if dw_number:
        text = dw_number[1]
    text = re.sub(r"[^\w.\-]", "", text)
    return numeric_drawing_number(text) or text

