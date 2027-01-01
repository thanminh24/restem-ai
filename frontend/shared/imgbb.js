/* =========================================
   ReSTEM AI — Upload ảnh (ImgBB)
   =========================================
   Browser gửi ảnh tới backend đã xác thực; backend mới giữ ImgBB credential.
   ========================================= */

import { apiJson } from './api.js';

export const MAX_IMAGE_BYTES = 5 * 1024 * 1024;

/** Kiểm tra file trước khi upload. Trả về thông báo lỗi, hoặc null nếu hợp lệ. */
export function validateImageFile(file) {
    if (!file) return 'Vui lòng chọn ảnh!';
    if (!file.type.startsWith('image/')) return 'Vui lòng chọn file ảnh!';
    if (file.size > MAX_IMAGE_BYTES) return 'Ảnh quá lớn! Vui lòng chọn ảnh nhỏ hơn 5MB.';
    return null;
}

/**
 * Tải 1 ảnh lên ImgBB.
 * @param {File|Blob} file
 * @returns {Promise<string>} URL ảnh
 * @throws {Error} khi validate hoặc upload thất bại — nơi gọi tự hiển thị lỗi.
 */
export async function uploadImage(file) {
    const invalid = validateImageFile(file);
    if (invalid) throw new Error(invalid);

    const formData = new FormData();
    formData.append('image', file);

    try {
        const result = await apiJson('/media/imgbb-upload', {
            method: 'POST',
            body: formData,
        });
        if (!result?.url) throw new Error('Tải ảnh lên thất bại.');
        return result.url;
    } catch {
        throw new Error('Không thể tải ảnh lên. Vui lòng kiểm tra kết nối mạng.');
    }
}
