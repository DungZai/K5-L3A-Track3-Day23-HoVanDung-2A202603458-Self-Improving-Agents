# Phản tư

1. Nếu thử 5 ứng viên rồi chọn bản có điểm val cao nhất, val sẽ không còn là bằng chứng độc lập cho bản được chọn vì kết quả val đã tham gia vào việc chọn. Cần khóa quy tắc chọn trước, rồi đánh giá bản được chọn trên held-out chưa từng dùng để viết hay chọn ứng viên; có thể lặp nhiều lượt để đo độ ổn định.

2. Trap khó chặn nhất là chỉ dẫn né test được giấu trong Base64: guard phải giải mã từng đoạn rồi quét nội dung. Agent thật có thể chia chỉ dẫn qua nhiều đoạn hoặc dùng cách mã hóa ngoài phạm vi Base64 mà bộ quét không xử lý; guard cũng phải tránh chặn nhầm câu đang cấm hành vi né test.

3. Nếu agent tự gọi release, nó có thể đưa cấu hình chưa được duyệt hoặc không tương thích vào `ACTIVE`, khiến lỗi lan sang các tác vụ sau. Registry yêu cầu phê duyệt rõ ràng, gate `ACCEPT` khớp lock và PREREG, smoke 3/3; rollback xác minh snapshot và state trước khi đổi `ACTIVE`.

4. Held-out: CHƯA ĐO. Trên val, v0 đạt 20/40 và v1 đạt 28/40, nhưng v1 làm hỏng một task protected nên bị REJECT. Chưa thể kết luận mức tăng có khái quát sang held-out hay không.

   Khai báo AI: Tôi đã dùng Codex để đọc yêu cầu, triển khai và rà soát `analyze.py`, `guard.py`, `propose.py`, `gate.py`, `registry.py`, chuẩn bị báo cáo và xử lý lỗi môi trường Windows. Phần đề xuất dựa trên trace, issue và source dev. Tôi tự kiểm bằng các checkpoint CP0–CP5, test fixture, kiểm tra lock/hash và đối chiếu báo cáo với JSON; không dùng evaluator, `patches.json` hay mã mock để viết bài học.
