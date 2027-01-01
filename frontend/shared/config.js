/* =========================================
   ReSTEM AI — Cấu hình công khai (NGUỒN DUY NHẤT)
   =========================================
   Chỉ Firebase Web identifiers được phép xuất hiện ở đây. Mọi credential
   (ImgBB, Gemini, service account) nằm ở backend environment.
   ========================================= */

/* ---------- Firebase (định danh công khai, không phải secret) ---------- */
export const firebaseConfig = {
    apiKey: 'YOUR_FIREBASE_API_KEY',
    authDomain: 'YOUR_PROJECT.firebaseapp.com',
    projectId: 'YOUR_PROJECT_ID',
    storageBucket: 'YOUR_PROJECT.firebasestorage.app',
    messagingSenderId: 'YOUR_SENDER_ID',
    appId: 'YOUR_APP_ID',
    measurementId: 'YOUR_MEASUREMENT_ID'
};

/* ---------- Gemini ----------
   KHÔNG còn key ở đây. Lời gọi Gemini đã chuyển hẳn về backend
   (POST /api/v1/ai/generate, xem backend/ai/router.py): web tĩnh mà giữ key thì
   key buộc phải nằm trong bundle, ai mở tab Network cũng copy được. Model dùng
   loại nào là do server quyết (backend/shared/config.py). */

/* ---------- Nhận diện vật liệu (YOLO) ----------
   KHÔNG còn hằng số endpoint ở đây. Trình duyệt gọi `detectMaterials()` trong
   shared/api.js -> POST /api/v1/detect; backend mới là bên gọi HF Space.
   Lý do: Space CHỈ chạy YOLO (metadata của nó trả `gemini_available: false`),
   nên phần nhận nhãn vật liệu và kiểm tra an toàn phải chạy ở backend nơi có
   key Gemini. Địa chỉ Space nằm ở DETECTION_HOSTED_URL trong .env phía server.
   Đừng thêm lại hằng số URL vào đây — đó là đường quay lại lời gọi thẳng từ
   trình duyệt, vốn bỏ qua đăng nhập, giới hạn tần suất và cổng an toàn. */

/* ---------- Backend ReSTEM AI (/api/v1/*) ----------
   Chuỗi rỗng = gọi cùng origin: nginx đã proxy `/api/` sang container backend
   (xem frontend/nginx-site.conf), nên bản triển khai thật cứ để rỗng.
   Chạy dev với frontend và backend khác cổng thì đặt 'http://localhost:8000'.
   KHÔNG có key nào ở đây: backend xác thực bằng Firebase ID token của người
   đang đăng nhập, do shared/api.js tự gắn — đây chính là hướng đi mà phần
   cảnh báo đầu file nói tới, dời lời gọi có key ra sau server. */
const LOCAL_DEV_HOSTS = new Set(['localhost', '127.0.0.1']);
export const API_BASE = (
    typeof window !== 'undefined'
    && LOCAL_DEV_HOSTS.has(window.location.hostname)
    && window.location.port === '5173'
) ? 'http://127.0.0.1:8000' : '';
