import os
import sys
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv, find_dotenv
from oneai_sdv import oracle_conn, result_type
import oracledb

#NẠP CẤU HÌNH BIẾN MÔI TRƯỜNG TỪ .ENV
load_dotenv(find_dotenv())
load_dotenv(Path(__file__).parent / ".env")

dns_default = os.getenv("DB_DNS_DEFAULT", "MBLDB").upper().strip()
env_prefix = f"DB_{dns_default}"

user_env_key = f"{env_prefix}__USER"
pwd_env_key = f"{env_prefix}_LOCAL_AI__PASSWORD"

db_user = os.getenv(user_env_key)
db_password = os.getenv(pwd_env_key)

def get_cur():
    """Hàm lấy con trỏ kết nối Oracle tự động theo DNS."""
    return oracle_conn(
        dns=dns_default,
        user_name=db_user,
        password=db_password
    )

# ==============================================================================
# CÁC HÀM NGHIỆP VỤ THAO TÁC VỚI BẢNG LOCAL_AI.MEP_PAYMENT_ANALYSIS
# ==============================================================================

def check_keyid_exists(keyid: str) -> bool:
    """Kiểm tra xem KEYID đã tồn tại trong bảng LOCAL_AI.MEP_PAYMENT_ANALYSIS hay chưa."""
    if not keyid or not str(keyid).strip():
        return False
    try:
        sql = "SELECT COUNT(*) FROM LOCAL_AI.MEP_PAYMENT_ANALYSIS WHERE KEYID = :KEYID"
        cur = get_cur()
        cursor = cur.cursor() if hasattr(cur, 'cursor') else cur
        cursor.execute(sql, params={"KEYID": str(keyid).strip()})
        res = cursor.fetchall() if hasattr(cursor, 'fetchall') else None
        count = res[0][0] if res else 0
        if hasattr(cursor, 'close') and cursor != cur:
            try:
                cursor.close()
            except Exception:
                pass
        return count > 0
    except Exception as e:
        print(f"[Oracle DB Warning] check_keyid_exists: {e}")
        return False

# Bộ nhớ đệm RAM lưu tháng thanh toán theo KEYID để tránh gọi Oracle DB liên tục (Giảm 2-3s delay)
_TASK_MONTH_CACHE: dict = {}


def cache_task_month(keyid: str, month: Optional[str]):
    """Ghi nhớ nhanh tháng của task vào RAM để các request sau đọc tức thì trong 0ms."""
    if keyid and month:
        _TASK_MONTH_CACHE[str(keyid).strip()] = str(month).strip()


def clear_task_month(keyid: str):
    _TASK_MONTH_CACHE.pop(str(keyid).strip(), None)


def get_task_status(keyid: str) -> Optional[str]:
    """Lấy trạng thái STATUS hiện tại của task trong DB."""
    if not keyid:
        return None
    try:
        sql = "SELECT STATUS FROM LOCAL_AI.MEP_PAYMENT_ANALYSIS WHERE KEYID = :KEYID"
        cur = get_cur()
        cursor = cur.cursor() if hasattr(cur, 'cursor') else cur
        cursor.execute(sql, params={"KEYID": str(keyid).strip()})
        res = cursor.fetchall() if hasattr(cursor, 'fetchall') else None
        if hasattr(cursor, 'close') and cursor != cur:
            try:
                cursor.close()
            except Exception:
                pass
        if res and res[0] and res[0][0]:
            return str(res[0][0]).strip().upper()
        return None
    except Exception as e:
        print(f"[Oracle DB Warning] get_task_status: {e}")
        return None


