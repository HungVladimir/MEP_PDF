import os
import re
import sys
import shutil
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from io import BytesIO
from tempfile import TemporaryFile
from threading import Event, Lock
from urllib.parse import quote, urlsplit
from pathlib import Path
from zipfile import ZipFile
from fastapi import FastAPI, UploadFile, File, Form, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel
from starlette.background import BackgroundTask
import pandas as pd

from typing import Optional
from uuid import uuid4
import config
from engine import run_mep_pipeline
from pdf_extractor import ProcessingCancelled, check_cancelled
from sql import (
    update_task_status, update_review_decision, batch_upsert_tasks,
    delete_tasks, check_keyid_exists, get_task_payment_month, cache_task_month,
    clear_task_month, get_task_input, get_task_location, get_task_report_link
)
from minio_storage import minio_storage
from detail_builder import safe_id

app = FastAPI(title="MEP Payment AI Worker Service", version="2.0")

# 1. CẤU HÌNH CORS CHO PHÉP GIAO TIẾP VỚI ONEAI VUE.JS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Skipped-Reports"]
)

# 2. KHỞI TẠO THƯ MỤC LƯU TRỮ (TỰ THÍCH ỨNG LOCAL HOẶC SERVER)
BASE_DIR = Path(__file__).resolve().parent

# Đường dẫn thư mục máy Local
COMPANY_PRIVATE_ROOT = Path(r"D:\Private_Documents\Doc\AI-Infra")

if COMPANY_PRIVATE_ROOT.exists():
    # 🏢 [MÔI TRƯỜNG LOCAL]:
    PRIVATE_EXCEL_DIR = COMPANY_PRIVATE_ROOT / "sessions"
    FINAL_REPORT_DIR = COMPANY_PRIVATE_ROOT / "FinalReport"
    PROJECT_STORAGE_DIR = BASE_DIR / "sessions"
    print("🏢 [Môi trường] Đang chạy trên Máy Local")
else:
    # 🌐 [MÔI TRƯỜNG SERVER / LINUX]:
    PRIVATE_EXCEL_DIR = BASE_DIR / "sessions"
    FINAL_REPORT_DIR = BASE_DIR / "final_reports"
    PROJECT_STORAGE_DIR = BASE_DIR / "sessions"
    print("🌐 [Môi trường] Đang chạy trên Server")

PRIVATE_EXCEL_DIR.mkdir(parents=True, exist_ok=True)
FINAL_REPORT_DIR.mkdir(parents=True, exist_ok=True)
PROJECT_STORAGE_DIR.mkdir(parents=True, exist_ok=True)


class ReviewRequest(BaseModel):
    keyid: str
    decision: str  # APPROVED hoặc REJECTED
    note: str = ""
    reviewer: str = "Engineer"
    user_id: Optional[str] = None
    roles: Optional[list] = None


class SaveRowsRequest(BaseModel):
    rows: list
    user_id: Optional[str] = None
    reviewer: Optional[str] = None
    roles: Optional[list] = None


class DeleteRowsRequest(BaseModel):
    keyids: list
    reviewer: str = "PIC"
    user_id: Optional[str] = None
    roles: Optional[list] = None


class StopAIRequest(BaseModel):
    user_id: Optional[str] = None
    roles: Optional[list] = None


class ReportBatchRequest(BaseModel):
    keyids: list[str]


class ExportTaskRow(BaseModel):
    keyid: str
    stt: int | None = None
    task_name: str = ""
    payment_month: str = ""
    pic: str = ""
    group_name: str = ""
    part_name: str = ""
    status: str = ""
    result: str = ""
    has_report: bool = False
    has_input: bool = False


class ExportTasksRequest(BaseModel):
    rows: list[ExportTaskRow]
    download_base: str


def check_user_permission(user_id: Optional[str] = None, roles: Optional[list] = None) -> dict:
    """Phân quyền Admin và User. Khi bật phân quyền, chỉ Admin được xóa hồ sơ."""
    if not getattr(config, "MEP_ENABLE_AUTH", False):
        return {
            "is_admin": True,
            "can_edit": True,
            "can_delete": True,
            "can_upload": True,
            "auth_enabled": False,
            "role": "ADMIN",
            "message": "Chế độ mở quyền (Auth Disabled)"
        }

    admin_users = [u.strip().lower() for u in getattr(config, "MEP_ADMIN_USERS", "").split(",") if u.strip()]
    admin_roles = [r.strip().upper() for r in getattr(config, "MEP_ADMIN_ROLES", "").split(",") if r.strip()]

    uid_clean = str(user_id or "").strip().lower()
    user_roles = [str(r).strip().upper() for r in (roles or []) if str(r).strip()]

    is_admin = uid_clean in admin_users or any(role in admin_roles for role in user_roles)
    can_work = bool(uid_clean) or is_admin

    role = None
    message = "Chưa xác định được tài khoản OneAI"
    if is_admin:
        role = "ADMIN"
        message = "Có quyền Quản trị viên (Admin)"
    elif can_work:
        role = "USER"
        message = "Có quyền Người dùng (User). Chỉ Admin được xóa hồ sơ."

    return {
        "is_admin": is_admin,
        "can_edit": can_work,
        "can_delete": is_admin,
        "can_upload": can_work,
        "auth_enabled": True,
        "role": role,
        "message": message,
    }


@app.get("/mep_payment/permissions")
async def get_permissions_endpoint(user_id: Optional[str] = None, roles: Optional[str] = None):
    """
    API kiểm tra và đồng bộ quyền hạn người dùng với Frontend OneAI.
    Trả về cờ is_admin, can_edit, can_delete, can_upload.
    """
    role_list = [r.strip() for r in roles.split(",")] if roles else []
    perm = check_user_permission(user_id=user_id, roles=role_list)
    return {"status": "ok", "data": perm}

# 3. TIẾN TRÌNH XỬ LÝ CHẠY NGẦM (BACKGROUND TASK) VÀ LỚP BẮT FULL LOG


class StreamLogTee:
    """Lớp chuyển hướng và đồng bộ log stdout ra cả console và mảng log / file pipeline.log."""

    def __init__(self, original_stdout, log_file_path: Path = None):
        self.original_stdout = original_stdout
        self.log_file_path = log_file_path
        self.log_lines = []
        self._buffer = ""

    def write(self, text):
        if self.original_stdout:
            self.original_stdout.write(text)
            self.original_stdout.flush()
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            stripped = line.strip()
            if stripped:
                timestamp = time.strftime("[%H:%M:%S] ")
                formatted = f"{timestamp}{stripped}"
                self.log_lines.append(formatted)
                if self.log_file_path:
                    try:
                        with open(self.log_file_path, "a", encoding="utf-8") as lf:
                            lf.write(formatted + "\n")
                    except Exception:
                        pass

    def flush(self):
        if self.original_stdout:
            self.original_stdout.flush()
        if self._buffer.strip():
            timestamp = time.strftime("[%H:%M:%S] ")
            formatted = f"{timestamp}{self._buffer.strip()}"
            self.log_lines.append(formatted)
            if self.log_file_path:
                try:
                    with open(self.log_file_path, "a", encoding="utf-8") as lf:
                        lf.write(formatted + "\n")
                except Exception:
                    pass
            self._buffer = ""


