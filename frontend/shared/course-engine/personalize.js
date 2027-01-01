/* =========================================
   ReSTEM AI — Cá nhân hóa khóa học theo mức
   =========================================
   ĐÂY LÀ NƠI DUY NHẤT mà mức năng lực (nhận biết/.../vận dụng cao) làm THAY ĐỔI
   lộ trình, chạy TRƯỚC khi đưa vào bộ máy đề xuất. Nhờ vậy recommendNext() không
   phải sửa gì:
     - Bài nâng cao (optional:true + minLevel): chỉ hiện cho HS đạt mức đó trở lên
       -> HS yếu không bị "ngợp", HS giỏi được mở thêm phần phát triển.
     - Chủ đề nâng cao (minUnitLevel): ẩn nếu HS chưa đạt mức yêu cầu.
   ========================================= */

import { levelRank, LEVELS } from '../recommendation.js';

/**
 * Trả về bản sao course chỉ giữ các node phù hợp với mức của học sinh.
 * @param {object} course
 * @param {object|null} levelProfile  { overall, perSkillLevel, ... } hoặc null (chưa có placement -> hiện tất cả)
 */
export function personalizeCourse(course, levelProfile) {
    // Chưa có hồ sơ mức -> coi như mức cao nhất để không ẩn nhầm gì trước khi test.
    const rank = levelProfile && levelProfile.overall ? levelRank(levelProfile.overall) : LEVELS.length;

    const nodes = course.nodes.filter((n) => {
        if (n.optional && n.minLevel) return rank >= levelRank(n.minLevel);   // gate bài nâng cao
        if (n.minUnitLevel && rank < levelRank(n.minUnitLevel)) return false; // gate chủ đề nâng cao
        return true;
    });

    return { ...course, nodes };
}