def get_task_payment_month(keyid: str) -> Optional[str]:
    """Lấy PAYMENT_MONTH (Tháng thanh toán) từ RAM Cache trước, nếu chưa có mới hỏi Oracle DB."""
    if not keyid or not str(keyid).strip():
        return None
    s_kid = str(keyid).strip()

    # 1. Trả về ngay nếu đã có trong RAM (0.0001ms)
    if s_kid in _TASK_MONTH_CACHE:
        return _TASK_MONTH_CACHE[s_kid]

    try:
        sql = "SELECT PAYMENT_MONTH FROM LOCAL_AI.MEP_PAYMENT_ANALYSIS WHERE KEYID = :KEYID"
        cur = get_cur()
        cursor = cur.cursor() if hasattr(cur, 'cursor') else cur
        cursor.execute(sql, params={"KEYID": s_kid})
        res = cursor.fetchall() if hasattr(cursor, 'fetchall') else None
        if hasattr(cursor, 'close') and cursor != cur:
            try:
                cursor.close()
            except Exception:
                pass
        if res and res[0] and res[0][0]:
            val = str(res[0][0]).strip()
            _TASK_MONTH_CACHE[s_kid] = val
            return val
        return None
    except Exception as e:
        print(f"[Oracle DB Warning] get_task_payment_month: {e}")
        return None

def get_task_location(keyid: str):
    conn = get_cur()
    try:
        rows = conn.execute(
            sql="SELECT PAYMENT_MONTH, STATUS FROM LOCAL_AI.MEP_PAYMENT_ANALYSIS WHERE KEYID = :KEYID",
            params={"KEYID": keyid}, res=result_type.TUPLE,
        )
        return rows[0] if rows else (None, None)
    finally:
        conn.close()


def get_task_report_link(keyid: str, completed_only=False):
    query = """
        SELECT T.RESULT_LINK, T.PAYMENT_MONTH,
            CASE WHEN EXISTS (
                SELECT 1 FROM LOCAL_AI.MEP_PAYMENT_ANALYSIS O
                WHERE O.KEYID <> T.KEYID
                AND LOWER(O.RESULT_LINK) = LOWER(T.RESULT_LINK)
            ) THEN 0 ELSE 1 END
        FROM LOCAL_AI.MEP_PAYMENT_ANALYSIS T
        WHERE T.KEYID = :KEYID
          AND (:COMPLETED_ONLY = 0 OR T.STATUS = 'COMPLETED')
    """
    conn = get_cur()
    try:
        rows = conn.execute(
            sql=query, params={"KEYID": keyid.strip(), "COMPLETED_ONLY": int(completed_only)},
            res=result_type.TUPLE
        )
        return rows[0] if rows else (None, None, 0)
    finally:
        conn.close()


def get_task_input(keyid: str):
    conn = get_cur()
    try:
        rows = conn.execute(
            sql="SELECT PAYMENT_MONTH, INPUT_FILE_REF FROM LOCAL_AI.MEP_PAYMENT_ANALYSIS WHERE KEYID = :KEYID",
            params={"KEYID": keyid}, res=result_type.TUPLE,
        )
        return rows[0] if rows else None
    finally:
        conn.close()


def update_task_error_count(keyid: str, error_count: int):
    conn = get_cur()
    try:
        conn.execute(
            "UPDATE LOCAL_AI.MEP_PAYMENT_ANALYSIS SET ERROR_COUNT = :ERROR_COUNT WHERE KEYID = :KEYID",
            params={"ERROR_COUNT": error_count, "KEYID": keyid},
        )
        commit = getattr(conn, 'commit', None) or getattr(getattr(conn, 'connection', None), 'commit', None)
        if commit:
            commit()
    finally:
        conn.close()