@dataclass
class RunningAIJob:
    owner: str
    stop_event: Event = field(default_factory=Event)
    publishing: bool = False
    delete_requested: bool = False


# Các job nền thuộc worker FastAPI đang phục vụ yêu cầu.
ai_jobs = {}
ai_jobs_lock = Lock()


def ai_job_is_active(keyid):
    with ai_jobs_lock:
        return keyid.strip().upper() in ai_jobs


def enqueue_ai_job(background_tasks, keyid, session_dir, excel_path, payment_month, user_id, **status_fields):
    job_key = keyid.strip().upper()
    with ai_jobs_lock:
        if job_key in ai_jobs:
            raise HTTPException(status_code=409, detail="Hồ sơ đang chạy hoặc đang dừng AI.")
        job = RunningAIJob(owner=str(user_id or "").strip().casefold())
        update_task_status(keyid=keyid, status="RUNNING", progress=5, **status_fields)
        ai_jobs[job_key] = job
        background_tasks.add_task(run_ai_task_background, keyid, session_dir, excel_path, payment_month, job)


def request_ai_stop(keyid, job, *, delete=False):
    """Được gọi khi đang giữ khóa quản lý job."""
    if job.publishing and not delete:
        raise HTTPException(status_code=409, detail="AI đang lưu kết quả. Không thể dừng ở bước này.")
    if not job.publishing and not job.stop_event.is_set():
        reason = "Đang dừng AI để xóa hồ sơ..." if delete else "Đang dừng AI..."
        update_task_status(keyid=keyid, status="RUNNING", reason=reason)
        job.stop_event.set()
    if delete:
        job.delete_requested = True


