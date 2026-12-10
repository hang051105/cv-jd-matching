# CV–JD Matching

Ứng dụng web giúp nhà tuyển dụng đối sánh hồ sơ ứng viên (CV) với mô tả công việc (JD). Hệ thống đọc JD và CV ở dạng PDF/DOCX/văn bản (có OCR tiếng Việt và tiếng Anh), trích xuất tiêu chí kèm minh chứng, chuẩn hóa theo taxonomy kỹ năng, chấm điểm phù hợp trên thang 0–100, xếp hạng ứng viên và giải thích kết quả cho từng tiêu chí.

## 1. Kiến trúc

```text
Trình duyệt
  └── frontend  · React 19 + TypeScript + Vite + Tailwind, phục vụ bằng Nginx (:5173)
        ├── /        → giao diện
        └── /api/*   → backend
                         │
backend · FastAPI, Python 3.11 (:8000)
  ├── document_parser   đọc PDF (PyMuPDF), DOCX (python-docx), OCR (Tesseract vie+eng)
  ├── jd_extractor      tách tiêu chí JD: bắt buộc/ưu tiên, AND/OR, số năm, evidence
  ├── cv_extractor      tách kỹ năng, kinh nghiệm, học vấn, chứng chỉ, ngoại ngữ từ CV
  ├── taxonomy          chuẩn hóa khái niệm theo taxonomy có phiên bản
  ├── semantic          đối sánh ngữ nghĩa bằng paraphrase-multilingual-MiniLM-L12-v2
  ├── matching/scoring  đối sánh từng tiêu chí, tính điểm theo trọng số
  ├── ranking           xếp hạng ứng viên theo JD
  ├── explanation       điểm mạnh, điểm thiếu, câu hỏi gợi ý phỏng vấn
  └── processing        hàng đợi xử lý nền (tiến trình riêng, có timeout)
        │
        ├── MongoDB 8.0 (:27018 trên máy chạy Docker)
        └── ./uploads (tệp CV/JD tải lên)
```

Phiên bản module hiện tại: jd-extractor 3.30.21, cv-extractor 3.10.25, matching 2.35.0, scoring 2.27.1, taxonomy mặc định **4.3.0**, bảng quy đổi ngoại ngữ **1.0.0**.

## 2. Chạy hệ thống bằng Docker (cách được hỗ trợ)

**Yêu cầu:** Docker Desktop hoặc Docker Engine có Compose, Linux containers, CPU x86-64. Lần chạy đầu cần Internet để tải image, thư viện Python/Node, Tesseract và mô hình MiniLM (không nằm trong file ZIP). Các cổng 5173, 8000, 27018 phải còn trống (đổi được trong `.env`).

Mở terminal tại thư mục gốc dự án (thư mục có `compose.yml`).

**Bước 1. Tạo tệp cấu hình**

```powershell
Copy-Item .env.example .env
```

(Linux/macOS: `cp .env.example .env`.) Mở `.env`, điền `JWT_SECRET` là một chuỗi ngẫu nhiên dài ít nhất 32 ký tự. Có thể tạo bằng:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

**Bước 2. Build và khởi động**

```powershell
docker compose up -d --build
```

Lần đầu lâu hơn vì phải tải PyTorch CPU, Tesseract, Node packages và mô hình. Thứ tự khởi động:

1. `mongodb` khởi động và qua healthcheck.
2. `reference-init` chạy một lần: với database mới, nạp taxonomy 4.3.0 và bảng quy đổi ngoại ngữ 1.0.0; nếu database đã có taxonomy mặc định thì giữ nguyên. Khi `SEMANTIC_ENABLED=true`, tải và kiểm tra mô hình MiniLM vào volume cache.
3. `backend` khởi động sau khi `reference-init` hoàn tất.
4. `frontend` khởi động sau khi backend healthy.

Kiểm tra: `docker compose ps` phải thấy `backend` và `frontend` ở trạng thái `healthy`, còn `reference-init` ở trạng thái `exited (0)`.

**Bước 3. Tạo tài khoản quản trị** (lệnh tương tác, hỏi tên, email, mật khẩu)

