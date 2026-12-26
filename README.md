# Phim3D Bot

Bot Telegram nhận link video, hỏi bạn tạo phim mới hay cập nhật phim cũ, rồi ghi job vào MongoDB.
Bot không tải video. Crawler trên máy bạn tự lấy job về tải khi được bật.

## Cách dùng

1. Share link video vào bot. Bot đọc tiêu đề và hỏi: phim mới hay phim cũ?
2. **Cập nhật phim cũ**: chọn phim trong danh sách (có tìm theo tên). Bot hỏi link này là tập tiếp theo của phần mới nhất
   hay tập 1 của phần kế tiếp, bạn chọn thì bot mới thêm job.
3. **Tạo phim mới**: xác nhận tên, hoặc bấm Sửa tên. Bot tạo phim và job phần 1 tập 1.
4. Nhầm thì bấm **Huỷ job này**, khi crawler chưa bắt đầu tải. Phim vừa tạo nhầm cũng được xoá theo.

Không đọc được tiêu đề (video riêng tư, Facebook chặn) thì bot nhờ bạn gõ tên, các bước còn lại như cũ.

Số tập tiếp theo tính ở phần mới nhất của phim, sau tập lớn nhất trong cả các tập đã có lẫn các job chưa huỷ.
Ví dụ phim đang có đến phần 1 tập 12, bot đưa ra 2 nút: **Phần 1, tập 13** và **Phần 2, tập 1**. Chọn phần 2 rồi thì
các link sau nối tiếp vào phần 2, kể cả khi crawler chưa tải tập đầu.

## Deploy lên Render

1. Nhắn [@BotFather](https://t.me/BotFather), gửi `/newbot`, làm theo hướng dẫn để lấy token.
2. Push thư mục này lên một repo GitHub.
3. Render Dashboard, **New**, **Blueprint**, chọn repo. Render hỏi 3 giá trị:
   - `TELEGRAM_BOT_TOKEN`: token ở bước 1.
   - `ALLOWED_USER_IDS`: ID Telegram của bạn. Chưa biết thì nhập `0`, làm tiếp bước 5.
   - `MONGODB_URI`: giống web phim và crawler.
4. Deploy xong, mở `https://<tên-service>.onrender.com/health`. Đúng thì thấy `"mongodb": true, "webhook": true`.

5. Nếu đã nhập `0`: nhắn cho bot một tin, bot trả lời ID của bạn. Vào service, mục **Environment**, sửa `ALLOWED_USER_IDS`
   thành số đó rồi lưu và deploy lại. Khi chưa làm bước này, bot không ghi gì vào database.

MongoDB Atlas phải cho phép IP của Render (Network Access), giống web phim.

## Chạy trên máy

Copy `.env.example` thành `.env`, điền, rồi chạy `run-bot.bat`. Cách này cũng dùng được khi Facebook chặn máy chủ Render.

Trong lúc chạy trên máy, bản trên Render tạm không nhận tin. Tắt bằng Ctrl+C thì bot đặt lại như cũ. Nếu lỡ đóng thẳng
cửa sổ, vào Render bấm **Manual Deploy**, **Restart service** để bản trên Render nhận tin trở lại.

## Dữ liệu trong MongoDB

- Ghi `movies`, `counters`, `jobs` đúng cấu trúc crawler đang dùng. Job của bot có thêm `source_key` (ID video, để báo link trùng).
- `bot_sessions`: các link đang hỏi, tự xoá sau 7 ngày. `bot_updates`: chống xử lý 2 lần một tin, tự xoá sau 2 ngày.

## Kiểm thử

Cần một MongoDB để thử. Test tạo database riêng tên ngẫu nhiên và xoá sau khi xong.

```
pip install pytest
set TEST_MONGODB_URI=mongodb://localhost:27017
python -m pytest
```
