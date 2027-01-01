/* =========================================
   ReSTEM AI — Hằng số dùng chung
   =========================================
   Trước đây các hằng số này bị copy 2–3 bản ở community/admin/detect và đã
   trôi lệch nhau (admin dùng bộ key vật liệu khác hẳn, nên dự án admin tạo ra
   không bao giờ khớp được với kết quả nhận diện). Giờ chỉ còn 1 bản.
   ========================================= */

/* Danh sách admin. Đây chỉ để ĐIỀU KHIỂN GIAO DIỆN (ẩn/hiện nút).
   Quyền thật sự do isAdmin() trong firestore.rules quyết định — sửa cả hai nơi
   khi thêm admin mới. */
export const ADMIN_EMAILS = ['admin@example.com'];

export const isAdminEmail = (email) => !!email && ADMIN_EMAILS.includes(email);

/* Key vật liệu chuẩn.
   Bộ key này PHẢI khớp với nhãn mà server nhận diện trả về — nếu lệch,
   thuật toán chấm điểm ở detect/ sẽ không bao giờ khớp được vật liệu. */
export const STANDARD_MATERIALS = [
    { key: 'plastic_bottle', label: 'Chai nhựa' },
    { key: 'aluminum_can', label: 'Lon nhôm' },
    { key: 'cardboard', label: 'Bìa carton' },
    { key: 'plastic_bag', label: 'Túi nilon' },
    { key: 'aluminum_caps', label: 'Nắp chai kim loại' },
    { key: 'plastic_cup', label: 'Cốc nhựa' },
    { key: 'paper_cups', label: 'Cốc giấy' },
    { key: 'paper_bag', label: 'Túi giấy' },
    { key: 'milk_bottle', label: 'Hộp sữa/nước' },
    { key: 'combined_plastic', label: 'Bao bì nhựa' },
    { key: 'foil', label: 'Giấy bạc' }
];

/* Tra cứu nhanh key -> nhãn tiếng Việt. */
export const MATERIAL_VI_MAP = Object.fromEntries(
    STANDARD_MATERIALS.map((m) => [m.key, m.label])
);

export const materialLabel = (key) => MATERIAL_VI_MAP[key] || key;

/* Vật liệu/dụng cụ cần mua mới hoặc cần người lớn giám sát -> hiện cảnh báo an toàn. */
export const BUY_NEW_ITEMS = [
    'que_xien', 'bong_bay', 'battery', 'light_bulb', 'pin', 'dao', 'keo', 'kéo'
];

export const DIFFICULTIES = ['Dễ', 'Trung bình', 'Khó'];

/* Chuẩn hoá tên vật liệu tự do thành key: "Chai  Nhựa" -> "chai_nhua". */
export function normalizeKey(name) {
    if (!name) return '';
    return String(name).trim().toLowerCase().replace(/\s+/g, '_').replace(/-/g, '_');
}

/* Chuẩn hoá email làm khóa doc cho emailIndex (tra cứu mời vào lớp).
   Trim + lowercase để "  A@Gmail.com " và "a@gmail.com" trỏ cùng một doc. */
export function normalizeEmail(email) {
    return String(email || '').trim().toLowerCase();
}

/* ID hai khóa học của sản phẩm THCS. */
export const COURSE_IDS = { PYTHON: 'python-thcs', STEM: 'stem-thcs' };