def run_ai_task_background(keyid: str, session_dir: Path, excel_path: str, payment_month: str, job: RunningAIJob):
    """
    Hàm này chạy hoàn toàn độc lập dưới nền (Background).
    Không làm đơ hay timeout giao diện người dùng trên OneAI.
    """
    job_key = keyid.strip().upper()
    report_filename = f"mep_{uuid4().hex}_Report.xlsx"
    pipeline_log_path = session_dir / "pipeline.log"
    tee = StreamLogTee(sys.stdout, pipeline_log_path)
    old_stdout = sys.stdout
    sys.stdout = tee

    try:
        check_cancelled(job.stop_event)
        if not payment_month:
            payment_month = get_task_payment_month(keyid) or time.strftime("%Y-%m")
        print(f"\n🚀 [TASK {keyid}] Bắt đầu thực thi Pipeline MEP AI...")

        # Định nghĩa callback tiến độ để ghi trực tiếp % vào Oracle DB
        def on_pipeline_progress(msg: str, progress: float):
            with ai_jobs_lock:
                check_cancelled(job.stop_event)
                try:
                    pct = int(round(progress * 100))
                    update_task_status(keyid=keyid, status="RUNNING", reason=msg[:400], progress=pct)
                except Exception as prog_err:
                    print(f"⚠️ [Progress Warning] Không thể cập nhật tiến độ: {prog_err}")

        on_pipeline_progress("AI đang bóc tách bản vẽ & đối soát...", 0.05)

        pdf_drawings = session_dir / "drawings"
        pdf_gatepass = session_dir / "gatepass"
        csv_drawings = session_dir / "csv_drawings"
        csv_gatepass = session_dir / "csv_gatepass"
        evidence_dir = session_dir / "evidence_images"
        evidence_dir.mkdir(parents=True, exist_ok=True)

        final_excel_path = run_mep_pipeline(
            pdf_drawing_dir=str(pdf_drawings),
            pdf_gatepass_dir=str(pdf_gatepass),
            vendor_excel_path=excel_path,
            master_data_path=excel_path,
            output_dir=str(FINAL_REPORT_DIR),
            csv_drawing_dir=str(csv_drawings),
            csv_gatepass_dir=str(csv_gatepass),
            skip_existing=False,
            status_callback=on_pipeline_progress,
            evidence_dir=str(evidence_dir),
            report_filename=report_filename,
            stop_event=job.stop_event,
        )

        with ai_jobs_lock:
            check_cancelled(job.stop_event)
            job.publishing = True

        file_name = Path(final_excel_path).name
        download_link = f"/mep_payment/files/{file_name}"

        # TRÍCH XUẤT VÀ LƯU CHI TIẾT ĐỐI SOÁT (JSON CACHE CHO MODAL DIALOG)
        error_count = 0
        detail_data = None
        try:
            from detail_builder import parse_excel_report_to_detail, safe_id
            import json

            tee.flush()
            detail_data = parse_excel_report_to_detail(
                Path(final_excel_path), keyid, session_dir, logs=list(tee.log_lines))

            # ĐỒNG BỘ CHUẨN XÁC: Lấy tổng số lỗi thực tế bóc tách theo từng bản vẽ thay vì đếm số dòng thô
            if detail_data and "error_count" in detail_data and detail_data["error_count"] is not None:
                error_count = int(detail_data["error_count"])
            else:
                try:
                    df_check = pd.read_excel(final_excel_path, sheet_name="1. Đối Soát Bản Vẽ")
                    if 'Note' in df_check.columns:
                        error_count = int(df_check['Note'].astype(str).str.contains('Lệch|Mã mồ côi|Chỉ có ở bản vẽ', na=False).sum())
                except Exception as e:
                    print(f"⚠️ Cảnh báo đọc lỗi fallback: {e}")

            conclusion_logs = [
                f"[KẾT LUẬN] Đã đối soát xong: Phát hiện {error_count} sai lệch chi tiết.",
                f"[BÁO CÁO] File Excel kết quả: {os.path.basename(final_excel_path)}",
                f"[LƯU TRỮ] File Excel phục vụ tải về: {file_name}"
            ]
            full_logs = list(tee.log_lines) + conclusion_logs
            if detail_data:
                detail_data["logs"] = full_logs
                json_name = f"{safe_id(keyid)}_detail.json"
                try:
                    with open(FINAL_REPORT_DIR / json_name, "w", encoding="utf-8") as jf:
                        json.dump(detail_data, jf, ensure_ascii=False, indent=2)
                except Exception:
                    pass
                try:
                    with open(session_dir / json_name, "w", encoding="utf-8") as jf:
                        json.dump(detail_data, jf, ensure_ascii=False, indent=2)
                except Exception:
                    pass
                print(f"💾 [Detail Cache] Đã lưu chi tiết đối soát: {json_name} (Tổng lỗi: {error_count})")
        except Exception as det_err:
            print(f"⚠️ [Detail Cache Warning] {det_err}")

        # ĐỒNG BỘ TOÀN BỘ KẾT QUẢ LÊN MINIO STORAGE THEO THÁNG (mep_payment/<month>/<keyid>/...)
        if minio_storage.is_available():
            try:
                # 1. Upload báo cáo Excel của hồ sơ
                if Path(final_excel_path).exists():
                    excel_obj_key = minio_storage.get_obj_key(
                        keyid, "reports", file_name, month=payment_month)
                    minio_storage.upload_file(
                        final_excel_path, excel_obj_key, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

                # 2. Upload Toàn bộ ảnh bằng chứng / thumbnail đối soát theo tháng
                search_imgs = list(evidence_dir.glob(
                    "*.*")) + list(session_dir.glob("*.png")) + list(session_dir.glob("*.jpg"))
                uploaded_count = 0
                for img_p in search_imgs:
                    if img_p.is_file() and img_p.suffix.lower() in ('.png', '.jpg', '.jpeg'):
                        img_obj_key = minio_storage.get_obj_key(
                            keyid, "images", img_p.name, month=payment_month)
                        if minio_storage.upload_file(img_p, img_obj_key):
                            uploaded_count += 1

                # 3. Upload cache chi tiết JSON lên MinIO theo tháng
                if detail_data:
                    json_bytes = json.dumps(
                        detail_data, ensure_ascii=False, indent=2).encode('utf-8')
                    detail_obj_key = minio_storage.get_obj_key(
                        keyid, "cache", "detail.json", month=payment_month)
                    minio_storage.upload_bytes(json_bytes, detail_obj_key, "application/json")

                print(
                    f"☁️ [MinIO Storage] Đã đồng bộ lên MinIO ({payment_month}/{keyid}): Báo cáo={file_name}, Ảnh={uploaded_count} files")
            except Exception as minio_sync_err:
                print(
                    f"⚠️ [MinIO Sync Warning] Lỗi đồng bộ MinIO: {minio_sync_err}")

        update_task_status(
            keyid=keyid,
            status="COMPLETED",
            error_count=error_count,
            result_link=download_link,
            reason=f"Hoàn thành đối soát 2 vòng (Phát hiện {error_count} sai lệch)",
            progress=100
        )
        print(f"🎉 [TASK {keyid}] THÀNH CÔNG -> Lưu tại {final_excel_path}")

    except Exception as e:
        with ai_jobs_lock:
            if isinstance(e, ProcessingCancelled) or job.stop_event.is_set():
                try:
                    (FINAL_REPORT_DIR / report_filename).unlink(missing_ok=True)
                except OSError as cleanup_error:
                    print(f"⚠️ Không thể dọn báo cáo đang tạo: {cleanup_error}")
                if not job.delete_requested:
                    update_task_status(keyid=keyid, status="STOPPED", reason="Đã dừng AI theo yêu cầu.")
            else:
                error_msg = f"Lỗi pipeline: {e}"
                print(f"❌ [TASK {keyid}] THẤT BẠI: {error_msg}")
                update_task_status(keyid=keyid, status="CANCEL", reason=error_msg[:900], progress=0)
    finally:
        try:
            tee.flush()
        finally:
            sys.stdout = old_stdout
            with ai_jobs_lock:
                delete_requested = job.delete_requested
                if not delete_requested:
                    ai_jobs.pop(job_key, None)
            if delete_requested:
                try:
                    delete_task_records([keyid])
                except Exception as cleanup_error:
                    print(f"⚠️ Không thể xóa hồ sơ {keyid}: {cleanup_error}")
                    if job.stop_event.is_set():
                        update_task_status(keyid=keyid, status="STOPPED",
                                           reason="Đã dừng AI. Xóa hồ sơ thất bại, vui lòng thử lại.")
                finally:
                    with ai_jobs_lock:
                        ai_jobs.pop(job_key, None)

# 4. CÁC ENDPOINT API GIAO TIẾP VỚI WEB


@app.get("/healthz")
@app.get("/mep_payment/health")
async def health_check():
    """Kiểm tra tình trạng hoạt động của Worker Service (Hỗ trợ K8s Liveness/Readiness Probe)."""
    return {"status": "ok", "service": "MEP Payment AI Worker", "timestamp": time.time()}


def valid_input_filename(filename):
    return bool(
        filename and Path(filename).suffix.lower() in (".xlsx", ".xlsm")
        and not re.search(r'[\\/:*?"<>|\x00-\x1f]', filename)
    )


@app.post("/mep_payment/upload")
async def upload_excel_task(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    KEYID: str = Form(...),
    payment_month: Optional[str] = Form(None),
    uploader_name: Optional[str] = Form(None),
    user_id: Optional[str] = Form(None)
):
    """Tiếp nhận file Excel từ OneAI Portal và kích hoạt Background Task."""
    try:
        # Kiểm tra quyền hạn upload & chạy AI
        uid = user_id or uploader_name
        perm = check_user_permission(user_id=uid)
        if not perm["can_upload"]:
            raise HTTPException(
                status_code=403,
                detail="Bạn không có quyền tải lên file và chạy AI bóc tách MEP. Vui lòng liên hệ Quản trị viên."
            )

        # Chống xung đột đồng thời (Concurrency check): Nếu task đang RUNNING thì chặn upload đè
        KEYID = KEYID.strip()
        db_month, current_status = get_task_location(KEYID)
        if current_status is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ để tải file lên.")
        if str(current_status).strip().upper() == "RUNNING" or ai_job_is_active(KEYID):
            raise HTTPException(
                status_code=409,
                detail=f"Hồ sơ [{KEYID}] đang được chạy đối soát bởi hệ thống! Vui lòng đợi hoàn tất."
            )

        if not valid_input_filename(file.filename):
            raise HTTPException(
                status_code=400, detail="Chỉ chấp nhận file Excel (.xlsx / .xlsm)")

        # Kiểm tra dung lượng file theo config
        max_bytes = config.MAX_UPLOAD_SIZE_MB * 1024 * 1024
        if file.size and file.size > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Dung lượng file ({file.size / (1024*1024):.1f}MB) vượt quá giới hạn ({config.MAX_UPLOAD_SIZE_MB}MB)!")

        upload_id = str(time.time_ns())
        input_ref = f"{upload_id}/{file.filename}"
        if len(input_ref.encode("utf-8")) > 1024:
            raise HTTPException(status_code=400, detail="Tên file Excel quá dài.")
        session_name = f"session_{safe_id(KEYID)}_{upload_id}"

        # Xác định tháng thanh toán để tổ chức thư mục MinIO
        actual_month = db_month or (payment_month or "").strip() or time.strftime("%Y-%m")

        # 1. Thư mục lưu file Excel upload
        private_session_dir = PRIVATE_EXCEL_DIR / session_name
        private_session_dir.mkdir(parents=True, exist_ok=True)
        excel_path = private_session_dir / file.filename

        with open(excel_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # Kiểm tra lại dung lượng sau khi ghi đĩa
        saved_file_size = excel_path.stat().st_size
        if saved_file_size > max_bytes:
            excel_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=413,
                detail=f"Dung lượng file ({saved_file_size / (1024*1024):.1f}MB) vượt quá giới hạn ({config.MAX_UPLOAD_SIZE_MB}MB)!")

        # 2. Thư mục Project để lưu toàn bộ ảnh evidence, PDF, CSV, pipeline.log
        project_session_dir = PROJECT_STORAGE_DIR / session_name
        project_session_dir.mkdir(parents=True, exist_ok=True)

        # 3. Nếu MinIO đang hoạt động, sao lưu thêm 1 bản Excel input lên MinIO theo tháng
        if minio_storage.is_available():
            try:
                minio_storage.upload_file(
                    excel_path, minio_storage.get_obj_key(KEYID, "inputs", input_ref, month=db_month))
            except Exception:
                pass

        enqueue_ai_job(
            background_tasks, KEYID, project_session_dir, str(excel_path), actual_month, user_id,
            reason="Đã nhận file, AI đang bóc tách ngầm...",
            pic=uploader_name,
            input_file_ref=input_ref
        )

        return {"status": "accepted", "message": "Nạp file thành công, AI đang khởi chạy."}
    except Exception as e:
        return {"status": "error", "message": str(e)}
    finally:
        await file.close()


REPORT_XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
INPUT_XLSM_TYPE = "application/vnd.ms-excel.sheet.macroEnabled.12"


@app.post("/mep_payment/export_tasks")
def export_tasks(req: ExportTasksRequest):
    base = req.download_base.rstrip("/")
    try:
        parsed = urlsplit(base)
        valid_base = (parsed.scheme in ("http", "https") and parsed.hostname
                      and parsed.username is None and parsed.password is None
                      and not parsed.query and not parsed.fragment
                      and parsed.path.endswith("/mep_payment"))
    except ValueError:
        valid_base = False
    if not valid_base or any(c.isspace() or ord(c) < 32 or c == "\\" for c in base):
        raise HTTPException(status_code=400, detail="Địa chỉ tải tài liệu không hợp lệ.")
    if not req.rows:
        raise HTTPException(status_code=400, detail="Không có hồ sơ để xuất Excel.")

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Danh sách hồ sơ"
    headers = ("STT", "Số WO", "Tên công việc", "Tháng KT", "Người phụ trách", "Group", "Part",
               "Trạng thái", "Kết quả kiểm tra", "Chi tiết báo cáo", "Tài liệu đính kèm")
    sheet.append(headers)
    for column, width in enumerate((8, 20, 46, 13, 25, 18, 25, 17, 22, 22, 22), start=1):
        sheet.column_dimensions[get_column_letter(column)].width = width
        heading = sheet.cell(1, column)
        heading.font = Font(name="Arial", bold=True, color="FFFFFF")
        heading.fill = PatternFill("solid", fgColor="24456E")
    text_font = Font(name="Arial", size=10)
    link_font = Font(name="Arial", size=10, color="0563C1", underline="single")
    alignment = Alignment(vertical="center", wrap_text=True)

    for number, row in enumerate(req.rows, start=1):
        sheet.append((row.stt if row.stt is not None else number, row.keyid,
                      row.task_name, row.payment_month, row.pic, row.group_name,
                      row.part_name, row.status, row.result))
        for cell in sheet[number + 1]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.font = text_font
            cell.alignment = alignment
        encoded_key = quote(row.keyid, safe="")
        for column, available, label, route in (
            (10, row.has_report, "Tải Báo Cáo", "reports"),
            (11, row.has_input, "Tải tài liệu gốc", "inputs"),
        ):
            if available and encoded_key:
                cell = sheet.cell(number + 1, column, label)
                cell.hyperlink = f"{base}/{route}/{encoded_key}"
                cell.font = link_font

    sheet.freeze_panes = "C2"
    sheet.auto_filter.ref = f"A1:K{sheet.max_row}"
    with BytesIO() as output:
        workbook.save(output)
        return Response(output.getvalue(), media_type=REPORT_XLSX_TYPE,
                        headers={"Content-Disposition": 'attachment; filename="Danh_sach_MEP.xlsx"'})


def find_local_input(keyid, upload_id=None, filename=None):
    prefix = f"session_{safe_id(keyid)}_"
    candidates = []
    for root in dict.fromkeys((PRIVATE_EXCEL_DIR, PROJECT_STORAGE_DIR)):
        if not root.is_dir():
            continue
        sessions = (root / f"{prefix}{upload_id}",) if upload_id else root.iterdir()
        for session in sessions:
            stamp = session.name.removeprefix(prefix)
            if stamp == session.name or not stamp.isdecimal() or not session.is_dir() or session.is_symlink():
                continue
            timestamp = int(stamp)
            # Hồ sơ cũ dùng mốc giây, còn lần upload mới phải có tham chiếu trong DB.
            if upload_id is None and timestamp >= 10**12:
                continue
            files = (session / filename,) if filename else session.iterdir()
            for path in files:
                if valid_input_filename(path.name) and path.is_file() and not path.is_symlink():
                    candidates.append((timestamp, path))
    if candidates:
        newest_stamp = max(stamp for stamp, _ in candidates)
        newest_files = dict.fromkeys(path for stamp, path in candidates if stamp == newest_stamp)
        if len(newest_files) > 1:
            raise HTTPException(status_code=409, detail="Hồ sơ có nhiều file gốc. Vui lòng tải lại file cần sử dụng.")
        return next(iter(newest_files))


def task_session_dirs(root, keyid):
    prefix = f"session_{safe_id(keyid)}_"
    if root.is_dir():
        root_path = root.resolve()
        for path in root.iterdir():
            if (path.name.startswith(prefix) and path.name[len(prefix):].isdecimal()
                    and path.is_dir() and not path.is_symlink() and path.resolve().parent == root_path):
                yield path


def parse_input_ref(input_ref):
    if not input_ref:
        return None, None
    upload_id, _, filename = input_ref.partition("/")
    if not upload_id.isdecimal() or not valid_input_filename(filename):
        raise HTTPException(status_code=404, detail="Không tìm thấy file gốc của hồ sơ.")
    return upload_id, filename


@app.get("/mep_payment/inputs/{keyid}")
def download_task_input(keyid: str):
    keyid = keyid.strip()
    task = get_task_input(keyid)
    if task is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ.")

    month, input_ref = task
    upload_id, filename = parse_input_ref(input_ref)

    path = find_local_input(keyid, upload_id, filename)
    if path is not None:
        media_type = INPUT_XLSM_TYPE if path.suffix.lower() == ".xlsm" else REPORT_XLSX_TYPE
        return FileResponse(path, filename=path.name, media_type=media_type)

    if minio_storage.is_available():
        if input_ref:
            object_key = minio_storage.get_obj_key(keyid, "inputs", input_ref, month=month)
        else:
            keys = [key for key in minio_storage.list_legacy_inputs(keyid, month or time.strftime("%Y-%m"))
                    if valid_input_filename(key.rsplit("/", 1)[-1])]
            if len(keys) > 1:
                raise HTTPException(status_code=409, detail="Hồ sơ có nhiều file gốc. Vui lòng tải lại file cần sử dụng.")
            object_key = keys[0] if keys else None
        response = minio_storage.open_object(object_key)
        if response is not None:
            filename = filename or object_key.rsplit("/", 1)[-1]
            media_type = INPUT_XLSM_TYPE if Path(filename).suffix.lower() == ".xlsm" else REPORT_XLSX_TYPE
            return StreamingResponse(
                minio_storage.stream_object(response), media_type=media_type,
                headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}"},
            )

    raise HTTPException(status_code=404, detail="Không tìm thấy file gốc của hồ sơ.")


