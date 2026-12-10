export const TOKEN_KEY = 'cvjd.accessToken';
const base = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '');
export class ApiError extends Error {
  constructor(public status: number, public code: string, public issues: {path:(string|number)[];type:string}[] = []) { super(code); }
}
export async function request<T>(path: string, options: RequestInit & {public?: boolean; blob?: boolean; token?: string} = {}): Promise<T> {
  const {public: isPublic, blob, token: explicitToken, ...init} = options;
  const token = isPublic ? null : explicitToken ?? sessionStorage.getItem(TOKEN_KEY);
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData)) headers.set('Content-Type', 'application/json');
  if (token) headers.set('Authorization', `Bearer ${token}`);
  let response: Response;
  try { response = await fetch(`${base}${path}`, {...init, headers}); }
  catch (error) { if (error instanceof DOMException && error.name === 'AbortError') throw error; throw new ApiError(0, 'NETWORK_ERROR'); }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const code = typeof body?.error?.code === 'string' ? body.error.code : 'HTTP_ERROR';
    // An old in-flight request must never clear a newer login.
    if ((response.status === 401 || code === 'ACCOUNT_NOT_APPROVED') && token && sessionStorage.getItem(TOKEN_KEY) === token) {
      sessionStorage.removeItem(TOKEN_KEY); window.dispatchEvent(new Event('cvjd:unauthorized'));
    }
    throw new ApiError(response.status, code, Array.isArray(body?.error?.issues)?body.error.issues:[]);
  }
  if (blob) return await response.blob() as T;
  return response.status === 204 ? undefined as T : await response.json();
}
export const json = (value: unknown) => JSON.stringify(value);

