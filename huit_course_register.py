"""Tool dang ky nhanh hoc phan - dkhp.huit.edu.vn.

Input: 1 file CSV co cot MaLopHocPhan (tuy chon MaHocPhan, TenMonHoc,
GiangVien de doi chieu). Script tu tra IdLopHocPhanString qua API roi dang ky.
Moi lop chi gui dang ky 1 lan - lop day thi bo qua, khong gui lai.

Tool KHONG tu dang nhap, KHONG giai captcha: tu dang nhap tren trinh duyet,
export cookie (Cookie-Editor) dan vao cookies.json.

Usage:
    python huit_course_register.py config.json resolve plans/classes.csv
    python huit_course_register.py config.json register plans/classes.csv
    python huit_course_register.py config.json list
    python huit_course_register.py config.json cancel <IDDangKyHocPhan>

Cach dung: xem README.md.
"""

import argparse
import csv
import json
import logging
import pathlib
import random
import re
import sys
import threading
import time
from typing import Any, Callable

import requests

log = logging.getLogger("huit")

BASE_URL = "https://dkhp.huit.edu.vn"
COOKIE_DOMAIN = "dkhp.huit.edu.vn"
DEFAULT_COOKIE_FILE = "cookies.json"

REGISTER_PAGE = "/DangKyHocPhan"
REGISTER_ENDPOINT = "/DangKyHocPhan/DangKyHocPhan"
CANCEL_ENDPOINT = "/DangKyHocPhan/HuyDangKyHocPhan"
CHECK_DOT_ENDPOINT = "/DangKyHocPhan/CheckDotChoPhepDangKy"
REGISTERED_LIST_ENDPOINT = "/DangKyHocPhan/GetDanhSachLopHocPhanDaDangKy"
CLASS_LIST_ENDPOINT = "/DangKyHocPhan/GetDanhSachLopHocPhan"
CLASS_DETAIL_ENDPOINT = "/DangKyHocPhan/GetChiTietLopHocPhan"
# Trang web goi endpoint nay ngay truoc DangKyHocPhan; tool goi theo cho giong.
CHECK_LOCATION_ENDPOINT = "/DangKyHocPhan/CheckKhacDiaDiemPhongBuoiHoc"

# Dot dang ky hien tai la <option selected> trong <select id="ddk"> cua trang
# /DangKyHocPhan (JS cua trang da bi obfuscate, khong do tu JS duoc).
ID_DOT_RE = re.compile(
    r'id=["\']ddk["\'].*?<option[^>]*\bselected\b[^>]*value=["\'](\d+)["\']',
    re.IGNORECASE | re.DOTALL,
)

# Hoc vi/hoc ham truoc ten giang vien (API co, DATA_2.xls thuong khong co).
HOC_VI_PREFIX_RE = re.compile(
    r"^(?:(?:GVCC|GVC|PGS|GS|ThS|Th\.?\s*S|TS|KS|CN|BS|DS|NCS)"
    r"(?=[.\s]|$)\.?\s*)+",
    re.IGNORECASE,
)

# Header chep tu request that cua Chrome tren trang dang ky. Co the doi
# User-Agent bang key "user_agent" trong config.json.
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
FORM_CONTENT_TYPE = "application/x-www-form-urlencoded; charset=UTF-8"


class SessionExpired(RuntimeError):
    """Cookie het han: server chuyen ve trang dang nhap."""


