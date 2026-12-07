import os
import io
import time
import mimetypes
from pathlib import Path
from typing import Optional, Generator, Union
from dotenv import load_dotenv, find_dotenv

# Nạp biến môi trường
load_dotenv(find_dotenv())

# 1. Thử nạp module minio_object
try:
    from minio_object import minio_object as _oneai_minio_object
except ImportError:
    _oneai_minio_object = None

try:
    from minio import Minio
    from minio.error import S3Error
except ImportError:
    Minio = None
    S3Error = Exception

MEP_PAYMENT_MINIO__PREFIX = os.getenv("MEP_PAYMENT_MINIO__PREFIX", "mep_payment")
USE_MINIO_CONFIG = os.getenv("USE_MINIO", "true").lower() in ("true", "1", "yes")


class MinioStorageManager:
    """Quản trị viên kết nối và thao tác với MinIO Object Storage."""

    def __init__(self):
        self.client = None
        self.bucket_name = (os.getenv("MEP_PAYMENT_MINIO__BUCKETNAME"))
        self.enabled = False
        self._init_connection()

    def _init_connection(self):
        """Khởi tạo kết nối tới MinIO."""
        if not USE_MINIO_CONFIG:
            print("📦 [MinIO] Cấu hình USE_MINIO=false -> Tắt MinIO, sử dụng ổ đĩa cục bộ.")
            return

        # 1. Ưu tiên sử dụng minio_object của OneAI Platform nếu chạy trên môi trường Server OneAI
        if _oneai_minio_object is not None:
            try:
                self.client = _oneai_minio_object.client
                self.bucket_name = getattr(_oneai_minio_object, "bucket_name", self.bucket_name)
                self.enabled = True
                print(f"📦 [MinIO] Đã tích hợp OneAI Platform minio_object (Bucket: {self.bucket_name})")
                return
            except Exception as e:
                print(f"⚠️ [MinIO Warning] Không thể dùng OneAI Platform minio_object: {e}")

        # 2. Khởi tạo trực tiếp từ biến môi trường trong .env
        endpoint = os.getenv("MEP_PAYMENT_MINIO__ENDPOINT")
        access_key = os.getenv("MEP_PAYMENT_MINIO__ACCESS")
        secret_key = os.getenv("MEP_PAYMENT_MINIO__SECRET")
        secure_val = os.getenv("MEP_PAYMENT_MINIO__SECURE")
        secure = secure_val.lower() in ("true", "1", "yes")

        if endpoint and access_key and secret_key and Minio:
            try:
                clean_endpoint = endpoint.replace("http://", "").replace("https://", "").strip()
                self.client = Minio(
                    clean_endpoint,
                    access_key=access_key,
                    secret_key=secret_key,
                    secure=secure
                )
                self.enabled = True
                print(f"📦 [MinIO] Đã kết nối MinIO Server ({clean_endpoint}, Bucket: {self.bucket_name})")
            except Exception as e:
                print(f"⚠️ [MinIO Warning] Không thể kết nối MinIO Server ({e}) -> Fallback sang lưu đĩa.")
                self.enabled = False
        else:
            if not Minio:
                print("ℹ️ [MinIO] Chưa cài thư viện 'minio' -> Tự động chuyển sang lưu đĩa.")
            else:
                print("ℹ️ [MinIO] Chưa cấu hình ONEAI_MINIO_ENDPOINT / MINIO_ENDPOINT trong .env -> Tự động chuyển sang lưu đĩa.")
            self.enabled = False

    def is_available(self) -> bool:
        """Kiểm tra MinIO đã sẵn sàng sử dụng hay chưa."""
        return bool(self.enabled and self.client)

    def get_obj_key(self, keyid: str, subfolder: str, filename: str, month: Optional[str] = None) -> str:
        """
        Tạo khóa object chuẩn Posix theo phân cấp tháng:
        mep_payment/[<month>/]<safe_keyid>/<subfolder>/<filename>
        Ví dụ: mep_payment/2026-11/WOR2510150002/reports/Sample_Report.zip
        """
        safe_key = str(keyid).replace('/', '_').replace('\\', '_').replace(':', '_').strip()
        sub = subfolder.strip('/') if subfolder else ''
        fname = filename.strip('/')

        parts = [MEP_PAYMENT_MINIO__PREFIX]
        if month:
            safe_month = str(month).replace('/', '_').replace('\\', '_').replace(':', '_').strip()
            if safe_month:
                parts.append(safe_month)
        parts.append(safe_key)
        if sub:
            parts.append(sub)
        parts.append(fname)
        return "/".join(parts)

    def upload_file(self, local_path: Union[str, Path], object_key: str, content_type: Optional[str] = None) -> bool:
        """Tải file từ ổ đĩa lên MinIO bằng client.put_object."""
        if not self.is_available():
            return False
        local_p = Path(local_path)
        if not local_p.exists() or not local_p.is_file():
            return False

        try:
            if not content_type:
                content_type, _ = mimetypes.guess_type(str(local_p))
            content_type = content_type or "application/octet-stream"

            file_size = local_p.stat().st_size
            with open(local_p, "rb") as f_data:
                self.client.put_object(
                    bucket_name=self.bucket_name,
                    object_name=object_key,
                    data=f_data,
                    length=file_size,
                    content_type=content_type
                )
            return True
        except Exception as exc:
            print(f"⚠️ [MinIO Put Warning] Thất bại khi upload {object_key}: {exc}")
            return False

    def upload_bytes(self, data: bytes, object_key: str, content_type: str = "application/octet-stream") -> bool:
        """Upload dữ liệu byte trực tiếp lên MinIO mà không cần ghi file tạm ra đĩa."""
        if not self.is_available():
            return False
        try:
            self.client.put_object(
                bucket_name=self.bucket_name,
                object_name=object_key,
                data=io.BytesIO(data),
                length=len(data),
                content_type=content_type
            )
            return True
        except Exception as exc:
            print(f"⚠️ [MinIO Put Warning] Thất bại khi upload bytes {object_key}: {exc}")
            return False

    def download_bytes(self, object_key: str) -> Optional[bytes]:
        """Tải toàn bộ nội dung object từ MinIO về dạng bytes."""
        if not self.is_available() or not object_key:
            return None
        try:
            resp = self.client.get_object(self.bucket_name, object_key)
            try:
                return resp.read()
            finally:
                resp.close()
                resp.release_conn()
        except Exception as exc:
            print(f"⚠️ [MinIO Get Warning] Thất bại khi tải {object_key}: {exc}")
            return None

    def open_object(self, object_key: str):
        """Mở kết nối stream đọc object từ MinIO (phục vụ StreamingResponse)."""
        if not self.is_available() or not object_key:
            return None
        try:
            return self.client.get_object(self.bucket_name, object_key)
        except Exception as exc:
            print(f"⚠️ [MinIO Open Warning] Không thể mở object {object_key}: {exc}")
            return None

    def list_legacy_inputs(self, keyid: str, month: Optional[str] = None):
        if not self.is_available():
            return []
        prefixes = dict.fromkeys(self.get_obj_key(keyid, "inputs", "", month=m) for m in (month, None))
        return [
            obj.object_name for prefix in prefixes
            for obj in self.client.list_objects(self.bucket_name, prefix=prefix, recursive=False)
            if obj.object_name.startswith(prefix) and not obj.object_name.endswith("/")
        ]

    @staticmethod
    def stream_object(response, chunk_size: int = 32 * 1024) -> Generator[bytes, None, None]:
        """Generator stream dữ liệu từng chunk từ MinIO response và tự giải phóng kết nối."""
        try:
            for chunk in response.stream(chunk_size):
                yield chunk
        finally:
            try:
                response.close()
                response.release_conn()
            except Exception:
                pass

    def remove_object(self, object_key: str) -> bool:
        """Xóa một object trên MinIO."""
        if not self.is_available() or not object_key:
            return False
        try:
            self.client.remove_object(self.bucket_name, object_key)
            return True
        except Exception as exc:
            print(f"⚠️ [MinIO Remove Warning] Thất bại khi xóa {object_key}: {exc}")
            return False

    def remove_prefix(self, prefix: str) -> int:
        """Xóa toàn bộ các object nằm trong 1 thư mục / prefix (dùng khi xóa Task KEYID)."""
        if not self.is_available() or not prefix:
            return 0
        try:
            objects_to_del = self.client.list_objects(self.bucket_name, prefix=prefix, recursive=True)
            count = 0
            for obj in objects_to_del:
                try:
                    self.client.remove_object(self.bucket_name, obj.object_name)
                    count += 1
                except Exception:
                    pass
            return count
        except Exception as exc:
            print(f"⚠️ [MinIO Remove Prefix Warning] Thất bại khi xóa prefix {prefix}: {exc}")
            return 0

    def remove_task_objects(self, keyid: str, month: Optional[str] = None) -> int:
        """
        Xóa các object nằm trong cấu trúc lưu trữ của đúng hồ sơ.
        """
        if not self.is_available() or not keyid:
            return 0

        safe_key = str(keyid).replace('/', '_').replace('\\', '_').replace(':', '_').strip()
        total_deleted = 0

        # 1. Xóa theo cấu trúc mới có month
        if month:
            safe_month = str(month).replace('/', '_').replace('\\', '_').strip()
            prefix_month = f"{MEP_PAYMENT_MINIO__PREFIX}/{safe_month}/{safe_key}/"
            total_deleted += self.remove_prefix(prefix_month)

        # 2. Xóa theo cấu trúc phẳng cũ
        prefix_flat = f"{MEP_PAYMENT_MINIO__PREFIX}/{safe_key}/"
        total_deleted += self.remove_prefix(prefix_flat)

        # 3. Quét kiểm tra toàn bộ prefix mep_payment/ để dọn sạch mọi object sót lại
        try:
            all_objs = self.client.list_objects(self.bucket_name, prefix=f"{MEP_PAYMENT_MINIO__PREFIX}/", recursive=True)
            for obj in all_objs:
                obj_name = obj.object_name
                # Xóa object nằm trong folder của task
                if f"/{safe_key}/" in obj_name:
                    try:
                        self.client.remove_object(self.bucket_name, obj_name)
                        total_deleted += 1
                    except Exception:
                        pass
                # Xóa file mồ côi trong mep_payment/reports/ có chứa mã WO
                elif obj_name.startswith(f"{MEP_PAYMENT_MINIO__PREFIX}/reports/") and safe_key in obj_name:
                    try:
                        self.client.remove_object(self.bucket_name, obj_name)
                        total_deleted += 1
                    except Exception:
                        pass
        except Exception as exc:
            print(f"⚠️ [MinIO Cleanup Warning] Quét dọn MinIO cho {safe_key}: {exc}")

        return total_deleted

    def copy_task_for_move(self, old_keyid, old_month, new_keyid, new_month):
        if not self.is_available():
            return []

        old_prefix = self.get_obj_key(old_keyid, "", "", month=old_month)
        new_prefix = self.get_obj_key(new_keyid, "", "", month=new_month)
        if old_prefix == new_prefix:
            return []

        def object_keys(prefix):
            objects = self.client.list_objects(self.bucket_name, prefix=prefix, recursive=True)
            return [obj.object_name for obj in objects
                    if obj.object_name[len(prefix):].split("/", 1)[0] in ("inputs", "reports", "images", "cache")]

        source_prefixes = [old_prefix, self.get_obj_key(old_keyid, "", "")]
        if not old_month:
            source_prefixes.append(self.get_obj_key(old_keyid, "", "", month=time.strftime("%Y-%m")))
        existing = set(object_keys(new_prefix))
        copies = {}
        for source_prefix in dict.fromkeys(source_prefixes):
            if source_prefix == new_prefix:
                continue
            for source in object_keys(source_prefix):
                target = new_prefix + source[len(source_prefix):]
                if target in existing:
                    raise FileExistsError(f"Tệp đích đã tồn tại trên MinIO: {target}")
                copies.setdefault(target, source)

        from minio.commonconfig import CopySource
        copied = []
        try:
            for target, source in copies.items():
                self.client.copy_object(self.bucket_name, target, CopySource(self.bucket_name, source))
                copied.append((source, target))
        except Exception:
            for _, target in copied:
                self.remove_object(target)
            raise
        return copied

    def find_task_object(self, keyid: str, subfolder: str, filename: str, month: Optional[str] = None) -> Optional[str]:
        """
        Tìm kiếm object key trên MinIO siêu tốc (O(1) Direct Key Lookups):
        1. Kiểm tra mep_payment/<month>/<safe_key>/<subfolder>/<filename>
        2. Kiểm tra mep_payment/<safe_key>/<subfolder>/<filename>
        3. Kiểm tra mep_payment/<tháng hiện tại>/<safe_key>/<subfolder>/<filename>
        4. Self-Healing Fallback: Quét 1 cấp thư mục tháng gần đây (nếu có di chuyển tháng mà file chưa dời)
        (Không quét đệ quy toàn bộ bucket để đảm bảo mở modal tức thì < 20ms).
        """
        if not self.is_available() or not keyid or not filename:
            return None

        # 1. Thử đường dẫn theo tháng được truyền vào
        if month:
            key_month = self.get_obj_key(keyid, subfolder, filename, month=month)
            if self.object_exists(key_month):
                return key_month

        # 2. Thử đường dẫn phẳng cũ
        key_flat = self.get_obj_key(keyid, subfolder, filename, month=None)
        if self.object_exists(key_flat):
            return key_flat

        # 3. Thử tháng hiện tại (nếu month truyền vào khác hoặc None)
        cur_month = time.strftime("%Y-%m")
        if month != cur_month:
            key_cur = self.get_obj_key(keyid, subfolder, filename, month=cur_month)
            if self.object_exists(key_cur):
                return key_cur

        # 4. Fallback tự phục hồi (Self-Healing Fallback):
        # Quét 1 cấp danh sách thư mục tháng trong mep_payment/ (cực nhanh < 10ms, không đệ quy)
        try:
            for obj in self.client.list_objects(self.bucket_name, prefix=f"{MEP_PAYMENT_MINIO__PREFIX}/", recursive=False):
                if getattr(obj, 'is_dir', False) or str(obj.object_name).endswith('/'):
                    cand_month = obj.object_name.replace(f"{MEP_PAYMENT_MINIO__PREFIX}/", "").strip("/")
                    if cand_month and cand_month not in (month, cur_month):
                        test_key = self.get_obj_key(keyid, subfolder, filename, month=cand_month)
                        if self.object_exists(test_key):
                            return test_key
        except Exception:
            pass
        return None

    def find_report_file(self, filename: str) -> Optional[str]:
        """Tìm đúng tên file Excel trong các thư mục báo cáo MinIO."""
        if not self.is_available() or Path(filename).suffix.lower() != ".xlsx":
            return None

        key = f"{MEP_PAYMENT_MINIO__PREFIX}/reports/{filename}"
        if self.object_exists(key):
            return key

        # 2. Quét tìm trong toàn bộ MinIO
        try:
            objects = self.client.list_objects(self.bucket_name, prefix=f"{MEP_PAYMENT_MINIO__PREFIX}/", recursive=True)
            for obj in objects:
                path = Path(obj.object_name)
                if path.parent.name == "reports" and path.name == filename:
                    return obj.object_name
        except Exception:
            pass

        return None

    def object_exists(self, object_key: str) -> bool:
        """Kiểm tra xem object có tồn tại trên MinIO hay không."""
        if not self.is_available() or not object_key:
            return False
        try:
            self.client.stat_object(self.bucket_name, object_key)
            return True
        except Exception:
            return False

    def get_presigned_url(self, object_key: str, expires_days: int = 1) -> Optional[str]:
        """
        Tạo URL có thời hạn để mở hoặc tải trực tiếp tệp từ MinIO.
        """
        if not self.is_available() or not object_key:
            return None
        try:
            from datetime import timedelta
            return self.client.presigned_get_object(
                bucket_name=self.bucket_name,
                object_name=object_key,
                expires=timedelta(days=expires_days),
            )
        except Exception as exc:
            print(f"⚠️ [MinIO Presigned Warning] Lỗi tạo presigned URL cho {object_key}: {exc}")
            return None


# Singleton instance dùng chung toàn bộ backend
minio_storage = MinioStorageManager()
