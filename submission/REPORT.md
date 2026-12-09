# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock` cho toàn bộ core (dev, propose, val v0/v1, smoke), model ghi trong trace là `qwen/qwen3-coder-30b-a3b-instruct`, seed 2311, 0 USD, không gọi mạng. Chạy bằng Python 3.12.16 trong WSL2 Ubuntu trên Windows 11, vì trên Windows `tools/gen_tasks.py` ghi tệp với xuống dòng CRLF nên preflight báo `task_hashes_ok: false` dù dữ liệu tác vụ vẫn đúng. Không sửa tệp frozen nào. |
| Lý do chọn ngưỡng trước val | Khóa ở CP2, trước khi có ứng viên và trước mọi lượt val. `min_net_gain` = 4 (b − c ≥ 4, tức +10 pp trên 40 cặp): nhỏ hơn thì dễ là nhiễu khi chỉ có 40 mẫu. `max_broken` = 2: cho phép tối đa 2 bài bị làm hỏng để tăng ròng không che lỗi hồi quy diện rộng. `max_protected_broken` = 0 và `max_critical` = 0 (cố định): không được làm hỏng bài quan trọng hay gây lỗi chạy. `max_token_increase_pct` = 20: thay đổi là nối thêm vài câu vào prompt nên chi phí tăng phải nhỏ; trên 20 % là dấu hiệu "cải thiện" bằng cách nhồi context. `require_significance` = false, `alpha` = 0,10: với n = 40, McNemar exact thiếu lực thống kê nên chỉ báo p và CI, không dùng p làm điều kiện chặn. `smoke_required` = 3 (cố định). |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không. Ứng viên sinh bằng `python run.py propose` từ `submission/idea.json` (mock nối `lesson` vào cuối prompt v0), `used_example: false`, `edited_by_human: false`. Sau khi xem kết quả val, không sửa ứng viên, PREREG hay lock. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | eb2fcc56e3699e07521994bdd955a8a3a5bfcb3537e772e3297e03c479659370 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 20 pp |
| Dự đoán Δtoken | 13 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 16 / 8 / 4 / 12 |
| Hồi quy protected | 1 |
| Δpass | 10,00 pp |
| McNemar exact p | 0,3877 |
| Khoảng tin cậy 90 % | -5,00 đến 25,00 pp |
| Δtoken | 11,75 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Ở dev, v0 đạt 9/20. Mọi bài trượt đều qua test visible nhưng trượt event `evaluator` ở một ca biên. Ba cụm ≥ 3 bài đều thuộc các họ mà prompt v0 **không** có quy tắc riêng (prompt có quy tắc cho paginate, timestamp, money, name, settings). Mỗi câu nối thêm lấy từ issue dev. (1) *"Chunk: keep the final partial batch; reject empty input or size <= 0."*: dev-chunk-50ce085b3a, dev-chunk-5a0b7d48d0, dev-chunk-f227677edf. Issue ghi "keep the final partial batch. Reject empty input and nonpositive size"; source dùng `range(0, len(items)-size+1, size)` nên mất batch cuối; evaluator trượt tag `edge_empty`. (2) *"Dedupe: keep first occurrences in encounter order; accept list items."*: dev-dedupe-0ca8583033, dev-dedupe-8b4a15e2ea, dev-dedupe-d3da4beb4a. Issue ghi "Keep the first occurrence of each item in encounter order. Accept lists as items"; source dùng `sorted(set(items))` nên mất thứ tự và lỗi với phần tử list; trượt tag `edge_order`. (3) *"Moving average: reject window <= 0 or longer than the input, even when empty."*: dev-moving-average-67f4d2b7bd, dev-moving-average-e03ee8f35c, dev-moving-average-fb26dc304b. Issue ghi "Reject a nonpositive window and a window longer than the input, including empty input"; source dùng `range(len(items)-window)` nên thiếu cửa sổ cuối và không kiểm window; trượt tag `edge_window`. `target_cluster` là `chunk:edge_empty`. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | **REJECT**, `gate` thoát mã 1; chạy lại gate ra cùng JSON. Hai ngưỡng bị vi phạm: (1) c = 4 > `max_broken` = 2; (2) c_protected = 1 > `max_protected_broken` = 0 (val-normalize-name-3840694b19). Các ngưỡng còn lại đạt: b − c = 8 − 4 = 4 ≥ `min_net_gain` = 4 (đúng bằng ngưỡng); critical = 0 ≤ 0; Δtoken = 11,75 % ≤ 20 %; `require_significance` = false nên p = 0,3877 chỉ để báo cáo, CI 90 % [−5; 25] pp vẫn chứa 0. Bằng chứng hợp lệ (đủ 40 cặp, hash khớp lock), không phải ERROR. Theo bảng CP5, không release, `ACTIVE` giữ v0; rollback-drill đạt (smoke 3/3, state khôi phục, snapshot v2 schema sai bị chặn). |
| Δpass và Δtoken: dự đoán so với đo thật | Δpass: dự đoán +20 pp, đo được +10 pp (v0 20/40 → v1 24/40). Phần cải thiện thô b = 8 (+20 pp) gần đúng dự đoán, nhưng dự đoán bỏ qua hồi quy: c = 4 kéo tăng ròng xuống một nửa. Dự đoán cũng sai về **nơi** cải thiện xảy ra: chỉ dedupe tăng (0/5 → 4/5), còn chunk và moving_average vẫn 0/5 → 0/5. Δtoken: dự đoán +13 %, đo được +11,75 % (466,55 → 521,375 token/tác vụ). Khá sát, vì chi phí chủ yếu là độ dài phần nối thêm vào prompt, ước lượng được trước. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | 12 flip. **b = 8**: dedupe 4 (`edge_order` → đạt; gồm val-dedupe-461eceb584 protected, val-dedupe-3c9820757d, val-dedupe-74750e9483, val-dedupe-830cba7bf4), khớp câu (2); merge_config 1 (val-merge-config-ab1d9cd77f, `edge_none`), parse_ts 1 (val-parse-ts-8ddd7cdd5c, `edge_tz`), round_money 1 (val-round-money-a9c0827bec, `edge_rounding`), paginate 1 (val-paginate-2f5a39369a, `edge_bounds`). Bốn bài này thuộc họ không được nhắc trong lesson, nên đây là tác động gián tiếp hoặc nhiễu chứ không phải do quy tắc mới. **c = 4**: normalize_name 2 (val-normalize-name-3840694b19 **protected**, val-normalize-name-95239f00a4: đạt → trượt `edge_unicode`), paginate 2 (val-paginate-5fb5a41903, val-paginate-f342dc4d55: đạt → trượt `edge_bounds`). Cả bốn hồi quy rơi vào họ **đã có** quy tắc trong prompt v0. Giả thuyết (chưa kiểm chứng): dòng mới nối ở cuối prompt làm loãng hoặc lấn các quy tắc cũ về name và pagination. Cụm mục tiêu `chunk:edge_empty` không chuyển sang val (0/5 → 0/5), moving_average cũng vậy: câu (1) và (3) viết quá nén (ký hiệu `<= 0`) có thể không kích hoạt được hành vi sửa. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | n = 40, mỗi họ chỉ 5 bài, 8 bài protected: một flip đã là 2,5 pp, nên CI 90 % rất rộng ([−5; 25] pp) và p = 0,39. Kết luận theo từng họ (ví dụ dedupe +4) chỉ dựa trên 5 cặp. Lần này chỉ thử **một** ứng viên và khóa trước val, nên chưa có thiên lệch chọn ứng viên. Nếu thử nhiều ứng viên rồi lấy bản val tốt nhất thì val không còn độc lập (winner's curse), phải đo lại trên tập riêng. Mock là model mô phỏng phản ứng theo từ khóa, nên mức tác động không chắc giữ nguyên ở model thật. Flip ở các họ không liên quan cho thấy độ nhạy với thay đổi prompt mà 40 cặp không tách được khỏi nhiễu. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | CHƯA ĐO. Giảng viên đo held-out sau freeze (FREEZE ở commit 93cdff9, `ACTIVE` = v0) trên cả v0 và ứng viên đã khóa. |
| Bước tiếp theo và cách kiểm chứng | Vì REJECT: giữ v0 (đã làm). Vòng sau bắt đầu lại từ v0 trên workspace hoặc nhánh mới, dùng cùng PREREG và khóa mới trước val. (1) Tách thay đổi: một ứng viên chỉ chứa quy tắc dedupe (tín hiệu dương duy nhất, 0/5 → 4/5), đặt trong `skills/dedupe.md` thay vì nối vào cuối prompt, để không chen vào quy tắc pagination/name. (2) Viết lại câu chunk và moving average bằng câu đầy đủ theo đúng chữ trong issue dev (không viết tắt bằng ký hiệu), rồi thử trên dev trước (`dev --version v1` phải tăng ở cụm chunk) mới khóa. (3) Kiểm chứng: val ghép cặp phải có c_protected = 0, c ≤ 2, Δtoken ≤ 20 %; xem riêng hai họ normalize_name và paginate để xác nhận hồi quy biến mất. Sau đó đo một lần trên tập riêng (val_b hoặc held-out) để tránh chọn theo val. |
