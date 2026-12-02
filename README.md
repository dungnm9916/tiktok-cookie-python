# Python tra cứu TikTok bằng sessionid_ss

Đầu vào xác thực duy nhất là `sessionid_ss` hoặc chuỗi Cookie chứa trường đó. Không cần Android, ADB, Frida hay proxy khi chạy bộ code này.

## Chạy nhanh

```powershell
python -m pip install -r requirements.txt
python main.py
```

Dán cookie vào ô nhập ẩn. Chương trình in JSON và lưu `result.json`. Không lưu cookie vào kết quả.

Mặc định chỉ chọn một đơn từ danh sách của phiên cookie rồi đọc chi tiết, lưu `result.json`. Không cần nhập mã đơn. Muốn lấy đủ thông tin tài khoản, địa chỉ, ba nhóm voucher và lịch sử đơn, chọn rõ `--action all`.

## Chọn dữ liệu cần lấy

```powershell
python main.py --action account
python main.py --action all
python main.py --action addresses
python main.py --action vouchers
python main.py --action vouchers --status unused
python main.py --action vouchers --status used
python main.py --action vouchers --status expired
python main.py --action orders
python main.py --action orders --limit 10
python main.py --action orders --limit 20
python main.py --action detail --order-id MA_DON_CUA_BAN
python main.py --action one-detail --output one_order.json
python main.py --action all --no-details
python main.py --action all --output result.json --resume
```

`one-detail` hỏi cookie, lấy một mã từ danh sách của chính phiên đó, đọc chi tiết rồi dừng; không tải toàn bộ lịch sử hay voucher. Nếu danh sách không có đơn, trả `order_detail: null` và `empty_order_list: true`. Nếu bị xác minh ở bước danh sách hoặc chi tiết, trả lỗi thực tế.

## Tra cứu có giới hạn

```powershell
python main.py --action lookup --limit 20 --detail-limit 3 --voucher-limit 10 --output lookup.json
```

Lệnh trên lấy tối đa 20 đơn, chi tiết tối đa 3 đơn trong danh sách đó và tối đa 10 voucher cho mỗi nhóm chưa dùng/đã dùng/hết hạn. Đổi `--limit 10` để chỉ lấy 10 đơn. Code lấy cursor do server trả, dừng khi đủ số lượng, không lấy toàn bộ lịch sử rồi mới cắt kết quả.

`lookup` lưu tiến độ vào file sau từng trang/chi tiết. Nếu một mục gặp lỗi, kết quả đã nhận vẫn được giữ; `errors[].category` cho biết mục lỗi. Gặp xác minh ở chi tiết thì dừng các chi tiết còn lại, vẫn kiểm tra riêng các nhóm voucher. `complete` và `status=complete_with_limits` chỉ nói đã hoàn thành trong giới hạn yêu cầu, không khẳng định đã lấy toàn bộ tài khoản. Chế độ `lookup` chưa hỗ trợ tiếp tục bằng `--resume`; tùy chọn đó dành cho `--action all`.

`--action orders` mặc định giới hạn 10 đơn. Với `--action vouchers`, có thể thêm `--voucher-limit 10`; nếu bỏ giới hạn, code đọc hết các trang voucher API cho phép.

Lượt API thật ngày 19/11/2026 với `lookup --limit 20 --detail-limit 3 --voucher-limit 10`: lấy đủ 20 đơn, chi tiết thành công 2 đơn; chi tiết đơn thứ 3 gặp `10000`, `subtype=slide`. Cả ba nhóm voucher đều lấy đủ 10 mẫu. Kết quả từng phần vẫn được lưu và trạng thái là `verification_required`. Việc giới hạn số đơn không bảo đảm API chi tiết sẽ không yêu cầu xác minh.

Đối chứng tiếp theo với bản sao cấu hình chỉ đổi `device_id` và `iid`: cùng đơn thứ 3 trả `10000/slide` ở cấu hình gốc, bản sao định danh tổng hợp và cấu hình gốc lần nữa. Đơn đầu từng thành công cũng trả cùng lỗi trong lượt đối chứng sau đó. API tài khoản vẫn chấp nhận cookie. Bản thử định danh tổng hợp không trở thành cấu hình mặc định; chưa tìm được bản sửa xác thực bảo đảm đọc mọi đơn ổn định chỉ bằng cookie. Không suy ra được hạn mức cố định hoặc nguyên nhân chính xác làm máy chủ chuyển sang yêu cầu xác minh từ những lượt thử này.

