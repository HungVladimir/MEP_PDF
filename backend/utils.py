# ==========================================
# CÔNG CỤ PHỤ TRỢ (UTILS)
# ==========================================
import unicodedata
import re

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
    """Lấy số bản vẽ dạng 1, 01, Bản vẽ -1 hoặc BV01."""
    text = unicodedata.normalize("NFC", str(value)).strip()
    match = re.fullmatch(r"(?:(?:BẢN\s*VẼ|BV)\s*[:.\-]?\s*|-\s*)?([0-9]+)", text, re.IGNORECASE)
    if not match:
        return None
    number = match[1]
    return number[1:] if len(number) == 2 and number.startswith("0") else number


def drawing_number_key(value):
    """Dùng cùng một mã để ghép số bản vẽ trên PDF và tiêu đề Excel."""
    text = unicodedata.normalize("NFC", str(value)).strip().upper()
    text = re.sub(r"^(?:BẢN\s*VẼ|DRAWING\s*NO\.?|BV)\s*[:.\-]?\s*", "", text)
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    text = re.sub(r"[^\w.\-]", "", text)
    return numeric_drawing_number(text) or text