def validate_report_filename(filename: str):
    if "/" in filename or "\\" in filename or ":" in filename or Path(filename).suffix.lower() != ".xlsx":
        raise HTTPException(
            status_code=404, detail="Chưa có file Excel báo cáo cho hồ sơ này.")


def stream_excel_report(object_key: str | None, filename: str):
    if not object_key:
        return None
    response = minio_storage.open_object(object_key)
    if response:
        return excel_stream_response(response, filename)
    return None


def excel_stream_response(response, filename):
    return StreamingResponse(
        minio_storage.stream_object(response),
        media_type=REPORT_XLSX_TYPE,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}"},
    )


def local_excel_path(filename: str):
    path = FINAL_REPORT_DIR / filename
    if path.is_file() and path.resolve().parent == FINAL_REPORT_DIR.resolve():
        return path
    raise HTTPException(
        status_code=404, detail="Không tìm thấy báo cáo Excel. Vui lòng chạy lại hồ sơ.")


def local_excel_report(filename: str):
    return FileResponse(local_excel_path(filename), filename=filename, media_type=REPORT_XLSX_TYPE)


def report_download_name(keyid: str):
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", keyid).strip(" .") or "Bao_cao"
    if stem.split(".", 1)[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10))}:
        stem = "_" + stem
    return f"{stem}.xlsx"