def insert_task(cur, r: dict):
    """Thêm 1 dòng mới vào bảng LOCAL_AI.MEP_PAYMENT_ANALYSIS (Chỉ INSERT)."""
    sql = """
        INSERT INTO LOCAL_AI.MEP_PAYMENT_ANALYSIS
        (KEYID, TASK_NAME, PAYMENT_MONTH, PIC, PART_NAME, GROUP_NAME, STATUS, PROGRESS, ERROR_COUNT, UPLOAD_TIME)
        VALUES
        (:KEYID, :TASK_NAME, :PAYMENT_MONTH, :PIC, :PART_NAME, :GROUP_NAME, :STATUS, :PROGRESS, 0, SYSDATE)
    """
    params = {
        "KEYID": str(r.get("KEYID", "")).strip(),
        "TASK_NAME": str(r.get("TASK_NAME", "")).strip(),
        "PAYMENT_MONTH": str(r.get("PAYMENT_MONTH", "")).strip(),
        "PIC": str(r.get("PIC", "")).strip(),
        "PART_NAME": str(r.get("PART_NAME", "")).strip(),
        "GROUP_NAME": str(r.get("GROUP_NAME", "")).strip(),
        "STATUS": str(r.get("STATUS", "WAITING")).strip(),
        "PROGRESS": int(r.get("PROGRESS", 0) or 0)
    }
    cur.execute(sql, params=params)


def update_task(cur, r: dict):
    """Cập nhật thông tin các cột của dòng đã có trong DB (Hỗ trợ đổi cả KEYID nếu có OLD_KEYID)."""
    old_key = str(r.get("OLD_KEYID") or r.get("old_keyid") or r.get("KEYID", "")).strip()
    new_key = str(r.get("KEYID", "")).strip()
    sql = """
        UPDATE LOCAL_AI.MEP_PAYMENT_ANALYSIS
        SET KEYID         = :NEW_KEYID,
            TASK_NAME     = :TASK_NAME,
            PAYMENT_MONTH = :PAYMENT_MONTH,
            PIC           = :PIC,
            PART_NAME     = :PART_NAME,
            GROUP_NAME    = :GROUP_NAME
        WHERE KEYID = :OLD_KEYID
    """
    params = {
        "NEW_KEYID": new_key,
        "OLD_KEYID": old_key,
        "TASK_NAME": str(r.get("TASK_NAME", "")).strip(),
        "PAYMENT_MONTH": str(r.get("PAYMENT_MONTH", "")).strip(),
        "PIC": str(r.get("PIC", "")).strip(),
        "PART_NAME": str(r.get("PART_NAME", "")).strip(),
        "GROUP_NAME": str(r.get("GROUP_NAME", "")).strip()
    }
    cur.execute(sql, params=params)


def save_tasks(rows: list) -> int:
    """
    Hàm điều phối Lưu dữ liệu (Save):
    - Tách biệt rõ ràng:
      + Nếu dòng mới (isNew == True)  -> gọi insert_task()
      + Nếu dòng cũ sửa (isNew == False) -> gọi update_task()
    """
    if not rows:
        return 0

    cur = get_cur()
    ins_count = 0
    upd_count = 0

    try:
        for r in rows:
            if r.get("isNew"):
                insert_task(cur, r)
                ins_count += 1
            else:
                update_task(cur, r)
                upd_count += 1

        if hasattr(cur, 'commit'):
            cur.commit()
        if hasattr(cur, 'connection') and hasattr(cur.connection, 'commit'):
            try:
                cur.connection.commit()
            except Exception:
                pass

        print(
            f"[Oracle DB] Da luu thanh cong: {ins_count} dong moi (INSERT), {upd_count} dong cap nhat (UPDATE).")
        return len(rows)
    except Exception as e:
        print(f"[Oracle DB Error] save_tasks: {e}")
        raise


#  Giữ tên hàm hiện có cho luồng lưu hồ sơ.
batch_upsert_tasks = save_tasks