Phân tích tiếp luồng xác minh: APK chuyển JSON challenge từ `oec-verify` vào trang xác minh qua `verify_data`; trang web gọi qua bridge native và trả sự kiện `bytedcert.verifyResult`. JavaScript công khai được cấu hình mặc định tham chiếu có các luồng `captcha/get`, `captcha/verifyV2`, tích hợp `byted_acrawler` và các nhánh gửi payload tùy cấu hình, bao gồm `captchaBody`. Callback thành công chỉ cho phép thử lại; chưa có thuật toán được khôi phục và kiểm chứng để hoàn tất challenge từ riêng cookie. Hai lượt kiểm tra lại sau đó vẫn trả `10000/slide`, có `detail` trong cả hai header challenge. Việc không có `verify_ticket` trong phản hồi không tự chứng minh đó là trường bị thiếu của request.

Đã sửa bộ chẩn đoán để đọc riêng cả `oec-verify` và `X-Vc-Bdturing-Parameters`, thay vì bỏ qua header còn lại. `errors[].verification.sources` giữ các trường an toàn theo từng nguồn; chỉ báo sự hiện diện của `detail`/ticket, không xuất giá trị. Đây là bản sửa đọc lỗi, không phải bản sửa hoàn tất CAPTCHA. Có 18 kiểm thử mô phỏng đạt sau thay đổi này.

Có thể đặt biến môi trường `TIKTOK_SESSIONID_SS` để không nhập tương tác. Không ghi giá trị cookie vào mã nguồn hoặc gửi lên Git.

Hỗ trợ proxy HTTP qua biến môi trường `TIKTOK_PROXY`, dạng `http://USER:PASSWORD@HOST:PORT`, hoặc tham số `--proxy`. Mật khẩu có ký tự đặc biệt phải mã hóa URL. Proxy không bảo đảm loại bỏ yêu cầu xác minh của TikTok; giữ kiểm tra chứng chỉ HTTPS mặc định.

Để chọn ngẫu nhiên một proxy lúc bắt đầu, tạo `proxies.txt` trong thư mục chạy, mỗi dòng dạng `IP:PORT:USER:PASS`. Có thể sao chép `proxies.example.txt` làm mẫu. Hỗ trợ dấu `\` cuối dòng như danh sách đã dán. Không đưa file chứa mật khẩu lên Git hoặc chia sẻ công khai.

```powershell
python main.py --proxy-file proxies.txt
python main.py --action lookup --limit 20 --detail-limit 3 --voucher-limit 10 --proxy-file proxies.txt
```

Proxy được chọn đúng một lần, dùng suốt lượt chạy; `--proxy-file` ưu tiên hơn biến môi trường `TIKTOK_PROXY`. Không tự đổi proxy khi lỗi kết nối hoặc `10000`, không tự giải CAPTCHA. File mẫu và gói ZIP không chứa tài khoản proxy thật.

## Gọi từ Python

```python
from client import TikTokShopClient, TikTokAPIError

cookie = input("sessionid_ss: ").strip()
with TikTokShopClient(cookie) as api:
    account = api.account()
    addresses = api.addresses()
    unused = api.vouchers("unused")
    used = api.vouchers("used")
    expired = api.vouchers("expired")
    orders = api.orders()
    # Chỉ gọi khi cần chi tiết một mã trong orders:
    detail = api.order_detail(str(orders[0]["order_id"])) if orders else None