def resolve_excel_report(keyid: str, requested_filename: str | None = None, completed_only=False):
    link, month, unique_link = get_task_report_link(keyid, completed_only=completed_only)
    prefix = "/mep_payment/files/"
    filename = link[len(prefix):] if link and link.startswith(prefix) else ""
    validate_report_filename(filename)
    if requested_filename is not None and filename != requested_filename:
        raise HTTPException(
            status_code=404, detail="Không tìm thấy báo cáo Excel của hồ sơ này.")

    if minio_storage.is_available():
        key = minio_storage.find_task_object(
            keyid, "reports", filename, month=month)
        if key:
            response = minio_storage.open_object(key)
            if response is not None:
                return filename, response, None

    if unique_link:
        return filename, None, local_excel_path(filename)
    raise HTTPException(
        status_code=404, detail="Không tìm thấy báo cáo Excel của hồ sơ này.")


def get_excel_report(keyid: str, requested_filename: str | None = None):
    original_name, response, path = resolve_excel_report(keyid, requested_filename)
    filename = original_name if requested_filename is not None else report_download_name(keyid)
    if response is not None:
        return excel_stream_response(response, filename)
    return FileResponse(path, filename=filename, media_type=REPORT_XLSX_TYPE)


@app.post("/mep_payment/reports/batch")
def download_reports_batch(req: ReportBatchRequest):
    keyids = list(dict.fromkeys(key.strip() for key in req.keyids if key.strip()))
    if not keyids:
        raise HTTPException(status_code=400, detail="Không có hồ sơ để tải báo cáo.")

    archive = TemporaryFile(mode="w+b")
    skipped = 0
    names = set()
    try:
        with ZipFile(archive, "w") as bundle:
            for keyid in keyids:
                try:
                    _, response, path = resolve_excel_report(keyid, completed_only=True)
                except HTTPException as error:
                    if error.status_code != 404:
                        raise
                    skipped += 1
                    continue

                filename = report_download_name(keyid)
                stem = filename[:-5]
                counter = 2
                while filename.casefold() in names:
                    filename = f"{stem}_{counter}.xlsx"
                    counter += 1
                names.add(filename.casefold())

                if response is not None:
                    chunks = minio_storage.stream_object(response)
                    try:
                        with bundle.open(filename, "w") as entry:
                            for chunk in chunks:
                                entry.write(chunk)
                    finally:
                        chunks.close()
                else:
                    bundle.write(path, arcname=filename)
        if not names:
            raise HTTPException(status_code=404, detail="Không tìm thấy báo cáo Excel để tải.")
        archive.seek(0)
        return StreamingResponse(
            iter(lambda: archive.read(65536), b""), media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="Bao_cao_MEP.zip"',
                     "X-Skipped-Reports": str(skipped)},
            background=BackgroundTask(archive.close),
        )
    except BaseException:
        archive.close()
        raise


@app.get("/mep_payment/reports/{keyid}")
def download_excel_report(keyid: str):
    return get_excel_report(keyid)


@app.get("/mep_payment/files/{keyid}/{filename}")
def download_task_report_file(keyid: str, filename: str):
    validate_report_filename(filename)
    return get_excel_report(keyid, filename)


@app.get("/mep_payment/files/{filename}")
def download_report_file(filename: str):
    validate_report_filename(filename)
    if minio_storage.is_available():
        response = stream_excel_report(
            minio_storage.find_report_file(filename), filename)
        if response is not None:
            return response
    return local_excel_report(filename)