```powershell
docker compose exec backend python -m scripts.seed_admin
```

**Bước 4. Sử dụng.** Mở <http://127.0.0.1:5173> và đăng nhập bằng tài khoản vừa tạo.

### Luồng demo

1. Ở trang chủ, **đăng ký công ty** (tạo tài khoản người đại diện).
2. Đăng nhập **quản trị viên** → duyệt công ty.
3. Đăng nhập tài khoản **người đại diện** → tạo JD (dán văn bản hoặc tải PDF/DOCX) → rà soát tiêu chí bắt buộc/ưu tiên → xác nhận → công bố.
4. Mở **liên kết ứng tuyển công khai** của JD → nộp CV PDF (tối đa 10 MiB, không cần tài khoản) → nhận mã tra cứu.
5. Quay lại tài khoản tuyển dụng → xem **bảng xếp hạng**, chi tiết điểm từng tiêu chí, CV gốc, minh chứng và câu hỏi gợi ý phỏng vấn; có thể chỉnh trọng số chấm điểm.

## 3. Lệnh thường dùng

| Lệnh | Công dụng |
| --- | --- |
| `docker compose up -d` | Khởi động lại bản đã build |
| `docker compose up -d --build` | Build lại sau khi sửa mã nguồn |
| `docker compose ps` | Trạng thái các dịch vụ |
| `docker compose logs -f backend` | Theo dõi log backend |
| `docker compose logs reference-init` | Kết quả khởi tạo taxonomy và mô hình |
| `docker compose exec -T backend python -m scripts.ocr_runtime_smoke` | Kiểm tra OCR trong container |
| `docker compose exec -T backend python -m scripts.semantic_runtime_smoke` | Kiểm tra mô hình ngữ nghĩa |
| `docker compose down` | Dừng hệ thống, **giữ** dữ liệu |
| `docker compose down -v` | Dừng và **xóa** MongoDB cùng cache mô hình |

MongoDB và cache mô hình nằm trong Docker volume; tệp tải lên nằm ở `UPLOAD_HOST_DIR` (mặc định `./uploads`). Khi sao lưu, giữ MongoDB và thư mục uploads cùng nhau. Chỉ chạy **một** tiến trình backend cho mỗi cặp database/uploads; không scale backend hoặc đặt nhiều worker uvicorn.

Chạy không có Internet sau lần đầu: đặt `SEMANTIC_OFFLINE=true` trong `.env` (mô hình đã nằm trong volume). Tắt đối sánh ngữ nghĩa: `SEMANTIC_ENABLED=false`.

## 4. Địa chỉ kiểm tra và API

| Địa chỉ | Nội dung |
| --- | --- |
| <http://127.0.0.1:5173> | Giao diện web |
| <http://127.0.0.1:8000/docs> | Swagger UI (toàn bộ API) |
| <http://127.0.0.1:8000/health/ready> | Backend và kết nối database |
| <http://127.0.0.1:8000/health/semantic> | Trạng thái mô hình ngữ nghĩa; chờ `READY` trước khi demo |

Nhóm API chính: `auth` (đăng ký/đăng nhập), `company_registration`, `admin` (duyệt công ty, tài khoản, thử lại hồ sơ lỗi), `jobs` / `job_versions` (tạo, rà soát, xác nhận, công bố phiên bản JD, nâng cấp taxonomy), `public` (trang ứng tuyển, nộp CV, tra cứu), `applications` (xếp hạng, chi tiết đối sánh, trạng thái tuyển dụng), `scoring` (cấu hình trọng số), `taxonomy_admin` (quản lý phiên bản taxonomy).

## 5. Tính năng theo vai trò

