"""Chuyen DATA.xls (danh sach lop hoc phan cua truong) thanh CSV.

Dau ra dung dinh dang voi huit_course_register.py: cot MaLopHocPhan, MaHocPhan,
TenMonHoc (+ cac cot tham khao khac giu lai de de loc bang Excel). Cot
GiangVien duoc TU DONG dien bang cach noi them voi DATA_2.xls (file "Thoi khoa
bieu du kien" cua truong, co cot "Ma LHP" va "Giang vien" dang
"<ma GV> - <ten GV>") - neu khong co DATA_2.xls thi de trong cho ban tu dien.

DATA.xls co the chua HANG NGHIN lop (toan truong) - script nay xuat TOAN BO ra
1 file CSV tham khao, KHONG tu chon lop nao de dang ky. Ban mo file CSV ket
qua bang Excel, loc/giu lai dung cac dong lop minh muon dang ky, luu thanh
classes.csv rieng roi moi dua vao huit_course_register.py.

Usage:
    pip install pandas xlrd   (1 lan)
    python tools/xls_to_classes_csv.py data/DATA.xls data/DATA_full.csv
    python tools/xls_to_classes_csv.py data/DATA.xls data/DATA_full.csv \\
        --mon "Java"                        (loc theo ten mon)
    python tools/xls_to_classes_csv.py data/DATA.xls data/DATA_full.csv \\
        --data2 data/DATA_2.xls             (chi dinh ro file giang vien;
                                             mac dinh tu tim DATA_2.xls cung
                                             thu muc)
"""

import argparse
import pathlib
import re
import sys

try:
    import pandas as pd
except ImportError:
    print("Thieu thu vien pandas. Chay: pip install pandas xlrd")
    sys.exit(1)

# Header thuc te cua DATA.xls (dong thu 7, header=6 vi 0-indexed) co dang:
# STT, Ma lop hoc phan, Ma hoc phan, Ten mon hoc, So tin chi, So tiet ly
# thuyet, So tiet thuc hanh, Lop du kien, Khoa chu quan mon hoc,
# Phong da cap, Ngay bat dau, Ghi chu
HEADER_ROW = 6  # 0-indexed - sua lai neu truong doi mau file

COLUMN_MAP = {
    "Mã lớp học phần": "MaLopHocPhan",
    "Mã học phần": "MaHocPhan",
    "Tên môn học": "TenMonHoc",
    "Số tín chỉ": "SoTinChi",
    "Lớp dự kiến": "LopDuKien",
    "Khoa chủ quản môn học": "Khoa",
    "Phòng đã cấp": "Phong",
    "Ngày bắt đầu": "NgayBatDau",
}

OUTPUT_COLUMNS = [
    "MaLopHocPhan", "MaHocPhan", "TenMonHoc", "LopDuKien", "SoTinChi", "Khoa",
    "Phong", "NgayBatDau",
]

# DATA_2.xls ("Thoi khoa bieu du kien"): header o dong 6 (0-indexed), cot
# "Ma LHP" khop voi MaLopHocPhan, cot "Giang vien" dang "<ma GV> - <ten GV>".
DATA2_HEADER_ROW = 6
DATA2_MA_LHP_COL = "Mã LHP"
DATA2_GIANG_VIEN_COL = "Giảng viên"


def load_giang_vien_map(data2_path: str) -> dict[str, str]:
    """Doc DATA_2.xls va gom ten giang vien theo lop.

    Mot lop co the co nhieu dong (nhieu buoi hoc/tuan) nhung thuong cung 1
    giang vien - gop lai, bo trung, noi bang "; " neu co >1 ten khac nhau.

    Args:
        data2_path: Duong dan DATA_2.xls.

    Returns:
        Dict {MaLopHocPhan: "Ten GV1; Ten GV2"}; rong neu file thieu cot.
    """
    df2 = pd.read_excel(
        data2_path, sheet_name=0, header=DATA2_HEADER_ROW, dtype=str)
    if (DATA2_MA_LHP_COL not in df2.columns
            or DATA2_GIANG_VIEN_COL not in df2.columns):
        print(f"[CANH BAO] {data2_path} khong co cot '{DATA2_MA_LHP_COL}' "
              f"hoac '{DATA2_GIANG_VIEN_COL}'. "
              f"Cot doc duoc: {list(df2.columns)}. Bo qua giang vien.")
        return {}

    df2 = df2.dropna(subset=[DATA2_MA_LHP_COL, DATA2_GIANG_VIEN_COL])

    def extract_name(raw: str) -> str:
        # "01016008 - Vũ Thị Phượng" -> "Vũ Thị Phượng"
        match = re.match(r"^\s*[\w.]+\s*-\s*(.+?)\s*$", raw)
        return match.group(1) if match else raw.strip()

    mapping: dict[str, set[str]] = {}
    for ma_lop, giang_vien_raw in zip(df2[DATA2_MA_LHP_COL],
                                      df2[DATA2_GIANG_VIEN_COL]):
        mapping.setdefault(ma_lop.strip(), set()).add(
            extract_name(giang_vien_raw))

    return {
        ma_lop: "; ".join(sorted(names)) for ma_lop, names in mapping.items()
    }