def move_local_task_files(old_keyid, new_keyid, rollback):
    def rename(source, target):
        if target.exists():
            raise FileExistsError(f"Tệp hoặc thư mục đích đã tồn tại: {target.name}")
        source.rename(target)
        rollback.callback(target.rename, source)

    old_safe = safe_id(old_keyid)
    new_safe = safe_id(new_keyid)
    if old_safe == new_safe:
        return

    old_cache = f"{old_safe}_detail.json"
    new_cache = f"{new_safe}_detail.json"
    prefix = f"session_{old_safe}_"
    for root in {PRIVATE_EXCEL_DIR, PROJECT_STORAGE_DIR}:
        for directory in root.iterdir():
            if not directory.name.startswith(prefix) or not directory.is_dir():
                continue
            suffix = directory.name[len(prefix):]
            if not suffix.isdigit():
                continue
            target = root / f"session_{new_safe}_{suffix}"
            if target == directory:
                continue
            if (directory / old_cache).is_file():
                rename(directory / old_cache, directory / new_cache)
            rename(directory, target)

    cache_path = FINAL_REPORT_DIR / old_cache
    cache_target = FINAL_REPORT_DIR / new_cache
    if cache_path != cache_target and cache_path.is_file():
        rename(cache_path, cache_target)


@app.post("/mep_payment/save_rows")
async def save_rows(req: SaveRowsRequest):
    """Tiếp nhận danh sách các dòng mới thêm hoặc chỉnh sửa từ Web để lưu vào Oracle DB."""
    if not req.rows:
        raise HTTPException(status_code=400, detail="Danh sách dòng rỗng.")

    # 0. Kiểm tra quyền hạn chỉnh sửa / lưu
    uid = req.user_id or req.reviewer
    perm = check_user_permission(user_id=uid, roles=req.roles)
    if not perm["can_edit"]:
        raise HTTPException(
            status_code=403,
            detail="Bạn không có quyền chỉnh sửa hoặc lưu dữ liệu MEP. Vui lòng liên hệ Quản trị viên."
        )

    try:
        seen_keyids = set()
        for r in req.rows:
            keyid = str(r.get("KEYID") or "").strip()
            if not keyid:
                raise HTTPException(status_code=400, detail="Vui lòng nhập số WO trước khi lưu.")
            normalized = keyid.upper()
            if normalized in seen_keyids:
                raise HTTPException(status_code=409, detail=f"Số WO '{keyid}' bị trùng trong danh sách lưu.")
            seen_keyids.add(normalized)

        for r in req.rows:
            keyid = str(r["KEYID"]).strip()
            old_keyid = None if r.get("isNew") else str(r.get("OLD_KEYID") or r.get("old_keyid") or keyid).strip()
            if old_keyid != keyid and check_keyid_exists(keyid, exclude_keyid=old_keyid):
                raise HTTPException(status_code=409, detail=f"Số WO '{keyid}' đã tồn tại trong Database.")

        print(
            f"📥 [FastAPI Worker] Nhận yêu cầu /save_rows ({len(req.rows)} dòng): {req.rows}")

        previous_objects = []
        changed_locations = []
        with ExitStack() as rollback:
            for r in req.rows:
                if r.get("isNew") or not r.get("KEYID"):
                    continue
                new_id = str(r["KEYID"]).strip()
                old_id = str(r.get("OLD_KEYID") or r.get("old_keyid") or new_id).strip()
                new_month = str(r.get("PAYMENT_MONTH") or "").strip()
                old_month, status = get_task_location(old_id)
                if old_id == new_id and (old_month or "") == new_month:
                    continue
                if status is None:
                    raise HTTPException(status_code=404, detail=f"Không tìm thấy hồ sơ {old_id} để chuyển tệp.")
                if status == "RUNNING" or ai_job_is_active(old_id):
                    raise HTTPException(status_code=409, detail=f"Hồ sơ {old_id} đang chạy AI. Vui lòng đợi xử lý xong.")

                for source, target in minio_storage.copy_task_for_move(old_id, old_month, new_id, new_month):
                    rollback.callback(minio_storage.remove_object, target)
                    previous_objects.append(source)
                if old_id != new_id:
                    move_local_task_files(old_id, new_id, rollback)
                changed_locations.append((old_id, new_id, new_month))

            count = batch_upsert_tasks(req.rows)
            rollback.pop_all()

        for old_id, new_id, new_month in changed_locations:
            clear_task_month(old_id)
            cache_task_month(new_id, new_month)
        for source in previous_objects:
            minio_storage.remove_object(source)
        return {"status": "ok", "message": f"Đã lưu thành công {count} bản ghi vào Database."}
    except HTTPException:
        raise
    except Exception as e:
        if "ORA-00001" in str(e):
            raise HTTPException(status_code=409, detail="Số WO đã tồn tại. Vui lòng kiểm tra lại danh sách hồ sơ.") from e
        print(f"❌ [FastAPI Worker Error] save_rows: {e}")
        raise HTTPException(
            status_code=500, detail=f"Lỗi khi lưu vào Database: {str(e)}")


@app.post("/mep_payment/stop/{keyid}")
def stop_ai_endpoint(keyid: str, req: StopAIRequest):
    keyid = keyid.strip()
    user = str(req.user_id or "").strip().casefold()
    permissions = check_user_permission(user_id=req.user_id, roles=req.roles)
    with ai_jobs_lock:
        job = ai_jobs.get(keyid.upper())
        if job is None:
            raise HTTPException(status_code=409, detail="Hồ sơ không có lượt AI đang chạy trên worker này.")
        if not permissions["is_admin"] and not (user and user == job.owner):
            raise HTTPException(status_code=403, detail="Chỉ người khởi chạy AI hoặc Admin được dừng hồ sơ.")
        request_ai_stop(keyid, job)
    return Response(status_code=202)


