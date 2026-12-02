"""Giao dien web noi bo cho huit_course_register.py.

Chi chay tren may ban, KHONG public ra internet - no doc/ghi cookies.json,
tuong duong quyen dang nhap cua ban.

Usage:
    python web/server.py
    -> mo http://127.0.0.1:8888

Chuc nang:
  - Dan cookie -> luu cookies.json
  - Dan ke hoach dang ky (CSV hoac danh sach MaLopHocPhan) -> luu
    plans/plan.csv
  - Run test  = lenh `resolve` (chi tra cuu, KHONG dang ky)
  - Register  = lenh `register` (doi dot mo, dang ky tung lop 1 lan)
  - Danh sach lop da dang ky thanh cong / chua dang ky theo ke hoach

Moi tac vu goi API cua truong deu dung lai HuitSession trong
huit_course_register.py, nen logic dang ky giong het ban dong lenh.
"""

import csv
import http.server
import io
import json
import logging
import pathlib
import re
import sys
import threading
import time
from typing import Any, Callable

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

# pylint: disable=wrong-import-position
import requests  # noqa: E402

import huit_course_register as hfr  # noqa: E402
# pylint: enable=wrong-import-position

CONFIG_PATH = REPO_ROOT / "config.json"
PLAN_PATH = REPO_ROOT / "plans" / "plan.csv"
INDEX_PATH = pathlib.Path(__file__).resolve().parent / "index.html"

HOST = "127.0.0.1"
PORT = 8888

PLAN_HEADER = ["MaLopHocPhan", "MaHocPhan", "TenMonHoc", "GiangVien"]


# ----------------------------------------------------------------------
# Config / cookie / ke hoach
# ----------------------------------------------------------------------


def load_config() -> dict[str, Any]:
    """Doc config.json; tra ve dict rong neu chua co."""
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {}


def cookie_path() -> pathlib.Path:
    """Tra ve duong dan file cookie theo config."""
    cookie_file = load_config().get("cookie_file", hfr.DEFAULT_COOKIE_FILE)
    return (REPO_ROOT / cookie_file).resolve()


def parse_cookies_text(text: str) -> list[dict[str, Any]]:
    """Parse cookie dan vao: JSON array (Cookie-Editor) hoac header string.

    Args:
        text: JSON array, hoac chuoi header 'a=1; b=2' (DevTools).

    Returns:
        Danh sach cookie dang {name, value, ...}.

    Raises:
        ValueError: Noi dung rong hoac khong doc duoc cookie nao.
    """
    text = text.strip()
    if not text:
        raise ValueError("Khung cookie đang trống.")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    if data is not None:
        if not isinstance(data, list):
            raise ValueError("JSON dán vào không phải một mảng (array).")
        return data

    items = []
    for part in text.split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name.strip():
            items.append({
                "name": name.strip(),
                "value": value.strip(),
                "domain": hfr.COOKIE_DOMAIN,
            })
    if not items:
        raise ValueError("Không đọc được cookie nào từ nội dung dán vào.")
    return items


def normalize_plan_text(text: str) -> str:
    """Chuan hoa ke hoach dan vao thanh CSV chuan (header PLAN_HEADER).

    Nhan 2 dang:
      1. Bang co header chua cot MaLopHocPhan (phan cach , ; hoac Tab - copy
         thang tu Excel cung duoc).
      2. Khong co header: lay moi ma 12 so xuat hien trong van ban.

    Args:
        text: Noi dung ke hoach nguoi dung dan vao.

    Returns:
        Noi dung CSV chuan.

    Raises:
        ValueError: Ke hoach rong hoac khong co MaLopHocPhan nao.
    """
    text = text.strip().lstrip("﻿")
    if not text:
        raise ValueError("Khung kế hoạch đang trống.")

    first_line = text.splitlines()[0]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(PLAN_HEADER)

    if "malophocphan" in first_line.lower().replace("_", "").replace(" ", ""):
        delimiter = max(["\t", ",", ";"], key=first_line.count)
        reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
        cols = {
            (name or "").strip().lower().replace("_", "").replace(" ", ""):
                name for name in reader.fieldnames or []
        }
        count = 0
        for row in reader:
            values = []
            for header in PLAN_HEADER:
                col = cols.get(header.lower())
                values.append((row.get(col) or "").strip() if col else "")
            if values[0]:
                writer.writerow(values)
                count += 1
    else:
        codes = list(dict.fromkeys(re.findall(r"(?<!\d)\d{12}(?!\d)", text)))
        for code in codes:
            writer.writerow([code] + [""] * (len(PLAN_HEADER) - 1))
        count = len(codes)

    if count == 0:
        raise ValueError(
            "Không tìm thấy MaLopHocPhan (mã 12 số) nào trong kế hoạch.")
    return out.getvalue()


