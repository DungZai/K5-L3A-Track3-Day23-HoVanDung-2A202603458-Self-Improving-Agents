# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock`, `qwen/qwen3-coder-30b-a3b-instruct`; không gọi mạng. |
| Lý do chọn ngưỡng trước val | Trên 40 cặp val, yêu cầu tăng ròng ít nhất 4 tác vụ (10 pp) và giới hạn tối đa 2 tác vụ bị làm hỏng; tuyệt đối không làm hỏng bài protected hoặc gây lỗi critical. Giới hạn token tăng 20% để cân bằng lợi ích với chi phí. Tắt significance như cổng loại vì mẫu val nhỏ, nhưng vẫn báo p-value và CI. Ngưỡng được khóa trước khi tạo ứng viên. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không dùng ứng viên mẫu. Ứng viên sinh từ `submission/idea.json`; `edited_by_human=false`. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | ce196e8820d9d5ae8c81d1b1cd7b873698c0cf6bb94679e94741140564ac1983 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 10 pp |
| Dự đoán Δtoken | 8 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 18 / 10 / 2 / 10 |
| Hồi quy protected | 1 |
| Δpass | 20,00 pp |
| McNemar exact p | 0,0386 |
| Khoảng tin cậy 90 % | 7,50 đến 32,50 pp |
| Δtoken | 9,31 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Cụm `chunk:edge_empty` có ba task trượt: `dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf`. Cả ba trace có evaluator `test_result` trượt với `edge_empty`. Issue dev yêu cầu giữ batch cuối chưa đủ kích thước và từ chối input rỗng/kích thước không dương; source dev dùng điểm dừng `len(items)-size+1`, có thể bỏ batch cuối. Bài học thêm vào prompt nêu rõ tiếp tục đến hết input, giữ partial batch và kiểm tra các điều kiện biên. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | `REJECT`. Tăng ròng `b-c=8` đạt ngưỡng 4; `c=2` đạt trần 2; `critical=0`; token tăng 9,31% dưới trần 20%. Nhưng `c_protected=1` vượt ngưỡng 0, nên gate từ chối. `p=0,0386` và CI 90% `[7,50; 32,50]` được báo cáo; significance không phải cổng vì `require_significance=false`. |
| Δpass và Δtoken: dự đoán so với đo thật | Dự đoán Δpass `+10 pp`, đo được `+20 pp` (cao hơn 10 pp). Dự đoán Δtoken `+8%`, đo được `+9,31%` (cao hơn 1,31 điểm phần trăm). |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Có 10 cải thiện b: 5 `chunk`, 1 `merge_config`, 1 `normalize_name`, 1 `paginate`, 1 `parse_ts`, 1 `round_money`. Có 2 hồi quy c: `val-parse-ts-72cdfc2e4b` (`parse_ts`, protected) và `val-round-money-07efdb38e6` (`round_money`). Một hồi quy thuộc protected, khiến gate REJECT. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Val có 40 tác vụ tổng hợp, nên ước lượng còn bất định; CI 90% rộng từ 7,50 đến 32,50 pp. Chỉ có một ứng viên được đo trong workspace này, nhưng việc xem val vẫn có thể ảnh hưởng lựa chọn tiếp theo. Không dùng val để sửa ứng viên đã khóa. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | CHƯA ĐO. Giảng viên sẽ đo held-out sau freeze trên cả v0 và ứng viên đã khóa. |
| Bước tiếp theo và cách kiểm chứng | Giữ `ACTIVE=v0`. Trên workspace mới, phân tích hồi quy protected theo bằng chứng dev, tạo và khóa một ứng viên mới cùng PREREG trước khi đo; sau đó kiểm tra trên held-out độc lập. Không sửa ứng viên v1 đã khóa trong workspace này. |
