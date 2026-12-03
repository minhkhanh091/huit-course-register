# HUIT Course Register

Đăng ký học phần trên `dkhp.huit.edu.vn` bằng cookie từ trình duyệt đã đăng nhập.

> Tự chịu trách nhiệm khi sử dụng.

## Cài đặt

```powershell
git clone git@github.com:minhkhanh091/huit-course-register.git
cd huit-course-register 
pip install -r requirements.txt
Copy-Item examples/config.example.json config.json
```

## Cách sử dụng

### Bước 1. Lấy cookie

1. Đăng nhập `https://dkhp.huit.edu.vn` trên trình duyệt *(không cần chọn **TIẾP TỤC ĐĂNG NHẬP**)*
2. Mở extension **Cookie-Editor**, chọn **Export → JSON**. Cài đặt: [Chrome](https://chromewebstore.google.com/detail/cookie-editor/hlkenndednhfkekhgcdicdfddnkalmdm) · [Edge](https://microsoftedge.microsoft.com/addons/detail/cookieeditor/neaplmfkghagebokkhpjpoebhdledlfi) · [Firefox](https://addons.mozilla.org/firefox/addon/cookie-editor/) · [Trang chủ](https://cookie-editor.com/)
3. Dán vào `cookies.json` ở thư mục gốc (hoặc dán trên giao diện web).

*Nếu Cookie hết hạn thì làm lại các bước trên.*

### Bước 2. Tạo danh sách lớp

File CSV có cột `MaLopHocPhan` (mã 12 số). Các cột `MaHocPhan`, `TenMonHoc`, `GiangVien` có thể bỏ trống, nhưng nên điền để tool đối chiếu, tránh đăng ký nhầm. Xem mẫu: [examples/classes.sample.csv](examples/classes.sample.csv).

Xếp lớp quan trọng nhất lên đầu, vì tool đăng ký theo thứ tự từ trên xuống.

### Bước 3. Đăng ký

Chọn một trong hai cách: giao diện web hoặc dòng lệnh.

#### Giao diện web (Khuyên dùng)

```powershell
python web/server.py
```

Mở `http://127.0.0.1:8888`, rồi làm lần lượt:

1. Dán cookie, bấm **Lưu cookie**.
2. Dán kế hoạch đúng theo định dạng [examples/classes.sample.csv](examples/classes.sample.csv). , bấm **Lưu kế hoạch**.
3. Bấm **Run test** để kiểm tra lớp (không đăng ký).
4. Bấm **Register** để đăng ký. Muốn dừng giữa chừng thì bấm **Dừng**.

#### Dòng lệnh

```powershell
python huit_course_register.py config.json resolve plans/classes.csv
```

```powershell
python huit_course_register.py config.json register plans/classes.csv
```

```powershell
python huit_course_register.py config.json list
```

```powershell
python huit_course_register.py config.json cancel <IDDangKyHocPhan>
```

| Lệnh | Tác dụng |
|---|---|
| `resolve` | Kiểm tra lớp, không đăng ký |
| `register` | Chờ đợt mở rồi đăng ký |
| `list` | Xem các lớp đã đăng ký và `IDDangKyHocPhan` |
| `cancel` | Hủy một lớp theo `IDDangKyHocPhan` |

## Cấu hình (`config.json`)

| Khóa | Ý nghĩa |
|---|---|
| `id_dot` | Mã đợt đăng ký. Xóa khóa này để tool tự đọc từ trang đăng ký. |
| `cancel_before_register` | Các `MaLopHocPhan` cần hủy trước khi đăng ký (dùng khi đổi lớp). |
| `poll_interval_sec` | Số giây giữa các lần kiểm tra đợt đã mở chưa. |
| `delay_between_classes_sec` | Số giây nghỉ tối thiểu giữa hai lần đăng ký. **Không đặt dưới 5**, nếu không server sẽ hủy phiên. |
| `delay_jitter_sec` | Số giây nghỉ thêm ngẫu nhiên, từ 0 đến giá trị này. |
| `user_agent` | (Tùy chọn) User-Agent của trình duyệt đã lấy cookie. |

## Tài khoản thứ hai

```powershell
Copy-Item examples/config.friend.example.json config.friend.json
```

Dán cookie của tài khoản đó vào `cookies.friend.json`, rồi chạy các lệnh trên với `config.friend.json`.

## Công cụ phụ

Kiểm tra cookie còn dùng được không:

```powershell
python tools/check_cookies.py
```

Xuất danh sách lớp từ file `DATA.xls` của trường (tự ghép tên giảng viên nếu có `DATA_2.xls` cùng thư mục):

```powershell
python tools/xls_to_classes_csv.py data/DATA.xls data/DATA_full.csv
```

## Lỗi thường gặp

| Lỗi | Cách xử lý |
|---|---|
| `cookie da het han` | Lấy cookie mới (Bước 1). |
| `[KHONG TIM THAY]` | Sai mã lớp, lớp đã đóng, hoặc lớp không thuộc đợt hiện tại. |
| `[SAI TEN MON]` | Tên môn trong CSV khác tên thật của lớp; tool bỏ qua dòng này. |
| `Không mở được cổng 8888` | Tắt `server.py` đang chạy ở cửa sổ khác, hoặc đổi `PORT` trong `web/server.py`. |