```

`client.collect()` trả cùng cấu trúc tổng hợp như `main.py`. Có thể dùng `checkpoint` để lưu từng phần.

## Cấu trúc JSON tổng hợp

- `account`: username, nickname, user_id, email, phone, quốc gia, ngày tạo, avatar, địa chỉ giao hàng mặc định.
- `addresses`: tên người nhận, số điện thoại do API địa chỉ trả về, địa chỉ và cờ mặc định.
- `vouchers.unused`, `vouchers.used`, `vouchers.expired`: mức giảm, điều kiện, hạn dùng, cửa hàng, mã đơn liên quan và `api_fields` gốc.
- `orders`: toàn bộ các trang API trả về, lấy `next_cursor` từ server.
- `order_details`: khóa là mã đơn; có `view_blocks` và `api_data` chi tiết gốc.
- `complete`: phần nào đã lấy xong. Không coi dữ liệu từng phần là toàn bộ.
- `errors`, `status`, `ok`: trạng thái thực tế.

## Giới hạn đã kiểm chứng

API `10000` là yêu cầu xác minh OEC/BDTuring. Đã quan sát CAPTCHA thật trong TikTok. Tăng khoảng nghỉ, thay timestamp hoặc lấy Passport token không bảo đảm loại bỏ lỗi này.

Kiểm tra trực tiếp API BFF chi tiết đơn ngày 19/11/2026: cookie được Passport chấp nhận, nhận được token thật; thêm token/cookie do server cấp và các header SDK quan sát được vẫn trả `10000`. Body request khớp các trường của request đã bắt. Chưa tìm được cách bảo đảm chỉ nhập cookie là đọc được chi tiết đơn. Lỗi JSON có thêm `verification` với các trường chẩn đoán an toàn từ header máy chủ, không xuất token xác minh.

Đối chiếu sâu APK: `oec-cs-si-a/b` là cờ trạng thái/chọn nhánh, phiên bản CSSDK là `v10.03.01-ov-android` có thể kèm cấu hình động. `OEC-CS-EGL` xuất phát từ lịch sử trang BTM và thời gian trong app; không phải token tính từ cookie. Phần CSSDK còn gọi `liboecsec_ov.so` qua `CSProxy.a`. Thử thêm các cờ OEC và phiên bản SDK quan sát được cùng token mới vẫn bị `10000`. Chưa phục hồi đầy đủ phần native và không xác định được chính xác tiêu chí server đang chặn. Code nhận diện thêm header `oec-verify` mà APK thực sự đọc; thay đổi này giúp chẩn đoán, không hoàn tất xác minh.

Đã phân tích tĩnh thêm bản ARM64 `liboecsec_ov.so`, giải mã tên đăng ký JNI và lần từ getter callback tới các nhánh native. Chưa phục hồi được toàn bộ thuật toán xử lý request hoặc bằng chứng xác minh hợp lệ. Lượt kiểm tra lại đúng một đơn trả HTTP 200, `code=10000`, `oec-verify.subtype=slide`. Không có bản sửa cookie-only đã kiểm chứng thành công cho trường hợp này.

Cập nhật lượt thử sau đó ngày 19/11/2026: cùng client, chỉ gửi `sessionid_ss` làm thông tin xác thực cùng query thiết bị có sẵn, đã đọc thành công một mã đơn từng được xác nhận thuộc tài khoản; ID phản hồi khớp, có 15 khối chi tiết. Không đổi logic xác thực hay thêm chữ ký native trước lần thành công. API cấu hình `libra-va.tiktokv.com/common` thử trước đó trả HTTP 500, chưa lấy được `tk/tkid` từ request đó. Kết quả này xác nhận khả năng đọc một đơn tại thời điểm thử, không xác nhận đã xử lý CAPTCHA hay ổn định lâu dài. Chế độ mới `one-detail` được kiểm thử mô phỏng việc chọn một mã và dừng; lượt API thật dùng mã đã có để giới hạn dữ liệu đọc.

Kiểm tra ổn định tiếp theo: chạy `one-detail` 5 lượt, nghỉ 20 giây giữa các lượt; 3 lượt khởi chạy CLI mới và 2 lượt dùng chung HTTP client. Cả 5 lượt đều lấy được cùng một đơn và 15 khối chi tiết. Ở hai lượt có ghi quan sát từng request, cả API danh sách và chi tiết đều HTTP 200/code 0. Không thêm header ký native hoặc X-Tt-Token. Đây là kết quả của đợt thử ngắn, chưa xác định được tiêu chí máy chủ bật/tắt xác minh và chưa bảo đảm truy cập lâu dài. Hiện `python main.py` mặc định chạy đúng chế độ một đơn; dùng `--action all` khi thực sự cần đầy đủ dữ liệu.

Code dừng khi gặp `10000`, trả `verification_required`, giữ dữ liệu đã lấy ở chế độ `all`. Bạn hoàn tất xác minh hợp lệ trong app rồi chạy `--resume`. Code không giải CAPTCHA, giả mạo kết quả xác minh hay báo thành công khi bị chặn.

`device_context.json` chứa ngữ cảnh app/thiết bị đã bắt từ máy thử nghiệm của bạn; không chứa cookie/token. Vì API vẫn cần ngữ cảnh này, đây không phải khẳng định mọi cookie đều chạy ổn định trên mọi thiết bị chỉ với một URL trống query. Có thể cần cập nhật cấu hình khi TikTok thay đổi API hoặc trạng thái thiết bị.

Số điện thoại từ API hồ sơ có thể bị che. Số điện thoại trong địa chỉ là thông tin người nhận, không tự coi là số đăng nhập tài khoản. Email rỗng được giữ rỗng, không suy đoán.

Không có API đặt hàng, hủy, hoàn tiền, nhận voucher hoặc đánh giá trong bộ code.

## Kiểm tra không gọi mạng

```powershell
python -m unittest -v test_client.py
```