def main() -> None:
    """Diem vao dong lenh."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xls_path", help="File DATA.xls cua truong")
    parser.add_argument(
        "csv_out", help="File CSV ket qua (toan bo, de ban tu loc tiep)")
    parser.add_argument(
        "--sheet", default=0, help="Ten/so thu tu sheet (mac dinh sheet dau)")
    parser.add_argument(
        "--header-row", type=int, default=HEADER_ROW,
        help="Dong header (0-indexed)")
    parser.add_argument(
        "--mon", default=None,
        help="Chi giu cac dong co TenMonHoc chua chuoi nay "
        "(khong phan biet hoa/thuong)")
    parser.add_argument(
        "--data2", default=None,
        help="File DATA_2.xls (thoi khoa bieu, co ten giang vien). Mac dinh "
        "tu tim 'DATA_2.xls' cung thu muc voi xls_path; dung --no-data2 de "
        "bo qua.")
    parser.add_argument(
        "--no-data2", action="store_true",
        help="Khong noi them ten giang vien")
    args = parser.parse_args()

    df = pd.read_excel(
        args.xls_path, sheet_name=args.sheet, header=args.header_row,
        dtype=str)
    df = df.rename(columns=COLUMN_MAP)

    required = ["MaLopHocPhan", "MaHocPhan", "TenMonHoc"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        print(f"[LOI] Khong tim thay cot {missing} trong file. "
              f"Cac cot doc duoc: {list(df.columns)}")
        print("      Co the file dung mau khac - kiem tra lai --header-row "
              "hoac sua COLUMN_MAP trong script.")
        sys.exit(1)

    df = df.dropna(subset=["MaLopHocPhan", "MaHocPhan"])
    df = df[df["MaLopHocPhan"].str.strip() != ""]

    if args.mon:
        mask = df["TenMonHoc"].str.lower().str.contains(
            args.mon.lower(), na=False)
        df = df[mask]
        print(f"[*] Loc theo mon chua '{args.mon}': con {len(df)} dong.")

    out = df[[c for c in OUTPUT_COLUMNS if c in df.columns]].copy()

    # DATA.xls khong co cot giang vien - tu noi voi DATA_2.xls (thoi khoa
    # bieu) de dien, neu co file do.
    data2_path = args.data2
    if data2_path is None and not args.no_data2:
        default_data2 = pathlib.Path(args.xls_path).with_name("DATA_2.xls")
        if default_data2.exists():
            data2_path = str(default_data2)

    if data2_path and not args.no_data2:
        print(f"[*] Noi them ten giang vien tu {data2_path} ...")
        giang_vien_map = load_giang_vien_map(data2_path)
        out["GiangVien"] = out["MaLopHocPhan"].map(giang_vien_map).fillna("")
        missing_count = (out["GiangVien"] == "").sum()
        if missing_count:
            print(f"    [CANH BAO] {missing_count}/{len(out)} lop khong tim "
                  f"thay giang vien trong {data2_path}.")
    else:
        out["GiangVien"] = ""

    out.to_csv(args.csv_out, index=False, encoding="utf-8-sig")
    print(f"[OK] Da xuat {len(out)} dong ra {args.csv_out}")
    print("     Mo file nay bang Excel, loc/giu lai dung cac lop muon dang ky,")
    print("     luu thanh 1 file CSV rieng (vi du classes.csv) roi dung voi:")
    print("       python huit_course_register.py config.json resolve "
          "plans/classes.csv")


if __name__ == "__main__":
    main()
