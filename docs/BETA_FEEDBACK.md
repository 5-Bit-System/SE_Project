# Báo lỗi beta

- Sinh viên đã đăng nhập: bấm icon ở góc phải, điền mô tả và gửi tối đa 3 ảnh PNG/JPEG/WebP (5 MB mỗi ảnh). Báo cáo chỉ ghi nhận trang được mở; không đính kèm tự động hồ sơ, bảng điểm hay lịch sử chat.
- Admin: vào **Báo lỗi beta**, chọn báo cáo, xem ảnh ngay dưới mô tả và chỉnh trạng thái. Link ảnh cũng yêu cầu phiên admin hợp lệ.
- Đặt biến môi trường ứng dụng **BETA_FEEDBACK_ENABLED=false** để tạm ngừng nhận báo cáo. Admin vẫn có thể xử lý báo cáo đã nhận.
- Migration HUS bổ sung hai bảng. Rollback từ bản beta đầu tiên giữ nguyên các bản ghi và chỉ trả revision về bản trước; nâng cấp lại không ghi đè các bảng beta.
