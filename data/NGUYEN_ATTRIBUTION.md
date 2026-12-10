# Ghi nguồn dữ liệu taxonomy (Nguyen, 2023)

## Nguồn

Một phần taxonomy kỹ năng và chức danh của hệ thống được dựng từ bộ dữ liệu:

> Nguyen, Hien (2023). *Dataset for Intelligent Searching System on Resumes and Legal documents*. Figshare, phiên bản 1. DOI: [10.6084/m9.figshare.24818709.v1](https://doi.org/10.6084/m9.figshare.24818709.v1)

- Trang gốc: <https://figshare.com/articles/dataset/Dataset_for_Intelligent_Searching_System_on_Resumes_and_Legal_documents/24818709/1>
- Ngày công bố bộ dữ liệu: 15/12/2023. Bài báo đi kèm xuất bản năm 2024; trích dẫn bộ dữ liệu vẫn ghi năm 2023.
- Thông tin trên được đối chiếu với metadata phiên bản 1 qua Figshare API ngày 08/10/2026.

## Giấy phép

Bộ dữ liệu gốc được phát hành theo giấy phép [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/). Giấy phép cho phép sao chép, chỉnh sửa và phân phối lại, với điều kiện ghi nguồn, kèm liên kết giấy phép và nêu rõ các thay đổi. File này đáp ứng các điều kiện đó.

## Phần của dự án dùng dữ liệu này

Các file `data/taxonomy_runtime/taxonomy_v*.json` là taxonomy dẫn xuất. Chúng không phải bản sao nguyên vẹn của bộ dữ liệu gốc. Bản nộp không chứa văn bản JD/CV gốc của bộ dữ liệu.

## Các thay đổi so với dữ liệu gốc

- Chọn các thuật ngữ nghề nghiệp phù hợp phạm vi hệ thống.
- Chuẩn hóa văn bản và alias, gộp các mục trùng.
- Phân nhóm theo chức năng, bổ sung quan hệ liên kết trực tiếp và phân cấp họ công nghệ đã rà soát.
- Phiên bản 3.2.0: sửa alias CI mơ hồ, bỏ liên kết lĩnh vực không liên quan, bỏ nhiễu dấu câu, sửa tên vai trò Business Analyst.
- Từ phiên bản 3.3.0 đến 4.3.0: tiếp tục bổ sung khái niệm, alias và quan hệ qua các đợt rà soát của dự án.


