/* =========================================
   ReSTEM AI — Schema lớp học tập (learner)
   =========================================
   Hình dạng Firestore cho phần CÁ NHÂN HÓA (outcome rubric #1). Tách khỏi
   schema.js (vốn lo cho posts/projects cộng đồng) để không đụng chức năng cũ.

   Nguyên tắc như schema.js: GHI qua build*(), ĐỌC qua normalize*() để dữ liệu
   luôn có hình dạng ổn định và không vỡ khi thiếu field.

   Các collection liên quan (tạo ở Firestore, xem roadmap):
     placementResults/{studentId_courseId}   kết quả kiểm tra đầu vào
     studentProgress/{studentId_courseId_nodeId}   tiến độ từng bài
     recommendations/{autoId}                 log đề xuất (append-only)
   ========================================= */

import { toMillis } from './schema.js';

const clamp01 = (v) => Math.max(0, Math.min(1, typeof v === 'number' ? v : 0));
const toInt = (v, d = 0) => (Number.isFinite(parseInt(v, 10)) ? parseInt(v, 10) : d);

/* ---------- ID tổng hợp (ổn định, tránh trùng) ---------- */

export const placementId = (studentId, courseId) => `${studentId}__${courseId}`;
export const progressId = (studentId, courseId, nodeId) => `${studentId}__${courseId}__${nodeId}`;

/* ---------- Placement result ---------- */

/**
 * @param {object} p
 * @param {string} p.studentId
 * @param {string} p.courseId
 * @param {object} p.perSkill         { skillId: mastery 0..1 }  (từ buildStudentModelFromPlacement)
 * @param {object} p.analysis         { known, gaps, summary }
 * @param {string} p.startNodeId
 * @param {object} p.answers          { questionId: selectedIndex }  (lưu để kiểm chứng)
 * @param {number} p.atMillis
 */
export function buildPlacementResult({ studentId, courseId, perSkill, analysis, startNodeId, answers, atMillis, levelProfile }) {
    const clean = {};
    for (const [k, v] of Object.entries(perSkill || {})) clean[k] = clamp01(v);
    const doc = {
        studentId,
        courseId,
        perSkill: clean,
        analysis: {
            summary: analysis?.summary || '',
            known: (analysis?.known || []).map((s) => s.id),
            gaps: (analysis?.gaps || []).map((s) => s.id)
        },
        startNodeId: startNodeId || null,
        answers: answers || {},
        createdAt: atMillis
    };
    // Hồ sơ mức Bloom (từ classifyLevels) — dùng cho hiển thị + personalizeCourse.
    // perSkill vẫn là thứ engine dùng; levelProfile là lớp thông tin thêm.
    if (levelProfile) doc.levelProfile = levelProfile;
    return doc;
}

export function normalizePlacementResult(id, data = {}) {
    const perSkill = {};
    for (const [k, v] of Object.entries(data.perSkill || {})) perSkill[k] = clamp01(v);
    return {
        id,
        studentId: data.studentId || '',
        courseId: data.courseId || '',
        perSkill,
        analysis: data.analysis || { summary: '', known: [], gaps: [] },
        startNodeId: data.startNodeId || null,
        answers: data.answers || {},
        levelProfile: data.levelProfile || null,
        createdAt: toMillis(data.createdAt)
    };
}

/* ---------- Student progress (một bản ghi cho mỗi bài) ---------- */

/**
 * @param {object} p
 * @param {'not_started'|'in_progress'|'completed'} p.status
 * @param {number} p.attempts      số lần làm/nộp
 * @param {number} p.hintsUsed     số lần xin gợi ý
 * @param {number} p.timeSpentSec  tổng thời gian (giây)
 * @param {number} p.lastScore     điểm gần nhất 0..1
 * @param {number} p.atMillis
 */
