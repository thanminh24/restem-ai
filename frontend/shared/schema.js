/* =========================================
   ReSTEM AI — Schema Firestore
   =========================================
   File này là hợp đồng dữ liệu duy nhất giữa community/, admin/ và detect/.

   BỐI CẢNH: trước đây mỗi module tự đặt tên field theo ý mình, nên dự án do
   admin tạo hiển thị vỡ ở community (mất ảnh, mất mô tả, "undefined phút",
   "Invalid Date"). Ngoài ra created_at tồn tại ở 3 kiểu khác nhau
   (number / chuỗi ISO / Timestamp) khiến việc sắp xếp feed ra NaN.

   GIẢI PHÁP:
   - Ghi: luôn dùng buildProject()/buildPost() -> chỉ sinh ra field chuẩn.
   - Đọc: luôn qua normalizeProject()/normalizePost() -> đọc được cả dữ liệu cũ.
   Nhờ vậy dữ liệu cũ vẫn hiển thị đúng trong khi chờ chạy migration.
   ========================================= */

import { normalizeKey, materialLabel } from './constants.js';

/* ---------- Thời gian ---------- */

/**
 * Quy mọi kiểu thời gian từng được ghi vào project về epoch milliseconds.
 * Chấp nhận: Firestore Timestamp, {seconds}, Date, số, chuỗi ISO.
 */
export function toMillis(value) {
    if (value === null || value === undefined) return null;
    if (typeof value === 'number') return Number.isFinite(value) ? value : null;
    if (value instanceof Date) return value.getTime();
    if (typeof value.toMillis === 'function') return value.toMillis();       // Firestore Timestamp
    if (typeof value.seconds === 'number') return value.seconds * 1000;      // Timestamp đã tuần tự hoá
    if (typeof value === 'string') {
        const parsed = Date.parse(value);                                    // chuỗi ISO
        return Number.isNaN(parsed) ? null : parsed;
    }
    return null;
}

/* ---------- Tiện ích nội bộ ---------- */

/** Lấy giá trị đầu tiên không rỗng — dùng để đọc field mới, fallback về field cũ. */
const pick = (...values) => values.find((v) => v !== undefined && v !== null && v !== '');

const toInt = (value, fallback) => {
    const n = parseInt(value, 10);
    return Number.isFinite(n) ? n : fallback;
};

/* ---------- Vật liệu ---------- */

/**
 * Chuẩn hoá vật liệu về { materials: string[], materials_display: string[] }.
 *
 * Đọc được 2 định dạng cũ:
 *   - community: materials: ["plastic_bottle"], materials_display: ["2 Chai nhựa"]
 *   - admin:     materials: [{ key, label, quantity }]   (không có materials_display)
 */
export function normalizeMaterials(materials, materialsDisplay) {
    const list = Array.isArray(materials) ? materials : [];

    const keys = [];
    const display = [];

    for (const item of list) {
        if (typeof item === 'string') {
            keys.push(item);
        } else if (item && typeof item === 'object') {
            const key = item.key || normalizeKey(item.label);
            if (key) keys.push(key);
            const qty = toInt(item.quantity, 1);
            const label = item.label || materialLabel(key);
            if (label) display.push(`${qty} ${label}`);
        }
    }

    // materials_display tường minh luôn được ưu tiên; chỉ suy ra khi thiếu.
    const explicitDisplay = Array.isArray(materialsDisplay) ? materialsDisplay.filter(Boolean) : [];
    return {
        materials: keys,
        materials_display: explicitDisplay.length ? explicitDisplay
            : display.length ? display
                : keys.map((k) => materialLabel(k))
    };
}

/** Đóng gói vật liệu người dùng chọn ({key,label,qty}) thành field chuẩn để ghi. */
export function buildMaterials(selected, otherRawText = '') {
    const materials = [];
    const materials_display = [];

    for (const item of selected) {
        materials.push(item.key);
        materials_display.push(`${item.qty} ${item.label}`);
    }

    // Vật liệu nhập tay chỉ để hiển thị — AI không nhận diện được nên không đưa vào `materials`.
    const extra = String(otherRawText || '').split('\n').map((l) => l.trim()).filter(Boolean);
    materials_display.push(...extra);

    return { materials, materials_display };
}

/* ---------- Các bước ---------- */

/** Chuẩn hoá các bước về { order, image, text }. Dữ liệu cũ của admin dùng `description`. */
export function normalizeSteps(steps) {
    if (!Array.isArray(steps)) return [];
    return steps.map((step, index) => ({
        order: toInt(step?.order, index + 1),
        image: pick(step?.image, step?.image_url) || '',
        text: pick(step?.text, step?.description) || ''
    }));
}

/* ---------- Lượt thích ---------- */

/**
 * `likes` chuẩn là mảng uid. Admin từng ghi số đếm, nên phải chấp nhận cả hai.
 * Trả về mảng để arrayUnion/arrayRemove hoạt động, kèm số đếm để hiển thị.
 */
