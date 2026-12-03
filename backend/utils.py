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


def drawing_number_key(value):
    """Dùng cùng một mã để ghép số bản vẽ trên PDF và tiêu đề Excel."""
    text = unicodedata.normalize("NFC", str(value)).strip().upper()
    text = re.sub(r"^(?:BẢN\s*VẼ|DRAWING\s*NO\.?|BV)\s*[:.\-]?\s*", "", text)
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return re.sub(r"[^\w.\-]", "", text)

