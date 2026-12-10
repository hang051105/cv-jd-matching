// Labels only: API enum values and persisted data are not translated.
const labels:Record<string,string>={
  ALL:'Tất cả',
  NEW:'Mới',VIEWED:'Đã xem',INTERVIEW:'Phỏng vấn',REJECTED:'Từ chối',
  ADMIN:'Quản trị viên',RECRUITER:'Nhà tuyển dụng',PENDING:'Chờ duyệt',APPROVED:'Đã duyệt',DISABLED:'Đã vô hiệu hóa',
  EXTRACTING:'Đang trích xuất',EXTRACTION_FAILED:'Trích xuất thất bại',OPEN:'Đang tuyển',CLOSED:'Đã đóng',DRAFT:'Bản nháp',VALIDATED:'Đã kiểm tra',PUBLISHED:'Đã công bố',SUPERSEDED:'Đã thay thế',DEPRECATED:'Ngừng sử dụng',DISCARDED:'Đã hủy',
  NEEDS_REVIEW:'Cần rà soát',CONFIRMED:'Đã xác nhận',SUBMITTED:'Đã tiếp nhận',PROCESSING:'Đang xử lý',PROCESSED:'Đã xử lý',FAILED:'Xử lý thất bại',NEEDS_RESUBMISSION:'Cần nộp lại CV — chưa xếp hạng',
  ACCEPT:'Chấp nhận',NEEDS_FIX:'Cần chỉnh sửa',REJECT:'Từ chối',HIGH:'Cao',NORMAL:'Bình thường',LOW:'Thấp',TEXT:'Văn bản',FILE:'Tệp tải lên',
  CAPABILITY:'Năng lực / điều kiện cần phân loại',
  TECHNICAL_SKILL:'Kỹ năng chuyên môn',SOFT_SKILL:'Kỹ năng mềm',ROLE:'Vai trò',INDUSTRY:'Lĩnh vực',MAJOR:'Chuyên ngành',DEGREE:'Trình độ',CERTIFICATION:'Chứng chỉ',LANGUAGE:'Ngoại ngữ',
  RELATED_TO:'Có liên quan',SPECIALIZATION_OF:'Chuyên biệt của',PARENT_OF:'Khái niệm cha của',EQUIVALENT_TO:'Tương đương',
  BACKEND:'Phát triển phía máy chủ',FRONTEND:'Phát triển giao diện',FULLSTACK:'Phát triển toàn diện',BUSINESS_ANALYST:'Phân tích nghiệp vụ',DATA_ANALYST:'Phân tích dữ liệu',QA_QC_TEST:'Kiểm thử phần mềm',
};
export const labelVi=(value:string)=>labels[value]||value;