def delete_task_records(keyids):
    task_reports = {}
    for kid in dict.fromkeys(str(keyid).strip() for keyid in keyids if str(keyid).strip()):
        link, month, unique_link = get_task_report_link(kid)
        if not unique_link and not link:
            continue
        filename = link.removeprefix("/mep_payment/files/") if unique_link and link else ""
        try:
            validate_report_filename(filename)
        except HTTPException:
            filename = None
        task_reports[kid] = (month, filename)

    # 2. Xóa bản ghi trong Database Oracle
    count = delete_tasks(keyids)

    # 3. Dọn dẹp triệt để trên MinIO Storage
    if minio_storage.is_available():
        for kid, (month, filename) in task_reports.items():
            try:
                deleted_minio_count = minio_storage.remove_task_objects(kid, month=month, report_filename=filename)
                if deleted_minio_count > 0:
                    print(
                        f"🗑️ [MinIO Cleanup] Đã xóa {deleted_minio_count} objects trên MinIO cho KEYID={kid}")
            except Exception as m_del_err:
                print(f"⚠️ [MinIO Cleanup Warning] {m_del_err}")

    # 4. Dọn dẹp triệt để trên đĩa cứng cục bộ (Local Disk)
    for kid, (_, filename) in task_reports.items():
        clear_task_month(kid)
        names = [f"{safe_id(kid)}_detail.json"]
        if filename:
            names.append(filename)
        for name in names:
            try:
                (FINAL_REPORT_DIR / name).unlink(missing_ok=True)
            except OSError as exc:
                print(f"⚠️ [Disk Cleanup] Không thể dọn {name}: {exc}")

        for root in dict.fromkeys((PROJECT_STORAGE_DIR, PRIVATE_EXCEL_DIR)):
            for session in task_session_dirs(root, kid):
                try:
                    shutil.rmtree(session)
                except OSError as exc:
                    print(f"⚠️ [Disk Cleanup] Không thể dọn {session.name}: {exc}")

    return count


@app.post("/mep_payment/delete_rows")
async def delete_rows_endpoint(req: DeleteRowsRequest):
    keyids = list(dict.fromkeys(str(keyid).strip() for keyid in req.keyids if str(keyid).strip()))
    if not keyids:
        raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 dòng để xóa.")

    perm = check_user_permission(user_id=req.user_id or req.reviewer, roles=req.roles)
    if not perm["can_delete"]:
        raise HTTPException(
            status_code=403,
            detail="Bạn không có quyền xóa dữ liệu MEP. Vui lòng liên hệ Quản trị viên."
        )

    try:
        immediate, pending = [], []
        with ai_jobs_lock:
            for keyid in keyids:
                job = ai_jobs.get(keyid.upper())
                if job is None:
                    immediate.append(keyid)
                else:
                    request_ai_stop(keyid, job, delete=True)
                    pending.append(keyid)
        count = delete_task_records(immediate) if immediate else 0
        if pending:
            return JSONResponse(status_code=202, content={
                "status": "pending",
                "message": f"Đã gửi yêu cầu dừng và xóa {len(pending)} hồ sơ. Đã xóa ngay {count} hồ sơ."
            })
        return {"status": "ok", "message": f"Đã xóa thành công {count} bản ghi."}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi khi xóa trong Database: {e}")


@app.post("/mep_payment/review")
async def submit_review(req: ReviewRequest):
    """Tiếp nhận quyết định phê duyệt (Approve / Reject) từ Kỹ sư."""
    uid = req.user_id or req.reviewer
    perm = check_user_permission(user_id=uid, roles=req.roles)
    if not perm["can_edit"]:
        raise HTTPException(
            status_code=403,
            detail="Bạn không có quyền phê duyệt hồ sơ MEP. Vui lòng liên hệ Quản trị viên."
        )

    try:
        update_review_decision(req.keyid, req.decision, req.note, req.reviewer)
        return {"status": "ok", "message": f"Đã lưu quyết định: {req.decision}"}
    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Lỗi khi lưu phê duyệt: {str(e)}")


# 5. CÁC ENDPOINT: CHI TIẾT ĐỐI SOÁT, SOI ẢNH BẢN VẼ & CHẠY LẠI AI

@app.get("/mep_payment/detail/{keyid}")
async def get_task_detail(
    keyid: str,
    status: str = "COMPLETED",
    error_count: int = 0,
    reason: str = "",
    month: Optional[str] = None
):
    """
    Trả về chi tiết kết quả đối soát của task (danh sách lỗi, nhóm theo bản vẽ, ảnh bằng chứng, log).
    Đọc cache local hoặc MinIO trước, tạo lại từ báo cáo khi cache dùng cách nhóm cũ.
    """
    try:
        import json
        from detail_builder import DETAIL_GROUPING_VERSION, build_unavailable_task_detail, parse_excel_report_to_detail
        safe_key = safe_id(keyid)
        old_detail = {}

        # 1. Nếu frontend truyền month, lưu ngay vào RAM cache để phục vụ các request ảnh tiếp theo
        if month:
            cache_task_month(keyid, month)

        def _prepare_detail(detail_obj):
            if detail_obj and detail_obj.get("keyid") != keyid:
                detail_obj["keyid"] = keyid
                for image in detail_obj.get("images", []):
                    image["url"] = f"/mep_payment/image/{quote(keyid, safe='')}/{quote(image['name'], safe='')}"
            return detail_obj

        def _usable_cache(detail_obj):
            return detail_obj.get("grouping_version") == DETAIL_GROUPING_VERSION and (
                status != "COMPLETED" or {"total_codes", "matched_codes"} <= detail_obj.keys()
            )

        # 2. Ưu tiên kiểm tra nhanh file cache JSON trên Local Disk (0.5ms)
        cache_json_path = FINAL_REPORT_DIR / f"{safe_key}_detail.json"
        if cache_json_path.exists():
            try:
                with open(cache_json_path, "r", encoding="utf-8") as f:
                    cached_data = json.load(f)
                    if _usable_cache(cached_data):
                        return _prepare_detail(cached_data)
                    old_detail = cached_data
            except Exception:
                pass

        # 3. Đọc từ MinIO cache JSON (lấy month từ query param hoặc RAM cache, không kết nối DB)
        if minio_storage.is_available():
            m = month or get_task_payment_month(keyid)
            detail_key = minio_storage.find_task_object(keyid, "cache", "detail.json", month=m)
            if detail_key:
                data_bytes = minio_storage.download_bytes(detail_key)
                if data_bytes:
                    try:
                        cached_data = json.loads(data_bytes.decode('utf-8'))
                        if _usable_cache(cached_data):
                            return _prepare_detail(cached_data)
                        if not old_detail or old_detail.get("grouping_version") != DETAIL_GROUPING_VERSION:
                            old_detail = cached_data
                    except Exception as e:
                        print(f"⚠️ [MinIO Cache] Lỗi đọc JSON cache cho KEYID={keyid}: {e}")

        # Tạo lại cache từ đúng file báo cáo đang liên kết với hồ sơ.
        if status == "COMPLETED" or old_detail:
            try:
                _, report_stream, report_path = resolve_excel_report(keyid)
                session = max(task_session_dirs(PROJECT_STORAGE_DIR, keyid),
                              key=lambda path: path.stat().st_mtime, default=None)
                logs = old_detail.get("logs")
                if report_stream is None:
                    detail = parse_excel_report_to_detail(report_path, keyid, session, logs=logs)
                else:
                    with BytesIO() as workbook:
                        for chunk in minio_storage.stream_object(report_stream):
                            workbook.write(chunk)
                        workbook.seek(0)
                        detail = parse_excel_report_to_detail(workbook, keyid, session, logs=logs)
                if detail:
                    if not detail["images"] and old_detail.get("images"):
                        detail["images"] = old_detail["images"]
                        detail["keyid"] = old_detail.get("keyid")
                    detail = _prepare_detail(detail)
                    try:
                        cache_json_path.write_text(json.dumps(detail, ensure_ascii=False), encoding="utf-8")
                    except OSError as cache_error:
                        print(f"⚠️ [Detail Cache Warning] {cache_error}")
                    return detail
            except HTTPException as report_error:
                if report_error.status_code != 404:
                    raise

        if old_detail.get("grouping_version") == DETAIL_GROUPING_VERSION:
            return _prepare_detail(old_detail)
        return build_unavailable_task_detail(keyid, status, int(error_count or 0), reason)
    except Exception as e:
        print(f"❌ [FastAPI Error] get_task_detail: {e}")
        raise HTTPException(
            status_code=500, detail=f"Lỗi đọc chi tiết đối soát: {str(e)}")