export function buildProgress({ studentId, courseId, nodeId, status, attempts, hintsUsed, timeSpentSec, lastScore, atMillis, evidence }) {
    const doc = {
        studentId,
        courseId,
        nodeId,
        status: ['not_started', 'in_progress', 'completed'].includes(status) ? status : 'in_progress',
        attempts: toInt(attempts, 0),
        hintsUsed: toInt(hintsUsed, 0),
        timeSpentSec: toInt(timeSpentSec, 0),
        lastScore: clamp01(lastScore),
        updatedAt: atMillis
    };
    if (status === 'completed') doc.completedAt = atMillis;
    // Bằng chứng tùy chọn (vd sản phẩm STEM làm ở detect: vật liệu, projectId, mốc pipeline).
    if (evidence && typeof evidence === 'object') doc.evidence = evidence;
    return doc;
}

export function normalizeProgress(id, data = {}) {
    return {
        id,
        studentId: data.studentId || '',
        courseId: data.courseId || '',
        nodeId: data.nodeId || '',
        status: data.status || 'not_started',
        attempts: toInt(data.attempts, 0),
        hintsUsed: toInt(data.hintsUsed, 0),
        timeSpentSec: toInt(data.timeSpentSec, 0),
        lastScore: clamp01(data.lastScore),
        evidence: data.evidence || null,
        updatedAt: toMillis(data.updatedAt),
        completedAt: toMillis(data.completedAt)
    };
}

/* ---------- Lắp mô hình học sinh "sống" từ placement + các bản ghi tiến độ ---------- */

/**
 * Ghép placement (điểm đầu vào từng kỹ năng) với tiến độ thực tế thành mô hình
 * mà recommendNext() dùng được. Mastery mỗi kỹ năng = max(placement, điểm thực
 * tế cao nhất ở các bài dạy kỹ năng đó) — tức là học sinh chỉ "lên" khi chứng
 * minh được qua bài học, không bao giờ bị hạ oan dưới mức đầu vào.
 *
 * @param {object} course
 * @param {object|null} placement   normalizePlacementResult(...) hoặc null
 * @param {object[]} progressList    mảng normalizeProgress(...)
 * @returns {{ studentId, perSkill, nodeStatus }}
 */
export function assembleStudentModel(course, placement, progressList = []) {
    const perSkill = {};
    for (const s of course.skills) perSkill[s.id] = clamp01(placement?.perSkill?.[s.id] || 0);

    const nodeStatus = {};
    for (const pr of progressList) {
        nodeStatus[pr.nodeId] = {
            status: pr.status,
            attempts: pr.attempts,
            hintsUsed: pr.hintsUsed,
            timeSpentSec: pr.timeSpentSec,
            lastScore: pr.lastScore,
            completedAt: pr.completedAt
        };
        // Nâng mastery kỹ năng theo bằng chứng thực tế từ bài đã làm.
        const node = course.nodes.find((n) => n.id === pr.nodeId);
        if (node && (pr.status === 'completed' || pr.lastScore > 0)) {
            const evidence = pr.status === 'completed' ? Math.max(pr.lastScore, 0.8) : pr.lastScore;
            for (const skillId of node.teaches) {
                perSkill[skillId] = clamp01(Math.max(perSkill[skillId] || 0, evidence));
            }
        }
    }

    return {
        studentId: placement?.studentId || (progressList[0]?.studentId) || '',
        perSkill,
        nodeStatus
    };
}

/* ---------- Log đề xuất (dùng lại builder ở recommendation.js) ---------- */

export function normalizeRecommendationLog(id, data = {}) {
    return {
        id,
        studentId: data.studentId || '',
        at: toMillis(data.at),
        engineVersion: data.engineVersion || '',
        recommendedNodeId: data.recommendedNodeId || null,
        recommendedTitle: data.recommendedTitle || null,
        type: data.type || '',
        reasons: Array.isArray(data.reasons) ? data.reasons : [],
        adjustment: data.adjustment || null,
        confidence: typeof data.confidence === 'number' ? data.confidence : null,
        inputSnapshot: data.inputSnapshot || {},
        alternativeNodeIds: Array.isArray(data.alternativeNodeIds) ? data.alternativeNodeIds : []
    };
}