const messages: Record<string, string> = {
  UPDATE_TOKEN_REQUIRED: 'Cần mã nộp lại CV đã cấp khi nộp lần đầu. Liên hệ nhà tuyển dụng nếu đã mất mã.',
  INVALID_UPDATE_TOKEN: 'Mã nộp lại CV chưa đúng định dạng.',
  RATE_LIMITED: 'Bạn đã gửi quá nhiều yêu cầu. Vui lòng chờ rồi thử lại.',
  PROCESSING_CAPACITY: 'Hệ thống đang xử lý nhiều hồ sơ. Vui lòng thử lại sau.',
  LIMIT_SERVICE_UNAVAILABLE: 'Hệ thống chưa sẵn sàng tiếp nhận yêu cầu. Vui lòng thử lại sau.',
  REQUEST_TOO_LARGE: 'Yêu cầu vượt quá dung lượng cho phép.',

  CURRENT_PASSWORD_INVALID: 'Mật khẩu hiện tại chưa đúng. Vui lòng kiểm tra lại.',
  COMPANY_NOT_FOUND: 'Mã công ty không hợp lệ hoặc công ty chưa được phê duyệt.',
  COMPANY_CODE_CONFLICT: 'Chưa thể cấp mã công ty. Vui lòng thử lại.',
  REGISTRATION_NOT_FOUND: 'Không tìm thấy yêu cầu. Hãy kiểm tra liên kết theo dõi riêng.',
  TAXONOMY_DEFAULT_UNAVAILABLE: 'Chưa có đúng một từ điển thuật ngữ mặc định đã công bố. Liên hệ quản trị viên.',
  TAXONOMY_BUSY: 'Từ điển thuật ngữ đang được cập nhật. Vui lòng thử lại sau.',
  DRAFT_ALREADY_EXISTS: 'Cần công bố hoặc hủy bản nháp đang mở trước khi tạo bản nháp mới.',
  IMMUTABLE_TAXONOMY: 'Bản lưu đã công bố chỉ đọc. Sao chép thành bản nháp mới để chỉnh sửa.',
  NEW_ID_REQUIRED: 'Nếu ý nghĩa thay đổi, hãy tạo khái niệm mới. Chỉ giữ ID khi ý nghĩa không đổi.',
  INVALID_TAXONOMY: 'Từ điển thuật ngữ chưa hợp lệ. Kiểm tra tên chuẩn/tên đồng nghĩa trùng, loại khái niệm và nhóm.',
  MINOR_VERSION_REQUIRED: 'Thay đổi tập khái niệm cần tăng phiên bản phụ hoặc chính, không dùng bản vá.',
  INCOMPLETE_CLONE: 'Sao chép chưa hoàn tất. Hủy bản nháp này rồi tạo lại.',
  INCOMPLETE_MUTATION: 'Lần cập nhật bản nháp chưa hoàn tất. Cần sửa hoặc hủy trước khi công bố.',
  INVALID_RELATION: 'Quan hệ đang trỏ tới khái niệm không tồn tại trong bản lưu.',
  INVALID_CREDENTIALS: 'Email hoặc mật khẩu không đúng.', ACCOUNT_NOT_APPROVED: 'Tài khoản chưa được duyệt hoặc đã bị vô hiệu hóa.',
  OFFLINE_RECOVERY_REQUIRED: 'Hồ sơ đã được xử lý một phần. Vui lòng liên hệ quản trị viên để kiểm tra, không gửi lại từ đầu.',
  PASSWORD_CHANGE_REQUIRED: 'Bạn phải đổi mật khẩu tạm trước khi sử dụng hệ thống.',
  PASSWORD_UNCHANGED: 'Mật khẩu mới phải khác mật khẩu hiện tại.',
  COMPANY_ALREADY_REGISTERED: 'Mã số thuế đã có công ty đăng ký hoặc đang chờ duyệt.',
  PROVISIONING_INCOMPLETE: 'Tạo tài khoản công ty chưa hoàn tất. Cần kiểm tra theo mã nội bộ; không duyệt lại mù quáng.',
  PRIMARY_TRANSFER_REQUIRED: 'Cần chuyển quyền quản lý trước khi vô hiệu hóa tài khoản này.',
  INVALID_MANAGER: 'Chọn tài khoản đã được duyệt, cùng công ty và đã hoàn tất thiết lập mật khẩu.',
  EMAIL_EXISTS: 'Email đã được đăng ký.',
  APPLICATION_INCOMPLETE: 'Lần nộp hồ sơ đầu tiên bị gián đoạn. Ứng viên có thể nộp lại lần đầu để nhận mã riêng.',
  RANKING_NOT_READY: 'Bảng xếp hạng chưa sẵn sàng. Kiểm tra thông báo của việc làm để biết nguyên nhân.', RANKING_STATE_CONFLICT: 'Kết quả đang thay đổi. Vui lòng tải lại.',
  TAXONOMY_VERSION_CONFLICT: 'Dữ liệu chưa tương thích với phiên bản từ điển thuật ngữ. Kết quả chưa sẵn sàng; liên hệ quản trị viên.',
  JOB_NOT_AVAILABLE: 'Tin tuyển dụng hiện không nhận hồ sơ.', NETWORK_ERROR: 'Không thể kết nối. Kiểm tra mạng và thử lại.',
  CONFIRMATION_REQUIRED: 'Cần xác nhận bản diễn giải trước khi công bố.', IMMUTABLE_VERSION: 'Phiên bản này chỉ được xem. Tạo phiên bản mới để chỉnh nội dung.',
  AMBIGUOUS_REQUIREMENT: 'Còn biểu thức chưa rõ. Rà soát từng mệnh đề và cây tổng thể trước khi xác nhận.',
  EXPERIENCE_SCOPE_CHOICE_INVALID: 'Số năm không thể thay thế vị trí hoặc lĩnh vực. Dùng Cần tất cả ở nhóm ngoài và nhóm lựa chọn lĩnh vực bên trong.',
  REVIEW_INCOMPLETE: 'Còn mục rà soát bắt buộc chưa được xử lý.',
  INVALID_REFERENCE: 'Một liên kết yêu cầu hoặc đề cập chưa hợp lệ. Kiểm tra các lựa chọn liên kết.',
  INVALID_EVIDENCE: 'Minh chứng chưa khớp nội dung JD gốc. Vui lòng kiểm tra lại bản diễn giải.',
  SCORING_CONFIG_UNAVAILABLE: 'Chưa có cấu hình chấm điểm hiện hành hợp lệ. Liên hệ quản trị viên.',
};
export function errorText(error: unknown) {
  if (!(error instanceof ApiError)) return 'Không thể hoàn tất thao tác. Vui lòng thử lại.';
  return messages[error.code] || ({401: 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.', 403: 'Bạn không có quyền thực hiện thao tác này.', 404: 'Không tìm thấy dữ liệu hoặc dữ liệu không còn khả dụng.', 409: 'Trạng thái dữ liệu chưa cho phép thao tác. Tải lại và kiểm tra các mục cần rà soát.', 422: 'Dữ liệu chưa hợp lệ. Kiểm tra các trường nhập và các mục cần rà soát.'}[error.status] || 'Máy chủ chưa thể hoàn tất yêu cầu. Vui lòng thử lại.');
}