def setup_console_and_logging() -> None:
    """Cau hinh stdout/stderr utf-8 va logging mac dinh cua tool.

    Console Windows (cp1252) khong in duoc tieng Viet -> chuyen ca stdout lan
    stderr (logging ghi ra stderr) sang utf-8. Goi tu main() cua moi chuong
    trinh, KHONG goi luc import.
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )


def browser_headers(user_agent: str) -> dict[str, str]:
    """Tao bo header giong het request cua trinh duyet.

    Args:
        user_agent: Chuoi User-Agent cua trinh duyet da lay cookie.

    Returns:
        Dict header; co them client hints (sec-ch-ua*) neu la Chrome/Edge.
    """
    headers = {
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/DangKyHocPhan",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "User-Agent": user_agent,
        "X-Requested-With": "XMLHttpRequest",
    }
    match = re.search(r"Chrome/(\d+)", user_agent)
    if match:  # Client hints chi Chrome/Edge gui; phai khop phien ban voi UA.
        version = match.group(1)
        headers.update({
            "sec-ch-ua": (
                f'"Chromium";v="{version}", "Not.A/Brand";v="24", '
                f'"Google Chrome";v="{version}"'
            ),
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
        })
    return headers


# ----------------------------------------------------------------------
# Tien ich
# ----------------------------------------------------------------------


def load_classes_from_csv(path: pathlib.Path) -> list[dict[str, str]]:
    """Doc CSV lop muon dang ky.

    Bat buoc cot MaLopHocPhan; MaHocPhan, TenMonHoc, GiangVien la tuy chon.
    Ten cot khong phan biet hoa/thuong.

    Args:
        path: Duong dan file CSV.

    Returns:
        Danh sach dong, moi dong co cac key ma_lop_hoc_phan, ma_hoc_phan_csv,
        ten_mon_hoc_csv, giang_vien_csv.

    Raises:
        FileNotFoundError: File khong ton tai.
        ValueError: CSV rong, thieu cot MaLopHocPhan hoac khong co dong hop le.
    """
    if not path.exists():
        raise FileNotFoundError(f"Khong tim thay file CSV: {path}")

    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError(
                f"File CSV rong hoac khong doc duoc header: {path}")

        cols = {
            name.strip().lower().replace("_", ""): name
            for name in reader.fieldnames
        }
        ma_lop_key = cols.get("malophocphan")
        if not ma_lop_key:
            raise ValueError(
                "CSV thieu cot 'MaLopHocPhan'. "
                f"Cac cot tim thay: {reader.fieldnames}")

        def cell(row: dict[str, str], key: str) -> str:
            col = cols.get(key)
            return (row.get(col) or "").strip() if col else ""

        rows = []
        for i, row in enumerate(reader, start=2):  # dong 1 la header
            ma_lop = (row.get(ma_lop_key) or "").strip()
            if not ma_lop:
                log.warning("CSV dong %d: bo qua vi thieu MaLopHocPhan", i)
                continue
            rows.append({
                "ma_lop_hoc_phan": ma_lop,
                "ma_hoc_phan_csv": cell(row, "mahocphan"),
                "ten_mon_hoc_csv": cell(row, "tenmonhoc"),
                "giang_vien_csv": cell(row, "giangvien"),
            })

    if not rows:
        raise ValueError(f"CSV khong co dong du lieu hop le: {path}")
    return rows


def derive_query_params(
    ma_lop_hoc_phan: str, ma_hoc_phan_hint: str = ""
) -> tuple[str, str]:
    """Tinh tham so cho GetDanhSachLopHocPhan.

    Uu tien cot MaHocPhan (10 so) trong CSV. Neu khong co, lay 10 so dau cua
    MaLopHocPhan (da kiem chung tren 6208 dong DATA.xls).

    Args:
        ma_lop_hoc_phan: Ma lop hoc phan.
        ma_hoc_phan_hint: Ma hoc phan 10 so tu CSV (co the rong).

    Returns:
        Tuple (maMonHoc, dsHocPhanDuocHoc); maMonHoc la dsHocPhanDuocHoc bo
        4 so dau.

    Raises:
        ValueError: Ma khong du 10 so.
    """
    if ma_hoc_phan_hint:
        ds_hoc_phan = re.sub(r"\D", "", ma_hoc_phan_hint)
        if len(ds_hoc_phan) != 10:
            raise ValueError(
                f"MaHocPhan={ma_hoc_phan_hint!r} khong dung 10 so - "
                "kiem tra lai CSV.")
    else:
        ma_lop_digits = re.sub(r"\D", "", ma_lop_hoc_phan)
        if len(ma_lop_digits) < 10:
            raise ValueError(
                f"MaLopHocPhan={ma_lop_hoc_phan!r} khong du 10 so de suy ra "
                "dsHocPhanDuocHoc - kiem tra lai, hoac dien them cot "
                "'MaHocPhan' trong CSV.")
        ds_hoc_phan = ma_lop_digits[:10]
    return ds_hoc_phan[4:], ds_hoc_phan


def strip_hoc_vi(ten_giang_vien: str) -> str:
    """Bo hoc vi/hoc ham: 'PGS. TS Nguyen Van A' -> 'Nguyen Van A'."""
    return HOC_VI_PREFIX_RE.sub("", ten_giang_vien.strip()).strip()


def ten_mon_khop(row: dict[str, str], api_item: dict[str, Any]) -> bool:
    """Kiem tra TenMonHoc trong CSV co khop ten that tu API khong.

    Args:
        row: Dong CSV (tu load_classes_from_csv).
        api_item: Item lop tu API.

    Returns:
        False neu CSV co ghi TenMonHoc ma khong khop; True neu khop hoac CSV
        khong ghi ten mon.
    """
    ten_csv = row.get("ten_mon_hoc_csv", "").strip().lower()
    ten_api = (api_item.get("TenMonHoc") or "").strip().lower()
    return not ten_csv or ten_csv in ten_api


# ----------------------------------------------------------------------
# Session
# ----------------------------------------------------------------------


class HuitSession:
    """Phien lam viec voi dkhp.huit.edu.vn bang cookie da dang nhap.

    Attributes:
        config: Noi dung config.json.
        session: requests.Session da nap cookie va header trinh duyet.
        verification_token: __RequestVerificationToken (co the rong).
        id_dot: idDot cua dot dang ky hien tai.
    """

    def __init__(self, config: dict[str, Any], config_dir: pathlib.Path):
        """Nap cookie va xac dinh dot dang ky.

        Args:
            config: Noi dung config.json.
            config_dir: Thu muc chua config.json (cookie_file tinh theo day).

        Raises:
            FileNotFoundError: Khong co file cookie.
            SessionExpired: Cookie het han (khi tu phat hien idDot).
        """
        self.config = config
        self.session = requests.Session()
        self.session.headers.update(
            browser_headers(config.get("user_agent") or DEFAULT_USER_AGENT))

        cookie_file = config.get("cookie_file", DEFAULT_COOKIE_FILE)
        cookie_path = (config_dir / cookie_file).resolve()
        if not cookie_path.exists():
            raise FileNotFoundError(
                f"Khong tim thay file cookie: {cookie_path}. Dan mang cookie "
                f"JSON vao file '{cookie_file}' cung thu muc voi config.")
        for item in json.loads(cookie_path.read_text(encoding="utf-8")):
            if item.get("name") is not None and item.get("value") is not None:
                self.session.cookies.set(
                    item["name"],
                    item["value"],
                    domain=item.get("domain") or COOKIE_DOMAIN,
                    path=item.get("path") or "/",
                )
        log.info("Da nap cookie tu %s", cookie_path)

        self.verification_token = config.get("request_verification_token", "")
        self.id_dot = config.get("id_dot") or self._detect_id_dot()

    # ------------------------------------------------------------------
    # Ha tang chung
    # ------------------------------------------------------------------

    @staticmethod
    def _ensure_logged_in(resp: requests.Response) -> None:
        if "Account/Login" in resp.url:
            raise SessionExpired(
                "Bi chuyen ve trang dang nhap - cookie da het han. "
                "Dang nhap lai va cap nhat cookies.json.")

    def _detect_id_dot(self) -> int:
        resp = self.session.get(f"{BASE_URL}{REGISTER_PAGE}", timeout=10.0)
        resp.raise_for_status()
        self._ensure_logged_in(resp)

        if 'id="ddk"' not in resp.text:
            raise SessionExpired(
                "Trang /DangKyHocPhan khong co o chon dot dang ky - "
                "co the cookie da het han.")
        match = ID_DOT_RE.search(resp.text)
        if not match:
            raise RuntimeError(
                "Khong tim thay dot dang ky dang chon trong trang "
                '/DangKyHocPhan. Them "id_dot": <gia_tri> vao config.json.')
        id_dot = int(match.group(1))
        log.info("Tu dong phat hien idDot = %s", id_dot)
        return id_dot

    def _post(self, path: str, data: dict[str, Any],
              timeout: float = 10.0) -> Any:
        """POST form toi endpoint cua truong.

        Args:
            path: Duong dan endpoint (ghep voi BASE_URL).
            data: Form data.
            timeout: Timeout giay.

        Returns:
            JSON da parse; neu response khong phai JSON thi tra ve nguyen
            chuoi text.

        Raises:
            requests.RequestException: Loi mang hoac HTTP status loi.
            SessionExpired: Bi chuyen ve trang dang nhap.
        """
        data = dict(data)
        if self.verification_token:
            data["__RequestVerificationToken"] = self.verification_token
        resp = self.session.post(
            f"{BASE_URL}{path}",
            data=data,
            timeout=timeout,
            headers={"Content-Type": FORM_CONTENT_TYPE},
        )
        resp.raise_for_status()
        self._ensure_logged_in(resp)
        try:
            return resp.json()
        except ValueError:
            return resp.text

    def _post_action(self, path: str, data: dict[str, Any],
                     label: str) -> tuple[bool | None, str]:
        """Goi endpoint hanh dong (dang ky/huy) va ghi log ket qua.

        Args:
            path: Duong dan endpoint.
            data: Form data.
            label: Nhan hien thi trong log.

        Returns:
            Tuple (check, message); check la None neu response khong dung
            dang {"check": bool, "message": str}.
        """
        body = self._post(path, data)
        if isinstance(body, dict) and "check" in body:
            check, message = bool(body["check"]), body.get("message", "")
            if check:
                log.info("[%s] THANH CONG. message=%r", label, message)
            else:
                log.warning("[%s] THAT BAI. message=%r", label, message)
            return check, message
        log.warning("[%s] Response khong ro dang: %r", label, body)
        return None, str(body)

    # ------------------------------------------------------------------
    # Dot dang ky
    # ------------------------------------------------------------------

    def is_dot_open(self) -> bool:
        """Cho biet dot dang ky co dang mo khong.

        CheckDotChoPhepDangKy tra ve "" khi dot DANG MO, hoac chuoi thong bao
        khi chua mo / da dong.
        """
        body = self._post(CHECK_DOT_ENDPOINT, {"idDot": self.id_dot})
        log.info("CheckDotChoPhepDangKy -> %r (open=%s)", body, not body)
        return not body

    def wait_until_open(self, poll_interval: float) -> None:
        """Cho (polling) den khi dot dang ky mo."""
        while not self.is_dot_open():
            time.sleep(poll_interval)
        log.info("Dot dang ky DA MO. Bat dau dang ky.")

    # ------------------------------------------------------------------
    # Tra cuu
    # ------------------------------------------------------------------

    def get_registered_classes(self) -> list[dict[str, Any]]:
        """Tra ve danh sach lop da dang ky trong dot hien tai."""
        data = self._post(REGISTERED_LIST_ENDPOINT, {"idDot": self.id_dot})
        if not isinstance(data, list):
            log.warning(
                "GetDanhSachLopHocPhanDaDangKy: response khong dung dang: %r",
                data)
            return []
        return data

    def print_registered_classes(self) -> None:
        """In danh sach lop da dang ky ra stdout."""
        classes = self.get_registered_classes()
        if not classes:
            print("(Chua dang ky lop nao trong dot nay)")
            return
        print(f"Da dang ky {len(classes)} lop:")
        for c in classes:
            print(f"  - IDDangKyHocPhan={c.get('IDDangKyHocPhan')} "
                  f"MaLopHocPhan={c.get('MaLopHocPhan')!r} "
                  f"TenMonHoc={c.get('TenMonHoc')!r} "
                  f"LopDuKien={c.get('LopDuKien')!r} "
                  f"TrangThaiDangKy={c.get('TrangThaiDangKy')!r} "
                  f"HocPhi={c.get('HocPhi')}")

    def resolve_ma_lop(
        self, ma_lop_hoc_phan: str, ma_hoc_phan_hint: str = ""
    ) -> dict[str, Any] | None:
        """Tim lop co MaLopHocPhan dung bang trong dot hien tai.

        Args:
            ma_lop_hoc_phan: Ma lop hoc phan can tim.
            ma_hoc_phan_hint: Ma hoc phan 10 so tu CSV (co the rong).

        Returns:
            Nguyen item API (IdLopHocPhanString, SiSoDangKy, SiSoToiDa...)
            hoac None neu khong thay.

        Raises:
            ValueError: Ma khong hop le.
        """
        ma_mon_hoc, ds_hoc_phan = derive_query_params(
            ma_lop_hoc_phan, ma_hoc_phan_hint)
        classes = self._post(
            CLASS_LIST_ENDPOINT,
            {
                "maMonHoc": ma_mon_hoc,
                "idDot": self.id_dot,
                "dsHocPhanDuocHoc": ds_hoc_phan,
                "khoaHocDangKy": "0",
                "isLHPKhongTrungLich": "false",
                "pTrangThaiDangKy": "1",
            },
        )
        if not isinstance(classes, list):
            return None
        return next(
            (c for c in classes if c.get("MaLopHocPhan") == ma_lop_hoc_phan),
            None)

    def get_giang_vien(self, id_lop_hoc_phan_string: str) -> list[str]:
        """Tra ve danh sach ten giang vien cua lop (GetChiTietLopHocPhan)."""
        data = self._post(
            CLASS_DETAIL_ENDPOINT,
            {"idLopHocPhan": id_lop_hoc_phan_string, "maNhomTH": -1})
        lich_hoc = (data.get("ListLichHoc") or []
                    if isinstance(data, dict) else [])
        return sorted({
            lh["GiangVien"].strip() for lh in lich_hoc if lh.get("GiangVien")
        })

    def resolve_csv_row(self, row: dict[str, str]) -> dict[str, Any]:
        """Doi chieu 1 dong CSV voi API.

        Args:
            row: Dong CSV (tu load_classes_from_csv).

        Returns:
            Dict {"api_item": dict | None, "sai_mon": bool,
            "giang_vien_thuc": list[str], "canh_bao": list[str]}.
        """
        ma_lop = row["ma_lop_hoc_phan"]
        result = {
            "api_item": None,
            "sai_mon": False,
            "giang_vien_thuc": [],
            "canh_bao": [],
        }
        warnings = result["canh_bao"]

        try:
            api_item = self.resolve_ma_lop(ma_lop, row["ma_hoc_phan_csv"])
        except ValueError as exc:
            warnings.append(str(exc))
            return result
        if api_item is None:
            warnings.append(
                f"Khong tim thay MaLopHocPhan={ma_lop!r} trong dot hien tai "
                "(sai ma, lop da dong, hoac khong thuoc dot nay).")
            return result
        result["api_item"] = api_item

        if not ten_mon_khop(row, api_item):
            result["sai_mon"] = True
            warnings.append(
                f"TenMonHoc trong CSV ({row['ten_mon_hoc_csv']!r}) KHAC voi "
                f"API ({api_item.get('TenMonHoc')!r}) - kiem tra lai "
                "MaLopHocPhan. Lenh register se BO QUA dong nay.")

        if api_item.get("IdLopHocPhanString"):
            try:
                giang_vien_thuc = self.get_giang_vien(
                    api_item["IdLopHocPhanString"])
            except requests.RequestException as exc:
                warnings.append(
                    f"Khong lay duoc giang vien de doi chieu: {exc}")
                giang_vien_thuc = []
            result["giang_vien_thuc"] = giang_vien_thuc

            giang_vien_csv = row["giang_vien_csv"]
            if giang_vien_csv and giang_vien_thuc:
                ten_api = [strip_hoc_vi(gv).lower() for gv in giang_vien_thuc]
                if strip_hoc_vi(giang_vien_csv).lower() not in ten_api:
                    warnings.append(
                        f"GiangVien trong CSV ({giang_vien_csv!r}) khong khop "
                        f"voi API ({giang_vien_thuc!r}) - co the lop co nhieu "
                        "giang vien/chinh ta khac.")

        si_so, si_so_toi_da = (
            api_item.get("SiSoDangKy"), api_item.get("SiSoToiDa"))
        if (si_so is not None and si_so_toi_da is not None
                and si_so >= si_so_toi_da):
            warnings.append(
                f"Lop da DAY ({si_so}/{si_so_toi_da}) tai thoi diem kiem tra.")

        return result

    def print_resolve_report(self, csv_path: pathlib.Path) -> None:
        """Doi chieu toan bo CSV voi API va in bao cao (KHONG dang ky)."""
        rows = load_classes_from_csv(csv_path)
        print(f"Doi chieu {len(rows)} dong tu {csv_path.name}:\n")
        counts = {"ok": 0, "sai_mon": 0, "khong_thay": 0}
        for row in rows:
            result = self.resolve_csv_row(row)
            api_item = result["api_item"]
            if api_item is None:
                status, key = "KHONG TIM THAY", "khong_thay"
            elif result["sai_mon"]:
                status, key = "SAI TEN MON", "sai_mon"
            elif result["canh_bao"]:
                status, key = "OK - CO CANH BAO", "ok"
            else:
                status, key = "OK", "ok"
            counts[key] += 1

            print(f"[{status}] MaLopHocPhan={row['ma_lop_hoc_phan']}")
            if row["ten_mon_hoc_csv"]:
                print(f"    CSV ghi: {row['ten_mon_hoc_csv']!r} - "
                      f"GV: {row['giang_vien_csv'] or '(khong ghi)'}")
            if api_item:
                print(f"    API    : {api_item.get('TenMonHoc')!r} - "
                      f"LopDuKien={api_item.get('LopDuKien')!r} - "
                      f"SiSo={api_item.get('SiSoDangKy')}/"
                      f"{api_item.get('SiSoToiDa')} - "
                      f"IdLopHocPhanString="
                      f"{api_item.get('IdLopHocPhanString')!r}")
                if result["giang_vien_thuc"]:
                    print("    Giang vien thuc (API): "
                          f"{', '.join(result['giang_vien_thuc'])}")
            for warning in result["canh_bao"]:
                print(f"    [CANH BAO] {warning}")
            print()
        print(f"=> {counts['ok']}/{len(rows)} dong hop le, "
              f"{counts['sai_mon']} sai ten mon, "
              f"{counts['khong_thay']} khong tim thay.")

    # ------------------------------------------------------------------
    # Dang ky / huy
    # ------------------------------------------------------------------

    def try_register_row(
        self,
        row: dict[str, str],
        network_retries: int = 3,
        retry_delay: float = 0.5,
    ) -> tuple[str, str, dict[str, Any] | None]:
        """Tra IdLopHocPhanString moi nhat roi gui dang ky DUNG 1 LAN.

        Chi thu lai khi loi mang (timeout...).

        Args:
            row: Dong CSV (tu load_classes_from_csv).
            network_retries: So lan thu toi da khi loi mang.
            retry_delay: Giay nghi giua cac lan thu lai.

        Returns:
            Tuple (ket_qua, ly_do, api_item); ket_qua la mot trong:
              ok         - dang ky thanh cong
              day        - lop da day luc kiem tra -> KHONG gui request
              khong_thay - sai ma / lop khong thuoc dot nay
              sai_mon    - TenMonHoc trong CSV khac API -> KHONG gui request
              loi        - server tu choi (ly_do = message cua server) hoac
                           loi mang
        """
        ma_lop = row["ma_lop_hoc_phan"]
        try:
            api_item = self.resolve_ma_lop(ma_lop, row["ma_hoc_phan_csv"])
        except ValueError as exc:
            log.error("[%s] %s", ma_lop, exc)
            return "khong_thay", str(exc), None
        except requests.RequestException as exc:
            log.error("[%s] Loi mang khi tra cuu lop: %s", ma_lop, exc)
            return "loi", f"Lỗi mạng khi tra cứu lớp: {exc}", None
        if api_item is None or not api_item.get("IdLopHocPhanString"):
            log.error(
                "[%s] Khong tim thay lop trong dot hien tai - "
                "kiem tra lai CSV.", ma_lop)
            return ("khong_thay",
                    "Không tìm thấy lớp trong đợt hiện tại "
                    "(sai mã hoặc lớp đã đóng).", api_item)
        if not ten_mon_khop(row, api_item):
            log.error("[%s] BO QUA: CSV ghi %r nhung lop nay la %r.", ma_lop,
                      row["ten_mon_hoc_csv"], api_item.get("TenMonHoc"))
            return ("sai_mon",
                    f"Kế hoạch ghi '{row['ten_mon_hoc_csv']}' nhưng lớp này "
                    f"là '{api_item.get('TenMonHoc')}'.", api_item)
        si_so, si_so_toi_da = (
            api_item.get("SiSoDangKy"), api_item.get("SiSoToiDa"))
        if (si_so is not None and si_so_toi_da is not None
                and si_so >= si_so_toi_da):
            log.warning("[%s] Lop da DAY (%s/%s) - khong gui dang ky.", ma_lop,
                        si_so, si_so_toi_da)
            return "day", f"Lớp đã đầy ({si_so}/{si_so_toi_da}).", api_item

        label = f"dang ky {ma_lop} ({api_item.get('TenMonHoc', '')})"
        id_lhp = api_item["IdLopHocPhanString"]
        # Cung trinh tu nhu trang web: chi tiet lop -> kiem tra dia diem ->
        # dang ky.
        try:
            self._post(CLASS_DETAIL_ENDPOINT,
                       {"idLopHocPhan": id_lhp, "maNhomTH": -1})
            check = self._post(CHECK_LOCATION_ENDPOINT,
                               {"idLopHocPhan": id_lhp, "nhomThucHanh": ""})
            if isinstance(check, dict) and check.get("check") is False:
                log.warning("[%s] CheckKhacDiaDiemPhongBuoiHoc canh bao: %r",
                            label, check.get("message"))
        except requests.RequestException as exc:
            log.warning("[%s] Loi mang o buoc kiem tra truoc dang ky: %s",
                        label, exc)
        payload = {
            "idLopHocPhan": id_lhp,
            "loaiDangky": 1,
            "idDot": self.id_dot,
            # Rong (khong phai 0) khi lop khong co nhom TH rieng.
            "nhomThucHanh": "",
        }
        for attempt in range(1, network_retries + 1):
            try:
                check, message = self._post_action(
                    REGISTER_ENDPOINT, payload, label)
            except requests.RequestException as exc:
                log.warning("[%s] lan %d loi mang: %s", label, attempt, exc)
                time.sleep(retry_delay)
                continue
            if check is True:
                # Trang web lam moi trang thai dot + danh sach da dang ky
                # ngay sau.
                try:
                    self._post(CHECK_DOT_ENDPOINT, {"idDot": self.id_dot})
                    self._post(REGISTERED_LIST_ENDPOINT,
                               {"idDot": self.id_dot})
                except requests.RequestException as exc:
                    log.warning("[%s] Loi mang khi lam moi sau dang ky: %s",
                                label, exc)
                return "ok", message or "", api_item
            if check is False:
                return ("loi",
                        message or "Server từ chối nhưng không ghi lý do.",
                        api_item)
            return "loi", f"Response không rõ dạng: {message[:200]}", api_item
        log.error("[%s] THAT BAI sau %d lan (loi mang lien tuc)", label,
                  network_retries)
        return ("loi", f"Lỗi mạng liên tục sau {network_retries} lần thử.",
                api_item)

    def register_plan(
        self,
        rows: list[dict[str, str]],
        delay: float,
        stop_event: threading.Event | None = None,
        on_result: Callable[[dict[str, str]], None] | None = None,
        jitter: float = 2.0,
    ) -> list[dict[str, str]]:
        """Dang ky lan luot tung dong, moi dong doc lap.

        Lop day / bi tu choi -> ghi ly do va chuyen NGAY sang dong tiep theo
        (khong nghi). Lop da dang ky tu truoc -> bo qua (da_co). Chi nghi
        `delay` sau khi gui dang ky thanh cong.

        Args:
            rows: Cac dong CSV can dang ky.
            delay: So giay nghi toi thieu sau moi lan dang ky thanh cong.
            stop_event: Neu duoc set thi dung ngay.
            on_result: Callback goi voi ket qua cua tung dong.
            jitter: Nghi them ngau nhien trong [0, jitter] giay.

        Returns:
            Moi dong la {ma_lop, ten_mon, ket_qua, ly_do}.
        """
        registered = {
            c.get("MaLopHocPhan") for c in self.get_registered_classes()
        }
        results = []
        for idx, row in enumerate(rows):
            if stop_event is not None and stop_event.is_set():
                log.warning("Da dung theo yeu cau.")
                break
            ma_lop = row["ma_lop_hoc_phan"]
            if ma_lop in registered:
                log.info("[%s] Da dang ky tu truoc - bo qua.", ma_lop)
                ket_qua, ly_do, api_item = (
                    "da_co", "Đã đăng ký từ trước.", None)
            else:
                ket_qua, ly_do, api_item = self.try_register_row(row)
                if ket_qua != "ok":
                    log.info("[%s] Khong duoc (%s) -> chuyen sang dong tiep "
                             "theo.", ma_lop, ly_do)
            item = {
                "ma_lop": ma_lop,
                "ten_mon": ((api_item or {}).get("TenMonHoc")
                            or row.get("ten_mon_hoc_csv", "")),
                "ket_qua": ket_qua,
                "ly_do": ly_do,
            }
            results.append(item)
            if on_result:
                on_result(item)
            # Server huy phien neu 2 lan dang ky cach nhau duoi ~5 giay.
            # Nghi [delay, delay + jitter] giay; khong nghi sau lop cuoi.
            if ket_qua == "ok" and idx < len(rows) - 1:
                wait = delay + random.uniform(0, max(0.0, jitter))
                log.info("Nghi %.1f giay truoc lop tiep theo "
                         "(tranh bi huy phien)...", wait)
                if stop_event is not None:
                    stop_event.wait(wait)
                else:
                    time.sleep(wait)
        return results

    def cancel_one(
        self, id_dang_ky_hoc_phan: int
    ) -> tuple[bool | None, str]:
        """Huy 1 luot dang ky.

        Args:
            id_dang_ky_hoc_phan: IDDangKyHocPhan (tu lenh list), KHONG phai
                idLopHocPhan cua lop.

        Returns:
            Tuple (check, message) nhu _post_action.
        """
        return self._post_action(
            CANCEL_ENDPOINT,
            {"idDangKyHocPhan": id_dang_ky_hoc_phan},
            f"huy {id_dang_ky_hoc_phan}",
        )

    def cancel_by_ma_lop(
        self, ma_lop_hoc_phan: str
    ) -> tuple[bool | None, str]:
        """Huy luot dang ky cua lop co MaLopHocPhan cho truoc."""
        for c in self.get_registered_classes():
            if c.get("MaLopHocPhan") == ma_lop_hoc_phan:
                return self.cancel_one(c["IDDangKyHocPhan"])
        log.warning(
            "Khong tim thay lop da dang ky voi MaLopHocPhan=%r de huy",
            ma_lop_hoc_phan)
        return None, "khong tim thay"

    def run_from_csv(self, csv_path: pathlib.Path) -> None:
        """Doi dot mo, dang ky cac lop trong CSV va in tom tat."""
        rows = load_classes_from_csv(csv_path)
        log.info("Da doc %d dong tu %s", len(rows), csv_path.name)
        delay = self.config.get("delay_between_classes_sec", 6.0)

        self.wait_until_open(
            poll_interval=self.config.get("poll_interval_sec", 2.0))

        for ma_lop in self.config.get("cancel_before_register", []):
            self.cancel_by_ma_lop(ma_lop)
            time.sleep(delay)

        results = self.register_plan(
            rows, delay, jitter=self.config.get("delay_jitter_sec", 2.0))

        print("\n=== Tom tat ket qua dang ky tu CSV ===")
        for r in results:
            print(f"  [{r['ket_qua'].upper():10}] {r['ma_lop']} {r['ly_do']}")

        print("\n=== Danh sach da dang ky sau cung ===")
        self.print_registered_classes()


def main() -> None:
    """Diem vao dong lenh."""
    setup_console_and_logging()
    parser = argparse.ArgumentParser(
        description=("Dang ky nhanh hoc phan dkhp.huit.edu.vn "
                     "(xem README.md)."))
    parser.add_argument("config", type=pathlib.Path, help="File config.json")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser(
        "resolve", help="Chi tra cuu + doi chieu CSV, KHONG dang ky"
    ).add_argument("csv", type=pathlib.Path)
    sub.add_parser(
        "register", help="Doi dot mo roi dang ky cac lop trong CSV"
    ).add_argument("csv", type=pathlib.Path)
    sub.add_parser("list", help="Xem cac lop da dang ky")
    sub.add_parser("cancel", help="Huy 1 luot dang ky").add_argument(
        "id_dang_ky", type=int, help="IDDangKyHocPhan (xem bang lenh list)")
    args = parser.parse_args()

    if not args.config.exists():
        parser.error(f"Khong tim thay file config: {args.config}")
    config = json.loads(args.config.read_text(encoding="utf-8"))

    try:
        huit = HuitSession(config, config_dir=args.config.parent)
        if args.action == "list":
            huit.print_registered_classes()
        elif args.action == "cancel":
            huit.cancel_one(args.id_dang_ky)
        elif args.action == "resolve":
            huit.print_resolve_report(args.csv)
        elif args.action == "register":
            huit.run_from_csv(args.csv)
    except (SessionExpired, FileNotFoundError, ValueError) as exc:
        log.error("%s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
