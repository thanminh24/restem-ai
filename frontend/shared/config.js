/* =========================================
   ReSTEM AI — Mẫu cấu hình (KHÔNG chứa key thật)
   =========================================
   Chỉ Firebase Web identifiers được phép có mặt ở frontend. Các credential
   dịch vụ phải đặt trong backend environment, không sao chép vào config.js.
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

/* ---------- Server nhận diện vật liệu (YOLO) ----------
   Endpoint đầy đủ dùng trong app là `${DETECT_API_BASE}/predict/`. */
export const DETECT_API_BASE = 'https://YOUR-DETECT-SERVER';

/* ---------- Backend ReSTEM AI (/api/v1/*) ----------
   Chuỗi rỗng = gọi cùng origin: nginx đã proxy `/api/` sang container backend
   (xem frontend/nginx-site.conf), nên bản triển khai thật cứ để rỗng.
   Chạy dev với frontend và backend khác cổng thì đặt 'http://localhost:8000'.
   KHÔNG có key nào ở đây: backend xác thực bằng Firebase ID token của người
   đang đăng nhập, do shared/api.js tự gắn. */
const LOCAL_DEV_HOSTS = new Set(['localhost', '127.0.0.1']);
export const API_BASE = (
    typeof window !== 'undefined'
    && LOCAL_DEV_HOSTS.has(window.location.hostname)
    && window.location.port === '5173'
) ? 'http://127.0.0.1:8000' : '';
