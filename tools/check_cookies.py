"""Kiem tra nhanh cookies.json con dung khong.

Goi GetDanhSachLopHocPhan (lay danh sach lop cua 1 mon hoc). Day la request
DOC du lieu, KHONG phai dang ky.

Usage:
    python tools/check_cookies.py          (dung MA_MON_HOC mac dinh ben duoi)
    python tools/check_cookies.py 000123   (tu dien ma mon hoc khac)
"""

import json
import pathlib
import sys

import requests

BASE_URL = "https://dkhp.huit.edu.vn"
REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

# Sua truc tiep cac gia tri nay de thu cac mon/dot khac.
MA_MON_HOC = "000002"
ID_DOT = 50
DS_HOC_PHAN_DUOC_HOC = "0101000002"


def load_cookies(session: requests.Session, cookie_path: pathlib.Path) -> None:
    """Nap cookie tu file JSON vao session.

    Args:
        session: Session can nap cookie.
        cookie_path: Duong dan cookies.json (mang cookie tu Cookie-Editor).

    Raises:
        SystemExit: Khong tim thay file cookie.
    """
    if not cookie_path.exists():
        print(f"[LOI] Khong tim thay {cookie_path}")
        sys.exit(1)
    items = json.loads(cookie_path.read_text(encoding="utf-8"))
    count = 0
    for item in items:
        name = item.get("name")
        value = item.get("value")
        domain = item.get("domain") or "dkhp.huit.edu.vn"
        if name is None or value is None:
            continue
        session.cookies.set(name, value, domain=domain)
        count += 1
    print(f"[OK] Da nap {count} cookie tu {cookie_path.name}")


def main() -> None:
    """Goi thu GetDanhSachLopHocPhan va in ket qua."""
    # Console Windows (cp1252) khong in duoc tieng Viet co dau.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ma_mon_hoc = sys.argv[1] if len(sys.argv) > 1 else MA_MON_HOC

    session = requests.Session()
    session.headers.update({
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/120.0 Safari/537.36"),
        "X-Requested-With": "XMLHttpRequest",
    })

    load_cookies(session, REPO_ROOT / "cookies.json")

    endpoint = f"{BASE_URL}/DangKyHocPhan/GetDanhSachLopHocPhan"
    payload = {
        "maMonHoc": ma_mon_hoc,
        "idDot": ID_DOT,
        "dsHocPhanDuocHoc": DS_HOC_PHAN_DUOC_HOC,
        "khoaHocDangKy": "0",
        "isLHPKhongTrungLich": "false",
        "pTrangThaiDangKy": "1",
    }

    print(f"\n[*] POST {endpoint}")
    print(f"    payload: {payload}")

    try:
        response = session.post(endpoint, data=payload, timeout=10)
    except requests.RequestException as exc:
        print(f"[LOI] Request loi: {exc}")
        sys.exit(1)

    print(f"\n[*] HTTP {response.status_code}, "
          f"Content-Type: {response.headers.get('Content-Type')}")

    if "Account/Login" in response.url:
        print("[LOI] Bi redirect ve trang dang nhap -> cookie da het han.")
        print("      Dang nhap lai tren trinh duyet va dan cookie moi vao "
              "cookies.json.")
        sys.exit(1)

    print(f"\n[*] Response:\n{response.text}")

    try:
        data = response.json()
    except ValueError:
        print("\n[CANH BAO] Response khong phai JSON "
              "(co the la trang loi/HTML).")
        return

    if isinstance(data, list):
        print(f"\n[OK] Nhan duoc {len(data)} lop hoc phan.")
        for lhp in data:
            print(f"   - IdLopHocPhan={lhp.get('IdLopHocPhan')} "
                  f"IdLopHocPhanString={lhp.get('IdLopHocPhanString')!r} "
                  f"Lop={lhp.get('LopDuKien')} "
                  f"SiSo={lhp.get('SiSoDangKy')}/{lhp.get('SiSoToiDa')} "
                  f"TrangThai={lhp.get('TrangThai')!r}")
    elif not data:
        print("\n[CANH BAO] JSON rong - co the sai "
              "maMonHoc/dsHocPhanDuocHoc/idDot.")
    else:
        print(f"\n[*] Nhan duoc du lieu kieu {type(data).__name__}.")


if __name__ == "__main__":
    main()