def delete_tasks(keyids: list) -> int:
    """Xóa các dòng được chọn khỏi bảng LOCAL_AI.MEP_PAYMENT_ANALYSIS (Chỉ DELETE)."""
    if not keyids:
        return 0

    sql = "DELETE FROM LOCAL_AI.MEP_PAYMENT_ANALYSIS WHERE KEYID = :KEYID"
    params_list = [{"KEYID": str(k).strip()} for k in keyids]
    try:
        cur = get_cur()
        for p in params_list:
            cur.execute(sql, params=p)
        if hasattr(cur, 'commit'):
            cur.commit()
        if hasattr(cur, 'connection') and hasattr(cur.connection, 'commit'):
            try:
                cur.connection.commit()
            except Exception:
                pass

        print(
            f"[Oracle DB] Da xoa {len(keyids)} dong khoi MEP_PAYMENT_ANALYSIS.")
        return len(keyids)
    except Exception as e:
        print(f"[Oracle DB Error] delete_tasks: {e}")
        raise


def update_task_status(keyid: str, status: str, error_count: int = 0, result_link: str = None, reason: str = "", progress: int = None, pic: str = None, input_file_ref: str = None):
    """Cập nhật trạng thái tiến độ vào bảng LOCAL_AI.MEP_PAYMENT_ANALYSIS (Hỗ trợ tự động cập nhật PIC/Người upload)."""
    try:
        progress_sql = "PROGRESS = :PROGRESS," if progress is not None else ""
        pic_sql = "PIC = :PIC, REVIEW_BY = :PIC," if pic else ""
        input_sql = "INPUT_FILE_REF = :INPUT_FILE_REF," if input_file_ref is not None else ""
        sql = f"""
            UPDATE LOCAL_AI.MEP_PAYMENT_ANALYSIS
            SET STATUS       = :STATUS,
                {progress_sql}
                {pic_sql}
                {input_sql}
                ERROR_COUNT  = :ERROR_COUNT,
                RESULT_LINK  = :RESULT_LINK,
                REASON       = :REASON,
                RESULT_TIME  = CASE WHEN :STATUS IN ('COMPLETED', 'CANCEL') THEN SYSDATE ELSE RESULT_TIME END,
                UPLOAD_TIME  = CASE WHEN :STATUS = 'WAITING' THEN SYSDATE ELSE UPLOAD_TIME END
            WHERE KEYID = :KEYID
        """
        params = {
            "STATUS": status,
            "ERROR_COUNT": error_count,
            "RESULT_LINK": result_link,
            "REASON": reason,
            "KEYID": str(keyid).strip()
        }
        if progress is not None:
            params["PROGRESS"] = int(progress)
        if pic:
            params["PIC"] = str(pic).strip()
        if input_file_ref is not None:
            params["INPUT_FILE_REF"] = input_file_ref
        cur = get_cur()
        cur.execute(sql, params=params)
        if hasattr(cur, 'commit'):
            cur.commit()
        if hasattr(cur, 'connection') and hasattr(cur.connection, 'commit'):
            try:
                cur.connection.commit()
            except Exception:
                pass
        if hasattr(cur, 'connection') and hasattr(cur.connection, 'commit'):
            try:
                cur.connection.commit()
            except Exception:
                pass
        print(
            f"[Oracle DB] Da cap nhat KEYID={keyid} -> STATUS={status}, PROGRESS={progress}%")
    except Exception as e:
        print(f"[Oracle DB Error] update_task_status: {e}")
        raise


def update_review_decision(keyid: str, decision: str, note: str, reviewer: str):
    """Cập nhật quyết định phê duyệt (Approve / Reject) của kỹ sư."""
    try:
        sql = """
            UPDATE LOCAL_AI.MEP_PAYMENT_ANALYSIS
            SET REVIEW_DECISION = :DECISION,
                REVIEW_NOTE     = :NOTE,
                REVIEW_BY       = :REVIEWER
            WHERE KEYID = :KEYID
        """
        params = {
            "DECISION": decision,
            "NOTE": note,
            "REVIEWER": reviewer,
            "KEYID": str(keyid).strip()
        }
        cur = get_cur()
        cur.execute(sql, params=params)
        if hasattr(cur, 'commit'):
            cur.commit()
        if hasattr(cur, 'connection') and hasattr(cur.connection, 'commit'):
            try:
                cur.connection.commit()
            except Exception:
                pass
        print(f"[Oracle DB] Da luu Review cho KEYID={keyid} -> {decision}")
    except Exception as e:
        print(f"[Oracle DB Error] update_review_decision: {e}")
        raise