def load_plan_rows() -> list[dict[str, str]]:
    """Doc ke hoach da luu.

    Raises:
        FileNotFoundError: Chua luu ke hoach.
    """
    if not PLAN_PATH.exists():
        raise FileNotFoundError(
            "Chưa có kế hoạch đăng ký - dán kế hoạch và bấm Lưu trước.")
    return hfr.load_classes_from_csv(PLAN_PATH)


def new_session() -> hfr.HuitSession:
    """Tao HuitSession moi tu config.json hien tai."""
    return hfr.HuitSession(load_config(), config_dir=REPO_ROOT)


# ----------------------------------------------------------------------
# Tac vu chay nen (Run test / Register) + log
# ----------------------------------------------------------------------


class Job:
    """Mot tac vu chay nen (test hoac register) cung log va ket qua.

    Attributes:
        kind: "test" hoac "register".
        started: Thoi diem bat dau (epoch giay).
        logs: Cac dong log da ghi.
        running: True khi tac vu chua ket thuc.
        error: Thong bao loi neu tac vu that bai.
        results: Ket qua tung lop.
        stop_event: Duoc set khi nguoi dung bam Dung.
    """

    def __init__(self, kind: str):
        self.kind = kind
        self.started = time.time()
        self.logs: list[str] = []
        self.running = True
        self.error = ""
        self.results: list[dict[str, Any]] = []
        self.stop_event = threading.Event()

    def to_dict(self, since: int = 0) -> dict[str, Any]:
        """Tra ve trang thai de gui ve trinh duyet.

        Args:
            since: Chi tra cac dong log tu chi so nay tro di.
        """
        return {
            "kind": self.kind,
            "running": self.running,
            "error": self.error,
            "results": self.results,
            "logs": self.logs[since:],
            "log_count": len(self.logs),
        }


JOB_LOCK = threading.Lock()
CURRENT_JOB: Job | None = None
# Ket qua Run test gan nhat theo MaLopHocPhan (ten mon, si so...) de bang
# "chua dang ky" co them thong tin.
RESOLVE_CACHE: dict[str, dict[str, Any]] = {}
# Ket qua Register gan nhat theo MaLopHocPhan ({ket_qua, ly_do}) de bang
# "chua dang ky" hien ly do that bai.
REGISTER_CACHE: dict[str, dict[str, Any]] = {}


class JobLogHandler(logging.Handler):
    """Chuyen log cua huit_course_register vao job dang chay."""

    def emit(self, record: logging.LogRecord) -> None:
        job = CURRENT_JOB
        if job is not None and job.running:
            job.logs.append(self.format(record))


def _install_job_log_handler() -> None:
    handler = JobLogHandler()
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S"))
    hfr.log.addHandler(handler)


def start_job(kind: str, target: Callable[[Job], None]) -> Job:
    """Chay `target` trong thread nen.

    Args:
        kind: Loai tac vu ("test" hoac "register").
        target: Ham nhan Job va thuc hien tac vu.

    Returns:
        Job vua tao.

    Raises:
        RuntimeError: Da co tac vu khac dang chay.
    """
    global CURRENT_JOB  # pylint: disable=global-statement
    with JOB_LOCK:
        if CURRENT_JOB is not None and CURRENT_JOB.running:
            raise RuntimeError(
                f"Đang chạy '{CURRENT_JOB.kind}', đợi xong hoặc bấm Dừng.")
        job = Job(kind)
        CURRENT_JOB = job

    def runner() -> None:
        try:
            target(job)
        except Exception as exc:  # pylint: disable=broad-except
            # Thread nen: moi loi phai ghi vao job de hien tren giao dien.
            job.error = str(exc)
            job.logs.append(f"[LOI] {exc}")
        finally:
            job.running = False

    threading.Thread(target=runner, daemon=True).start()
    return job


def summarize_api_item(item: dict[str, Any] | None) -> dict[str, Any]:
    """Rut gon item API thanh cac truong hien tren giao dien."""
    if not item:
        return {}
    return {
        "ten_mon": item.get("TenMonHoc") or "",
        "lop_du_kien": item.get("LopDuKien") or "",
        "si_so": item.get("SiSoDangKy"),
        "si_so_toi_da": item.get("SiSoToiDa"),
    }


