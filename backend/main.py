import os
import sys
import time
import signal
import shutil
import threading
from pathlib import Path
import uvicorn

# CẤU HÌNH CỔNG VÀ HOST
HOST = os.getenv("WORKER_HOST", "0.0.0.0")
PORT = int(os.getenv("WORKER_PORT", 8000))

# Thư mục chứa dữ liệu phiên làm việc (session_*).
# Trên Kubernetes, biến này được mount từ cùng một hostPath/PersistentVolume
# mà Pod Deployment và CronJob cleaning cùng sử dụng.
STORAGE_DIR = Path(os.getenv("SESSION_STORAGE_DIR",
                             str(Path(__file__).resolve().parent / "sessions")))

# Số ngày giữ lại dữ liệu phiên làm việc trước khi CronJob xóa.
SESSION_MAX_DAYS = int(os.getenv("SESSION_MAX_DAYS", 30))


def start_api():
    """Khởi chạy máy chủ FastAPI Worker."""
    print(f"🚀 [FastAPI] Khởi động Worker tại http://{HOST}:{PORT} ...")
    uvicorn.run(
        "api:app",
        host=HOST,
        port=PORT,
        reload=False
    )


def cleanup_old_sessions(storage_dir: Path, max_days: int = 30):
    """
    Tự động dọn dẹp các thư mục phiên làm việc (session_*) cũ hơn max_days.

    Được gọi bởi Kubernetes CronJob (xem k8s/deployment.yaml) thay vì
    vòng lặp time.sleep() trong tiến trình Serving.
    """
    if not storage_dir.exists():
        print(f"ℹ️ [Cleanup] Thư mục {storage_dir} không tồn tại, bỏ qua.")
        return

    now = time.time()
    cutoff = now - (max_days * 86400)
    removed, failed = 0, 0

    print(f"🧹 [Cleanup] Quét {storage_dir} (mốc quá hạn: {max_days} ngày)")
    for item in storage_dir.glob("session_*"):
        if item.is_dir() and item.stat().st_mtime < cutoff:
            try:
                print(
                    f"🧹 [Auto Cleanup] Đang xóa thư mục phiên cũ: {item.name}")
                shutil.rmtree(item, ignore_errors=True)
                removed += 1
            except Exception as e:
                failed += 1
                print(f"⚠️ [Cleanup Warning] Không thể xóa {item.name}: {e}")

    print(
        f"✅ [Cleanup] Hoàn tất - Đã xóa: {removed} thư mục, Lỗi: {failed} thư mục")
    return removed


def run_cleanup_job():
    """
    Entrypoint cho Kubernetes CronJob: chạy dọn dẹp MỘT lần rồi thoát.
    Token hóa qua câu lệnh: python3 main.py --cleanup
    """
    print("=" * 60)
    print("🧹 MEP PAYMENT AI WORKER SERVICE - CLEANUP JOB (CRONJOB)")
    print("=" * 60)
    max_days = int(os.getenv("SESSION_MAX_DAYS", SESSION_MAX_DAYS))
    storage_dir = Path(os.getenv(
        "SESSION_STORAGE_DIR",
        str(Path(__file__).resolve().parent / "sessions")))
    cleanup_old_sessions(storage_dir, max_days=max_days)
    print("✅ [Cleanup Job] Nhiệm vụ dọn dẹp kết thúc, thoát tiến trình.")
    return 0


def run_server():
    """
    Entrypoint của Pod Serving: chạy FastAPI ở luồng nền và giữ tiến trình
    chính sống cho tới khi nhận tín hiệu dừng từ Kubernetes (SIGTERM/SIGINT).
    """
    print("=" * 60)
    print("🌟 MEP PAYMENT AI WORKER SERVICE - LAUNCHER")
    print("=" * 60)

    stop_event = threading.Event()

    def _shutdown(signum, _frame):
        print(f"🛑 [Launcher] Nhận tín hiệu {signum}, đang dừng service...")
        stop_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _shutdown)
        except (ValueError, OSError):
            # Signal handler chỉ gắn được từ luồng chính trên một số nền tảng
            pass

    # 1. Khởi động API Server ở thread riêng (daemon thread)
    api_thread = threading.Thread(target=start_api, daemon=True)
    api_thread.start()

    # 2. Luồng chính chỉ giữ tiến trình sống (không còn vòng dọn dẹp 6 tiếng).
    #    Việc dọn dẹp session_* đã được chuyển sang Kubernetes CronJob
    #    "mep-payment-cleanup" khai báo trong k8s/deployment.yaml.
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    print("✅ Service đã sẵn sàng tiếp nhận yêu cầu từ OneAI Portal...")
    print("ℹ️  Dọn dẹp session cũ đã được bàn giao cho Kubernetes CronJob.")

    try:
        while not stop_event.is_set():
            # Duy trì tiến trình, đánh thức định kỳ để xử lý tín hiệu dừng
            stop_event.wait(timeout=5)
    except KeyboardInterrupt:
        stop_event.set()

    print("👋 [Launcher] Service đã dừng.")
    return 0


if __name__ == "__main__":
    # Chế độ chạy được chọn bằng câu lệnh:
    #   python3 main.py             -> chạy FastAPI API Server (Pod Deployment)
    #   python3 main.py --cleanup   -> dọn dẹp session cũ rồi thoát (CronJob)
    if "--cleanup" in sys.argv[1:]:
        sys.exit(run_cleanup_job())
    sys.exit(run_server())