@app.get("/mep_payment/image/{keyid}/{filename}")
async def get_task_image(keyid: str, filename: str, month: Optional[str] = None):
    """Phục vụ ảnh bản vẽ / ảnh bằng chứng đối soát siêu tốc (Ưu tiên SSD Local < 1ms, MinIO O(1))."""
    try:
        ext = Path(filename).suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg") or any(ch in filename for ch in "/\\:"):
            raise HTTPException(status_code=404, detail="Không tìm thấy file ảnh bản vẽ.")
        media_type = "image/png" if ext == ".png" else "image/jpeg"

        # 1. Ưu tiên kiểm tra nhanh trên Local Disk (cực nhanh, 0ms, không tốn tài nguyên mạng)
        for root in dict.fromkeys((PROJECT_STORAGE_DIR, PRIVATE_EXCEL_DIR)):
            sessions = sorted(task_session_dirs(root, keyid), key=lambda path: path.stat().st_mtime, reverse=True)
            for session in sessions:
                session_path = session.resolve()
                for sub in ("", "evidence_images", "drawings", "pages"):
                    target = session / sub / filename
                    if target.is_file() and target.resolve().is_relative_to(session_path):
                        return FileResponse(str(target), media_type=media_type)

        # 2. Nếu local không có, tải từ MinIO Storage (lấy month từ RAM cache, tuyệt đối không kết nối Oracle DB)
        if minio_storage.is_available():
            m = month or get_task_payment_month(keyid)
            img_key = minio_storage.find_task_object(keyid, "images", filename, month=m)
            if img_key:
                minio_resp = minio_storage.open_object(img_key)
                if minio_resp:
                    return StreamingResponse(
                        minio_storage.stream_object(minio_resp),
                        media_type=media_type,
                        headers={
                            "Cache-Control": "public, max-age=86400",
                            "Content-Disposition": f"inline; filename={filename}"
                        }
                    )

        raise HTTPException(
            status_code=404, detail="Không tìm thấy file ảnh bản vẽ.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi tải ảnh: {str(e)}")


@app.post("/mep_payment/rerun/{keyid}")
async def rerun_task_endpoint(
    keyid: str,
    background_tasks: BackgroundTasks,
    uploader_name: Optional[str] = None,
    user_id: Optional[str] = None,
    roles: Optional[str] = None
):
    """
    Chạy lại tác vụ AI đối soát (Rerun) cho hồ sơ đã có file Excel trong session cũ.
    Giúp xử lý lại ngay lập tức khi mạng lag hoặc AI bị timeout mà không cần upload lại.
    """
    uid = user_id or uploader_name
    role_list = [r.strip() for r in roles.split(",")] if roles else []
    perm = check_user_permission(user_id=uid, roles=role_list)
    if not perm["can_upload"]:
        raise HTTPException(
            status_code=403,
            detail="Bạn không có quyền kích hoạt chạy lại AI đối soát. Vui lòng liên hệ Quản trị viên."
        )

    try:
        keyid = keyid.strip()
        _, current_status = get_task_location(keyid)
        if str(current_status).strip().upper() == "RUNNING" or ai_job_is_active(keyid):
            raise HTTPException(
                status_code=409,
                detail=f"Hồ sơ [{keyid}] đang chạy đối soát! Vui lòng không kích hoạt chạy lại."
            )

        task = get_task_input(keyid)
        if task is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ.")
        task_month, input_ref = task
        upload_id, filename = parse_input_ref(input_ref)
        excel_path = find_local_input(keyid, upload_id, filename)

        if not excel_path:
            raise HTTPException(
                status_code=404,
                detail=f"Không tìm thấy file Excel trong thư mục session của [{keyid}]. Vui lòng upload lại file!"
            )

        print(
            f"🔄 [RERUN] Bắt đầu kích hoạt chạy lại AI cho KEYID={keyid} với file {excel_path.name}")

        # Tạo project_session_dir mới để lưu ảnh và log mới
        new_session_name = f"session_{safe_id(keyid)}_{time.time_ns()}"
        project_session_dir = PROJECT_STORAGE_DIR / new_session_name
        project_session_dir.mkdir(parents=True, exist_ok=True)

        enqueue_ai_job(
            background_tasks, keyid, project_session_dir, str(excel_path), task_month or time.strftime("%Y-%m"), user_id,
            reason="Đang chạy lại AI đối soát...",
            pic=uploader_name
        )

        return {"status": "ok", "message": f"Đã bắt đầu chạy lại tác vụ AI cho [{keyid}]."}
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ [FastAPI Error] rerun_task: {e}")
        raise HTTPException(
            status_code=500, detail=f"Lỗi kích hoạt chạy lại AI: {str(e)}")


@app.get("/mep_payment/kpi_summary")
async def kpi_summary_endpoint(payment_month: str = "ALL", keyword: str = "ALL"):
    """API trả về 5 chỉ số KPI toàn cục cố định (Tổng, Khớp 100%, Sai lệch, Đang chạy, Chờ duyệt)."""
    try:
        from sql import get_kpi_summary
        data = get_kpi_summary(payment_month, keyword)
        return {"status": "ok", "data": data}
    except Exception as e:
        print(f"❌ [FastAPI Error] kpi_summary: {e}")
        return {
            "status": "error",
            "message": str(e),
            "data": {"total": 0, "ok": 0, "err": 0, "running": 0, "waiting": 0}
        }