- **Quản trị viên:** duyệt hoặc từ chối đăng ký công ty, quản lý tài khoản tuyển dụng, quản lý phiên bản taxonomy (thêm/sửa/gộp khái niệm, kiểm tra, công bố, đặt mặc định), duyệt đề xuất khái niệm mới.
- **Nhà tuyển dụng:** nhập JD; hệ thống tự tách tiêu chí, phân loại bắt buộc/ưu tiên (ví dụ mẫu "(… là lợi thế)" tự thành PREFERRED), giữ evidence trích từ JD; người dùng rà soát và công bố. Mỗi lần sửa JD tạo phiên bản mới; công bố phiên bản mới thì hệ thống tự chấm lại.
- **Ứng viên:** nộp CV PDF qua liên kết công khai, tra cứu trạng thái bằng mã tiếp nhận. CV scan đọc không đủ nội dung được giữ ở trạng thái cần nộp lại.
- **Đối sánh và chấm điểm:** theo từng tiêu chí gồm kỹ năng, kinh nghiệm (tính số tháng theo mức độ liên quan của chức danh), học vấn, chứng chỉ, ngoại ngữ (quy đổi IELTS/TOEIC/…); kết hợp khớp trực tiếp, quan hệ taxonomy và ngữ nghĩa có ngưỡng.

## 6. Cấu trúc thư mục

```text
CV_JD_MATCHING/
├── README.md                 Tài liệu này
├── DOCKER_SETUP.md           Ghi chú vận hành Docker chi tiết
├── .env.example              Mẫu cấu hình (sao chép thành .env)
├── compose.yml               Dịch vụ mongodb, reference-init, backend, frontend, test
├── Dockerfile                Image backend (production) và môi trường kiểm thử (test)
├── requirements*.txt         Thư viện Python (runtime / dev / data)
├── pytest.ini
├── app/                      Mã nguồn backend
│   ├── main.py               Điểm khởi động FastAPI
│   ├── api/                  Endpoint
│   ├── core/                 Cấu hình, MongoDB, bảo mật JWT
│   ├── domain/ models/ repositories/ schemas/
│   └── services/             document_parser, jd_extractor, cv_extractor, matching,
│                             scoring, ranking, explanation, semantic, temporal_engine,
│                             processing, workflow, …
├── frontend/                 Giao diện React (src/pages, src/components, src/api), Nginx
├── data/
│   ├── reference/            Bảng quy đổi ngoại ngữ
│   ├── taxonomy_runtime/     Các phiên bản taxonomy (4.3.0 là bản nạp mặc định)
│   ├── config/               Cấu hình pipeline dữ liệu (dùng cho kiểm thử)
│   └── NGUYEN_ATTRIBUTION.md Nguồn dữ liệu taxonomy
├── data_pipeline/            Xây dựng và kiểm tra taxonomy
├── scripts/                  Khởi tạo, seed admin, kiểm tra OCR/semantic, đóng gói,
│                             và các module bộ test import
└── tests/                    unit, integration, fixtures
```

## 7. Kiểm thử

Trong Docker (không cần cài Python/Node trên máy):

```powershell
docker compose --profile test build backend-tests frontend-tests
docker compose --profile test run --rm --no-deps backend-tests
docker compose --profile test run --rm --no-deps frontend-tests
```

Trên máy (chỉ cho kiểm thử và công cụ offline; backend ghi dữ liệu trên Windows không được hỗ trợ), dùng Python 3.11 trong môi trường ảo:

```powershell
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements-data.txt
python -m pytest tests/unit -q -p no:cacheprovider
```

Kết quả test pass chứng minh các ca hồi quy đã kiểm tra vẫn đúng, **không** phải độ chính xác tổng quát. Đo precision/recall cần bộ nhãn độc lập.


## 8. Giới hạn đã biết

- Chất lượng OCR phụ thuộc bản scan; CV ảnh mờ có thể thiếu nội dung.
- JD và kết quả đã lưu giữ nguyên phiên bản bộ trích xuất lúc tạo. Muốn áp bộ trích xuất mới cho JD cũ, tạo phiên bản JD mới, rà soát và công bố lại.
- JD vẫn cần nhà tuyển dụng rà soát trước khi công bố. 
- Ngưỡng đối sánh ngữ nghĩa (`SEMANTIC_MATCH_MIN_SIMILARITY=0.65`) là tạm thời, chưa hiệu chỉnh trên bộ nhãn độc lập.