def job_resolve(job: Job) -> None:
    """Tac vu Run test: tra cuu + doi chieu ke hoach, KHONG dang ky."""
    rows = load_plan_rows()
    hfr.log.info("Run test %d lớp (chỉ tra cứu, KHÔNG đăng ký)", len(rows))
    huit = new_session()
    registered = {
        c.get("MaLopHocPhan") for c in huit.get_registered_classes()
    }
    for row in rows:
        if job.stop_event.is_set():
            hfr.log.warning("Đã dừng theo yêu cầu.")
            break
        ma_lop = row["ma_lop_hoc_phan"]
        try:
            res = huit.resolve_csv_row(row)
        except requests.RequestException as exc:
            res = {
                "api_item": None,
                "sai_mon": False,
                "giang_vien_thuc": [],
                "canh_bao": [f"Lỗi mạng: {exc}"],
            }
        if res["api_item"] is None:
            status = "khong_thay"
        elif res["sai_mon"]:
            status = "sai_mon"
        elif res["canh_bao"]:
            status = "canh_bao"
        else:
            status = "ok"
        item = {
            "ma_lop": ma_lop,
            "ten_mon_csv": row["ten_mon_hoc_csv"],
            "giang_vien_csv": row["giang_vien_csv"],
            "status": status,
            "giang_vien_thuc": res["giang_vien_thuc"],
            "canh_bao": res["canh_bao"],
            "da_dang_ky": ma_lop in registered,
            **summarize_api_item(res["api_item"]),
        }
        RESOLVE_CACHE[ma_lop] = item
        job.results.append(item)
        hfr.log.info("[%s] %s", status.upper(), ma_lop)
    ok_count = sum(
        1 for r in job.results if r["status"] in ("ok", "canh_bao"))
    hfr.log.info("Xong: %d/%d lớp hợp lệ.", ok_count, len(rows))


def job_register(job: Job) -> None:
    """Tac vu Register: doi dot mo roi dang ky tung lop 1 lan."""
    rows = load_plan_rows()
    config = load_config()
    delay = config.get("delay_between_classes_sec", 6.0)
    poll = config.get("poll_interval_sec", 2.0)
    hfr.log.info(
        "Register %d lớp - idDot lấy từ config hoặc trang đăng ký", len(rows))
    huit = new_session()

    while True:
        if job.stop_event.is_set():
            hfr.log.warning("Đã dừng khi đang chờ đợt mở.")
            return
        try:
            if huit.is_dot_open():
                break
        except requests.RequestException as exc:
            hfr.log.warning("Lỗi mạng khi kiểm tra đợt: %s", exc)
        job.stop_event.wait(poll)
    hfr.log.info("Đợt đăng ký ĐÃ MỞ.")

    for ma_lop in config.get("cancel_before_register", []):
        huit.cancel_by_ma_lop(ma_lop)
        time.sleep(delay)

    def on_result(item: dict[str, str]) -> None:
        job.results.append(item)
        REGISTER_CACHE[item["ma_lop"]] = item

    huit.register_plan(
        rows,
        delay,
        stop_event=job.stop_event,
        on_result=on_result,
        jitter=config.get("delay_jitter_sec", 2.0),
    )

    ok_count = sum(
        1 for r in job.results if r["ket_qua"] in ("ok", "da_co"))
    hfr.log.info(
        "Xong: %d/%d lớp đã có trong danh sách đăng ký.", ok_count, len(rows))


def registration_status() -> dict[str, Any]:
    """So ke hoach voi danh sach da dang ky that tren server truong."""
    huit = new_session()
    registered = huit.get_registered_classes()
    by_ma = {c.get("MaLopHocPhan"): c for c in registered}

    try:
        rows = load_plan_rows()
    except (FileNotFoundError, ValueError):
        rows = []
    plan_codes = {r["ma_lop_hoc_phan"] for r in rows}

    da_dang_ky = []
    for c in registered:
        da_dang_ky.append({
            "ma_lop": c.get("MaLopHocPhan") or "",
            "ten_mon": c.get("TenMonHoc") or "",
            "lop_du_kien": c.get("LopDuKien") or "",
            "trang_thai": c.get("TrangThaiDangKy") or "",
            "hoc_phi": c.get("HocPhi"),
            "trong_ke_hoach": c.get("MaLopHocPhan") in plan_codes,
        })

    chua_dang_ky = []
    for r in rows:
        ma_lop = r["ma_lop_hoc_phan"]
        if ma_lop in by_ma:
            continue
        cached = RESOLVE_CACHE.get(ma_lop, {})
        last = REGISTER_CACHE.get(ma_lop, {})
        chua_dang_ky.append({
            "ma_lop": ma_lop,
            "ket_qua_dk": last.get("ket_qua", ""),
            "ly_do_dk": last.get("ly_do", ""),
            "ten_mon": (cached.get("ten_mon") or last.get("ten_mon")
                        or r["ten_mon_hoc_csv"]),
            "giang_vien": (", ".join(cached.get("giang_vien_thuc") or [])
                           or r["giang_vien_csv"]),
            "lop_du_kien": cached.get("lop_du_kien", ""),
            "si_so": cached.get("si_so"),
            "si_so_toi_da": cached.get("si_so_toi_da"),
            "status": cached.get("status", ""),
        })

    return {
        "id_dot": huit.id_dot,
        "da_dang_ky": da_dang_ky,
        "chua_dang_ky": chua_dang_ky,
        "tong_ke_hoach": len(rows),
    }


