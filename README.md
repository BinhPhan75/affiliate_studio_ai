# AI Animal Affiliate Studio — MVP 0.1

Ứng dụng web quản lý sản xuất video hoạt hình và tiếp thị liên kết. Next.js App Router + TypeScript + Supabase Auth/Postgres/Storage, triển khai Vercel.

## Cài đặt Supabase
1. Tạo project riêng trên https://supabase.com/dashboard.
2. Mở SQL Editor, chạy toàn bộ `supabase/schema.sql` một lần trên database mới.
3. Authentication > Users > Add user: tạo tài khoản email/mật khẩu. Tắt public signup nếu dùng nội bộ. Không cần service-role key.
4. Project Settings/API: lấy Project URL và anon key (hoặc publishable key tương thích).
5. Bucket `studio-media` được tạo private; RLS giới hạn dữ liệu và đường dẫn tệp theo user ID. Các tài khoản không chia sẻ kho trong bản này.

## Chạy local
Node.js 22, chạy `npm install`, sao chép `.env.example` thành `.env.local`, điền URL và anon key, chạy `npm run dev`. Mở http://localhost:3000. Kiểm tra `npm run build` trước khi triển khai.

## GitHub và Vercel
Tạo repo trống private `ai-animal-affiliate-studio` trên GitHub. Trong thư mục chứa mã nguồn:

```bash
git init
git add .
git commit -m "Initial Animal Affiliate Studio MVP"
git branch -M main
git remote add origin https://github.com/BinhPhan75/ai-animal-affiliate-studio.git
git push -u origin main
```

Thay owner nếu dùng tài khoản khác. Vercel > Add New > Project > Import repo > Framework Next.js. Thêm hai biến `NEXT_PUBLIC_SUPABASE_URL` và `NEXT_PUBLIC_SUPABASE_ANON_KEY` cho môi trường Production/Preview theo nhu cầu, Deploy. Không đưa mật khẩu hay service-role key lên GitHub. GitHub Actions có bước kiểm tra build. File lock chưa được tạo vì môi trường tạo mã không truy cập được npm registry; sau lần npm install đầu tiên nên commit package-lock.json và chuyển CI sang npm ci.

## Quy trình thử nghiệm
1. Đăng nhập. Kho nhân vật: tạo MON001, LIO001; nhập mô tả, giọng nói, tải ảnh tham chiếu với action/expression/angle, duyệt ảnh.
2. Dự án video: tạo dự án, nhập URL YouTube, phân tích Gemini, quyền sử dụng, sản phẩm và link affiliate. Lưu rồi chọn dự án trong danh sách bên trái.
3. Sao chép prompt ChatGPT, nhập JSON trả về. Phần mềm xác thực trường dữ liệu, mã nhân vật và phân cảnh trùng.
4. Hệ thống xếp hạng ảnh đã duyệt theo action (4), expression (2), angle (1). Nếu không có ảnh khớp hoàn toàn, hiển thị ảnh gần nhất; không tự sinh ảnh. Copy prompt và tải ảnh tham chiếu từ trình duyệt để đưa vào công cụ AI thủ công.
5. Import ảnh, MP4 và audio theo từng scene; duyệt tài nguyên; ghép video bằng công cụ ngoài và import video cuối ở tài nguyên chung.
6. Đăng thủ công lên Facebook, TikTok, YouTube; nhập URL, trạng thái gắn sản phẩm, lượt xem, đơn hàng và hoa hồng đã duyệt. Dashboard cộng số liệu đã nhập và trừ chi phí sản xuất (chưa tính thuế, chi phí chung).

## Giới hạn và kiểm thử cần thực hiện
- Chưa chạy npm install/build thành công do DNS/network bị chặn trong môi trường tạo mã; chưa kiểm thử trình duyệt hay Supabase thực tế. Không coi đây là bản production hoàn thiện.
- Chưa có editor/FFmpeg, API AI, đăng bài tự động, lịch sử phiên bản kịch bản, chia sẻ nhiều người, phân hệ bối cảnh/đạo cụ riêng, đối soát CSV, xóa tài nguyên hoặc quy trình kiểm duyệt bắt buộc. Trạng thái dự án thay đổi thủ công.
- Tệp upload đi trực tiếp từ trình duyệt tới Supabase, giới hạn theo gói Supabase. URL xem tệp ký tạm thời 1 giờ. Chưa hỗ trợ resumable upload hoặc tự dọn tệp mồ côi.
- Kiểm tra RLS bằng hai user riêng: không thấy dữ liệu nhau, không đọc được file của nhau, không gắn asset vào project người khác. Kiểm tra tạo/sửa, import JSON lỗi, upload và đối soát. Kiểm tra bản quyền và quyền tiếp thị trước khi đăng.