function normalizeLikes(likes) {
    if (Array.isArray(likes)) return { likes, like_count: likes.length };
    if (typeof likes === 'number') return { likes: [], like_count: likes };
    return { likes: [], like_count: 0 };
}

/* ---------- Chuẩn hoá khi đọc ---------- */

/** Chuyển 1 doc `projects` (mới hoặc cũ) về hình dạng chuẩn để render. */
export function normalizeProject(id, data = {}) {
    const { materials, materials_display } = normalizeMaterials(data.materials, data.materials_display);
    const { likes, like_count } = normalizeLikes(data.likes);

    return {
        id,
        kind: 'project',
        type: data.type === 'system' ? 'system' : 'community',

        title: pick(data.title, data.name) || 'Dự án chưa đặt tên',
        summary: pick(data.summary, data.description) || '',
        image_url: pick(data.image_url, data.thumbnail, data.image) || '',

        difficulty: data.difficulty || 'Trung bình',
        time_minutes: toInt(pick(data.time_minutes, data.estimated_time), 30),
        field: data.field || 'Sáng tạo',

        materials,
        materials_display,
        steps: normalizeSteps(data.steps),
        content_html: data.content_html || '',

        status: data.status || 'approved',
        is_verified: data.is_verified === true || data.type === 'system',

        author_id: pick(data.author_id, data.authorId) || '',
        author_name: data.author_name || 'Ẩn danh',
        author_avatar: pick(data.author_avatar, data.author_photo) || '',

        created_at: toMillis(data.created_at),
        likes,
        like_count,
        executions: toInt(data.executions, 0)
    };
}

/** Chuyển 1 doc `posts` (bài chia sẻ nhanh) về hình dạng chuẩn để render. */
export function normalizePost(id, data = {}) {
    const { likes, like_count } = normalizeLikes(data.likes);

    return {
        id,
        kind: 'quick_post',
        type: 'quick_post',

        title: data.title || 'Bài chia sẻ',
        summary: data.summary || '',
        image_url: data.image_url || '',
        tags: Array.isArray(data.tags) ? data.tags : [],

        // Bài viết cũ không có `status`; coi như đã duyệt để chúng không nằm mãi ở "Chờ duyệt".
        status: data.status || 'approved',
        is_verified: data.is_verified === true,

        author_id: pick(data.author_id, data.authorId) || '',
        author_name: data.author_name || 'Ẩn danh',
        author_avatar: pick(data.author_avatar, data.author_photo) || '',

        created_at: toMillis(data.created_at),
        likes,
        like_count,
        executions: toInt(data.executions, 0)
    };
}

/* ---------- Đóng gói khi ghi ---------- */

/**
 * Dựng doc `projects` chuẩn.
 * `type`/`is_verified` do người gọi truyền vào, nhưng firestore.rules mới mới là
 * nơi thực thi: chỉ admin mới ghi được type:'system' hay is_verified:true.
 */
export function buildProject({
    title, summary, imageUrl, difficulty, timeMinutes, field,
    materials, materialsDisplay, steps,
    authorId, authorName, authorAvatar,
    isAdmin = false, contentHtml = ''
}) {
    const doc = {
        title,
        summary,
        image_url: imageUrl,
        difficulty,
        time_minutes: toInt(timeMinutes, 30),
        field,

        materials,
        materials_display: materialsDisplay,
        steps: normalizeSteps(steps),

        type: isAdmin ? 'system' : 'community',
        status: 'approved',
        is_verified: isAdmin,

        author_id: authorId,
        author_name: authorName || 'Ẩn danh',
        author_avatar: authorAvatar || '',

        created_at: Date.now(),
        likes: [],
        executions: 0
    };
    if (contentHtml) doc.content_html = contentHtml;
    return doc;
}

/** Dựng doc `posts` chuẩn cho bài chia sẻ nhanh. */
export function buildPost({ caption, imageUrl, tags, authorId, authorName, authorAvatar }) {
    return {
        type: 'quick_post',
        title: String(caption).substring(0, 100),
        summary: caption,
        image_url: imageUrl,
        tags: Array.isArray(tags) ? tags : [],

        status: 'approved',

        author_id: authorId,
        author_name: authorName || 'Ẩn danh',
        author_avatar: authorAvatar || '',

        created_at: Date.now(),
        likes: [],
        executions: 0
    };
}

/* ---------- Sắp xếp ---------- */

/** Mới nhất lên đầu. An toàn với mọi kiểu created_at nhờ đã chuẩn hoá về số. */
export const byNewest = (a, b) => (b.created_at || 0) - (a.created_at || 0);

/** Nhiều like nhất lên đầu, hoà thì lấy bài mới hơn. */
export const byPopular = (a, b) => (b.like_count - a.like_count) || byNewest(a, b);
