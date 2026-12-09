# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | _(điền)_ |
| Lý do chọn ngưỡng trước val | Khóa ở CP2, trước khi có ứng viên và trước mọi lượt val. `min_net_gain` = 4 (b − c ≥ 4, tức +10 pp trên 40 cặp): nhỏ hơn thì dễ là nhiễu khi chỉ có 40 mẫu. `max_broken` = 2: cho phép tối đa 2 bài bị làm hỏng để tăng ròng không che lỗi hồi quy diện rộng. `max_protected_broken` = 0 và `max_critical` = 0 (cố định): không được làm hỏng bài quan trọng hay gây lỗi chạy. `max_token_increase_pct` = 20: thay đổi là nối thêm vài câu vào prompt nên chi phí tăng phải nhỏ; trên 20 % là dấu hiệu "cải thiện" bằng cách nhồi context. `require_significance` = false, `alpha` = 0,10: với n = 40, McNemar exact thiếu lực thống kê nên chỉ báo p và CI, không dùng p làm điều kiện chặn. `smoke_required` = 3 (cố định). |
| Có dùng ứng viên mẫu hoặc sửa tay không | _(điền)_ |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Cấu hình khóa, ứng viên và cụm dev | _(điền)_ |
| Dự đoán, bảng ghép cặp và thống kê | _(điền)_ |
| Token, quyết định và rollback | _(điền)_ |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | _(điền)_ |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | _(điền)_ |
| Δpass và Δtoken: dự đoán so với đo thật | _(điền)_ |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | _(điền)_ |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | _(điền)_ |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | _(điền)_ |
| Bước tiếp theo và cách kiểm chứng | _(điền)_ |
