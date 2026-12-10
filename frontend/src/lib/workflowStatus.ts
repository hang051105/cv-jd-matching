export function workflowStatus(code: string): string {
  const messages: Record<string, string> = {
    UNSUPPORTED_SCORING_CONSTRAINT: 'Yêu cầu định lượng này chưa được hỗ trợ chấm điểm. Bản nháp vẫn được giữ; hãy viết lại đúng ý định hoặc chủ động chuyển điều kiện thành thông tin không chấm điểm.',
    UNSUPPORTED_SCORING_SCOPE: 'Phạm vi yêu cầu này chưa được biểu diễn đúng để chấm điểm. Hãy làm rõ phạm vi hoặc chuyển điều kiện thành thông tin không chấm điểm trước khi công bố.',
    PUBLICATION_RECOVERY_REQUIRED: 'Lần công bố trước chưa hoàn tất. Cần phục hồi đúng phiên bản đã lưu trước khi công bố hoặc đổi cấu hình tiếp.',
    MATCHING_POLICY_UPGRADE_REQUIRED: 'Kết quả đang dùng phiên bản xử lý cũ. Cần tạo kết quả mới trước khi chấm điểm lại; dữ liệu lịch sử vẫn được giữ.',
    AMBIGUOUS_REQUIREMENT: 'Không thể lập bảng xếp hạng vì yêu cầu trong JD chưa rõ nghĩa. Dữ liệu và hồ sơ lịch sử vẫn được giữ nguyên. Nếu cần kết quả mới, hãy tạo phiên bản JD với yêu cầu rõ ràng.',
    TAXONOMY_VERSION_CONFLICT: 'Không thể lập bảng xếp hạng vì JD, CV hoặc kết quả dùng các phiên bản từ điển không tương thích. Dữ liệu lịch sử vẫn được giữ nguyên; cần kiểm tra các phiên bản trước khi xử lý lại.',
    RECOVERY_PENDING: 'Lượt xử lý trước bị gián đoạn. Hệ thống đang kiểm tra dữ liệu đã lưu; bảng xếp hạng chưa sẵn sàng.',
  };
  return messages[code] || 'Quy trình chưa hoàn tất. Cần kiểm tra lỗi xử lý trước khi sử dụng bảng xếp hạng. Mã lỗi: ' + code;
}