# ----------------------------------------------------------------------
# HTTP
# ----------------------------------------------------------------------


class Handler(http.server.BaseHTTPRequestHandler):
    """Xu ly request cua giao dien web (do_GET/do_POST la ten bat buoc)."""

    # pylint: disable-next=arguments-renamed
    def log_message(self, fmt: str, *args: Any) -> None:
        if "/api/job" not in (args[0] if args else ""):
            print("[server]", fmt % args)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b"{}"
        return json.loads(body.decode("utf-8") or "{}")

    def do_GET(self) -> None:  # pylint: disable=invalid-name
        path, _, query = self.path.partition("?")
        if path in ("/", "/index.html"):
            body = INDEX_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/state":
            cpath = cookie_path()
            cookie_count = 0
            if cpath.exists():
                try:
                    cookie_count = len(
                        json.loads(cpath.read_text(encoding="utf-8")))
                except (json.JSONDecodeError, OSError):
                    pass
            plan_text = ""
            if PLAN_PATH.exists():
                plan_text = PLAN_PATH.read_text(encoding="utf-8-sig")
            self._send_json(200, {
                "ok": True,
                "cookie_count": cookie_count,
                "cookie_saved_at": cpath.stat().st_mtime
                                   if cpath.exists() else None,
                "plan_text": plan_text,
                "id_dot_config": load_config().get("id_dot"),
            })
            return

        if path == "/api/job":
            since = 0
            match = re.search(r"since=(\d+)", query)
            if match:
                since = int(match.group(1))
            job = CURRENT_JOB
            self._send_json(
                200, {"ok": True, "job": job.to_dict(since) if job else None})
            return

        if path == "/api/status":
            try:
                self._send_json(200, {"ok": True, **registration_status()})
            except Exception as exc:  # pylint: disable=broad-except
                # Moi loi (mang, cookie, config) deu phai bao ve giao dien.
                self._send_json(400, {"ok": False, "error": str(exc)})
            return

        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:  # pylint: disable=invalid-name
        try:
            payload = self._read_json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json(
                400, {"ok": False, "error": "Body không phải JSON."})
            return

        try:
            if self.path == "/api/save-cookies":
                # "cookies_text" la ten field cua trang cu (con trong cache
                # trinh duyet).
                items = parse_cookies_text(
                    payload.get("text") or payload.get("cookies_text") or "")
                cookie_path().write_text(
                    json.dumps(items, ensure_ascii=False, indent=2),
                    encoding="utf-8")
                self._send_json(200, {"ok": True, "count": len(items)})
            elif self.path == "/api/save-plan":
                csv_text = normalize_plan_text(payload.get("text", ""))
                PLAN_PATH.parent.mkdir(exist_ok=True)
                PLAN_PATH.write_text(csv_text, encoding="utf-8")
                rows = hfr.load_classes_from_csv(PLAN_PATH)
                self._send_json(200, {
                    "ok": True,
                    "count": len(rows),
                    "plan_text": csv_text,
                })
            elif self.path == "/api/run-test":
                start_job("test", job_resolve)
                self._send_json(200, {"ok": True})
            elif self.path == "/api/register":
                start_job("register", job_register)
                self._send_json(200, {"ok": True})
            elif self.path == "/api/stop":
                job = CURRENT_JOB
                if job and job.running:
                    job.stop_event.set()
                self._send_json(200, {"ok": True})
            else:
                self.send_response(404)
                self.end_headers()
        except Exception as exc:  # pylint: disable=broad-except
            # Moi loi cua handler deu tra ve cho giao dien dang JSON.
            self._send_json(400, {"ok": False, "error": str(exc)})


class Server(http.server.ThreadingHTTPServer):
    """HTTP server da luong cho giao dien web."""

    # Mac dinh HTTPServer bat SO_REUSEADDR; tren Windows dieu do cho phep 2
    # tien trinh cung nghe 1 cong va request roi ngau nhien vao server cu.
    allow_reuse_address = sys.platform != "win32"


def main() -> None:
    """Chay web server cho den khi Ctrl+C."""
    hfr.setup_console_and_logging()
    _install_job_log_handler()
    try:
        server = Server((HOST, PORT), Handler)
    except OSError as exc:
        print(f"Không mở được cổng {PORT}: {exc}")
        print("Có thể server.py đang chạy ở cửa sổ khác, "
              "hoặc Windows đã dành riêng cổng này.")
        sys.exit(1)
    print(f"Đang chạy tại http://{HOST}:{PORT} (Ctrl+C để dừng)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