def get_kpi_summary(payment_month: str = "ALL", keyword: str = "ALL") -> dict:
    """Truy vấn 5 chỉ số KPI toàn cục cố định từ bảng LOCAL_AI.MEP_PAYMENT_ANALYSIS."""
    sql = """
        SELECT
            COUNT(*) AS TOTAL,
            COUNT(CASE WHEN UPPER(TRIM(STATUS)) = 'COMPLETED' AND NVL(ERROR_COUNT, 0) = 0 THEN 1 END) AS OK_COUNT,
            COUNT(CASE WHEN UPPER(TRIM(STATUS)) = 'COMPLETED' AND NVL(ERROR_COUNT, 0) > 0 THEN 1 END) AS ERR_COUNT,
            COUNT(CASE WHEN UPPER(TRIM(STATUS)) = 'RUNNING' THEN 1 END) AS RUNNING_COUNT,
            COUNT(CASE WHEN UPPER(TRIM(STATUS)) = 'WAITING' OR STATUS IS NULL THEN 1 END) AS WAITING_COUNT
        FROM LOCAL_AI.MEP_PAYMENT_ANALYSIS
        WHERE 1 = 1
        AND (:PAYMENT_MONTH = 'ALL' OR PAYMENT_MONTH = :PAYMENT_MONTH)
        AND (
            :KEYID = 'ALL'
            OR UPPER(KEYID) LIKE '%' || UPPER(:KEYID) || '%'
            OR UPPER(TASK_NAME) LIKE '%' || UPPER(:KEYID) || '%'
            OR UPPER(PIC) LIKE '%' || UPPER(:KEYID) || '%'
            OR UPPER(PART_NAME) LIKE '%' || UPPER(:KEYID) || '%'
            OR UPPER(GROUP_NAME) LIKE '%' || UPPER(:KEYID) || '%'
        )
    """
    params = {
        "PAYMENT_MONTH": str(payment_month or "ALL").strip(),
        "KEYID": str(keyword or "ALL").strip()
    }
    try:
        cur = get_cur()
        if result_type and hasattr(result_type, 'DATAFRAME'):
            try:
                df = cur.execute(sql=sql, params=params,res=result_type.DATAFRAME)
                if df is not None and not df.empty:
                    r = df.iloc[0]
                    return {
                        "total": int(r.get("TOTAL", 0)),
                        "ok": int(r.get("OK_COUNT", 0)),
                        "err": int(r.get("ERR_COUNT", 0)),
                        "running": int(r.get("RUNNING_COUNT", 0)),
                        "waiting": int(r.get("WAITING_COUNT", 0))
                    }
            except Exception:
                pass

        if hasattr(cur, 'cursor'):
            c = cur.cursor()
            c.execute(sql, params)
            r = c.fetchone()
            c.close()
            if r:
                return {
                    "total": int(r[0] or 0),
                    "ok": int(r[1] or 0),
                    "err": int(r[2] or 0),
                    "running": int(r[3] or 0),
                    "waiting": int(r[4] or 0)
                }

        res = cur.execute(sql, params=params)
        if hasattr(res, 'fetchone'):
            r = res.fetchone()
            if r:
                return {
                    "total": int(r[0] or 0),
                    "ok": int(r[1] or 0),
                    "err": int(r[2] or 0),
                    "running": int(r[3] or 0),
                    "waiting": int(r[4] or 0)
                }
    except Exception as e:
        print(f"[Oracle DB Warning] get_kpi_summary error: {e}")

    return {"total": 0, "ok": 0, "err": 0, "running": 0, "waiting": 0}
