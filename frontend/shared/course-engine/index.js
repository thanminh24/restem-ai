/* =========================================
   ReSTEM AI — Cầu nối khóa học ↔ BACKEND
   =========================================
   NƠI DUY NHẤT trang courses/ chạm tới trạng thái học tập. Trước đây file này
   đọc/ghi thẳng Firestore (placementResults, studentProgress, recommendations);
   giờ mọi thứ đi qua `shared/api.js`.

   Vì sao đổi:
     - Ba collection kia client KHÔNG còn quyền ghi (db/firestore.rules) — điểm
       và tiến độ do client tự ghi thì không đáng tin, sửa được bằng DevTools.
     - Chấm điểm chuyển hẳn sang backend: đáp án nằm ở `answer_keys`, collection
       server-only. Client gửi lựa chọn, server trả điểm — client không bao giờ
       cầm đáp án nữa.

   Các hàm TÍNH TOÁN THUẦN (recommendation.js / learner-schema.js) giữ nguyên:
   chúng chỉ sắp xếp và giải thích lộ trình để hiển thị, không quyết định điểm.
   ========================================= */

import {
    fetchProgress, postProgress, postEvent, submitLearnQuiz, fetchToday, postLoginPing, fetchContentItems,
    fetchPlacementQuestions, submitPlacement, fetchPlacementResult, ApiError,
} from '../api.js';
import { normalizeProgress } from '../learner-schema.js';
import { recommendNext } from '../recommendation.js';
import { assembleStudentModel } from '../learner-schema.js';
import { personalizeCourse } from './personalize.js';

/** id item quiz trên backend, sinh từ id node — khớp db/seed/extract-frontend-curriculum.mjs. */
export const quizItemIdFor = (nodeId) => `quiz_${String(nodeId).replace(/-/g, '_')}_chuan_01`;

/**
 * Trạng thái học tập của HS trong một khóa, đọc từ backend.
 * Rollup `/progress/{curriculum_id}` trả danh sách bài đã xong; đổi về đúng
 * shape mà phần hiển thị đang dùng để không phải sửa lan sang chỗ khác.
 */
export async function loadCourseState(uid, course) {
    let completed = [];
    try {
        const rollup = await fetchProgress(course.id);
        completed = rollup?.completed || [];
    } catch (err) {
        // Chưa học bài nào -> chưa có rollup: đó là trạng thái bình thường của
        // người mới, không phải lỗi. Lỗi khác thì ném tiếp để nơi gọi xử lý.
        if (!(err instanceof ApiError) || err.status !== 404) throw err;
    }

    const progressList = completed.map((entry) => normalizeProgress(
        `${uid}__${course.id}__${entry.lecture_id}`,
        {
            studentId: uid,
            courseId: course.id,
            nodeId: entry.lecture_id,
            status: 'completed',
            lastScore: typeof entry.quiz_score === 'number' ? entry.quiz_score / 100 : null,
            updatedAt: entry.completed_at,
        },
    ));

    // The server is durable truth; session storage only avoids a blank state
    // when an old result cannot be fetched (for example while offline).
    let placement = loadPlacementLocal(uid, course.id);
    try {
        const result = await fetchPlacementResult();
        placement = placementFromServer(uid, course.id, result);
        sessionStorage.setItem(placementKey(uid, course.id), JSON.stringify(placement));
    } catch (err) {
        // 404 = student has not placed yet (normal).
        // 403 = viewer is not a student (teacher browsing the course UI) —
        // treat as "no placement" so the syllabus still opens instead of a blank page.
        if (!(err instanceof ApiError) || (err.status !== 404 && err.status !== 403)) throw err;
    }
    let today = null;
    const loginPingKey = `learn-login-ping:${uid}`;
    if (!sessionStorage.getItem(loginPingKey)) {
        try {
            await postLoginPing();
            sessionStorage.setItem(loginPingKey, '1');
        } catch (err) {
            // Daily XP is student-only. Teachers / transient network errors must
            // not block opening the course dashboard.
            console.warn('[course-engine] Không cập nhật được điểm danh:', err);
            if (err instanceof ApiError && err.status === 403) {
                sessionStorage.setItem(loginPingKey, 'skip');
            }
        }
    }
    try {
        // Scope reco to THIS course — bare /learn/today can return a lesson
        // from another published course and the dashboard highlights the wrong node.
        today = await fetchToday({ courseId: course.id });
    } catch (err) {
        // The legacy course can still render when a profile has no published
        // adaptive content yet; quiz submission remains server-authoritative.
        console.warn('[course-engine] Không tải được gợi ý học tập:', err);
    }
    return { placement, progressList, today };
}

/* ---------- Bài kiểm tra đầu vào (backend chấm) ---------- */

const placementKey = (uid, courseId) => `placement:${uid}:${courseId}`;

/** Cache kết quả trong phiên để không phải gọi lại mỗi lần mở khóa. */
function loadPlacementLocal(uid, courseId) {
    try {
        const raw = sessionStorage.getItem(placementKey(uid, courseId));
        return raw ? JSON.parse(raw) : null;
    } catch {
        return null;
    }
}

function placementFromServer(uid, courseId, result) {
    return {
        studentId: uid,
        courseId,
        grade: result.grade,
        xepLoai: result.xep_loai,
        messageVi: result.message_vi || '',
        levelProfile: {
            overall: XEP_LOAI_TO_LEVEL[result.xep_loai] || 'nhan_biet',
            perSkillLevel: {},
        },
    };
}

/**
 * Xếp loại của backend -> mức hiển thị trên lộ trình.
 * Backend chỉ trả BA bậc (hong_nen | dung_chuan | vung_nen) trong khi giao diện
 * có bốn (NB/TH/VD/VDC), nên ánh xạ này CÓ MẤT MÁT: không bao giờ hiện
 * 'van_dung_cao' từ placement nữa. Đó là đánh đổi đã biết của việc dùng bank
 * placement sẵn có của backend thay vì bank soạn tay ở frontend.
 */
const XEP_LOAI_TO_LEVEL = {
    hong_nen: 'nhan_biet',
    dung_chuan: 'thong_hieu',
    vung_nen: 'van_dung',
};

/** Đề placement từ backend (không kèm đáp án). */
export async function loadPlacementPaper(grade) {
    const paper = await fetchPlacementQuestions(grade);
    return {
        questions: paper?.questions || [],
        introVi: paper?.intro_vi || '',
        khongBietVi: paper?.khong_biet_vi || 'Em chưa học phần này',
    };
}

/**
 * Nộp bài kiểm tra đầu vào — BACKEND chấm từ answer_keys và khởi tạo mastery.
 * Client không còn cầm đáp án placement, cũng không tự xếp loại.
 * @param {Array<{question_id:string, answer_index?:number, khong_biet?:boolean}>} answers
 */
export async function savePlacement(uid, course, { grade, answers }) {
    const result = await submitPlacement({ grade, answers });

    const placement = placementFromServer(uid, course.id, { ...result, grade });
    try {
        sessionStorage.setItem(placementKey(uid, course.id), JSON.stringify(placement));
    } catch { /* hết chỗ lưu thì thôi, không chặn học sinh học tiếp */ }
    return placement;
}

/** Ghép lộ trình đã cá nhân hóa để hiển thị. Thuần tính toán, không gọi mạng. */
export function getRecommendation(course, { placement, progressList }) {
    const view = personalizeCourse(course, placement?.levelProfile || null);
    const model = assembleStudentModel(view, placement, progressList);
    const rec = recommendNext(view, model);
    return { rec, model, view };
}

/**
 * Lấy ĐỀ quiz của một bài từ backend.
 * Giáo trình ở client không còn giữ đáp án nữa (xem db/tests/curriculum-seed.test.ts),
 * nên đề phải đến từ server — server trả bản published đã strip đáp án.
 * Trả kèm `ladder` (bậc thang em đang mở) vì server đã LỌC danh sách theo bậc:
 * `quiz === null` có thể là "bài không có quiz" HOẶC "bài thuộc bậc chưa mở", và
 * nơi gọi cần phân biệt để nói đúng với học sinh.
 * @returns {Promise<{quiz: null | {itemId:string, questions:Array}, ladder: object|null}>}
 */
export async function loadNodeQuiz(node) {
    const { items, ladder } = await fetchContentItems(node.id);
    const quiz = items.find((i) => i.type === 'quiz' && i.id === quizItemIdFor(node.id))
        || items.find((i) => i.type === 'quiz');
    const questions = quiz?.payload?.questions;
    if (!quiz || !questions?.length) return { quiz: null, ladder };
    return { quiz: { itemId: quiz.id, questions }, ladder };
}

/** Nhãn tiếng Việt cho từng bậc thang, dùng chung cho phần hiển thị. */
export const LADDER_LABELS = {
    nhan_biet: 'Nhận biết',
    thong_hieu: 'Thông hiểu',
    van_dung: 'Vận dụng',
    van_dung_cao: 'Vận dụng cao',
};

/**
 * Chấm quiz của một bài — BACKEND chấm, client chỉ gửi lựa chọn.
 * @returns {{score:number, perQuestion:Array<{idx:number,dung:boolean,explain_vi:string}>}}
 */
export async function gradeNodeQuiz(itemId, answers) {
    const result = await submitLearnQuiz(itemId, answers);
    return {
        score: result.score_pct,
        perQuestion: result.per_question || [],
        recommendation: result.next || null,
    };
}

/**
 * Ghi nhận hoàn thành một bài.
 * `/progress` idempotent phía server (nộp lại không nhân đôi), và sự kiện
 * `lesson_done` để bộ máy cá nhân hóa cập nhật — client KHÔNG gửi XP, server tự tính.
 */
export async function saveProgress(uid, course, nodeId, { quizScore = null } = {}) {
    await postProgress({ lectureId: nodeId, curriculumId: course.id, quizScore });
    try {
        await postEvent({
            studentUid: uid,
            type: 'lesson_done',
            payload: { course_id: course.id, lesson_id: nodeId },
        });
    } catch {
        // Completion and prerequisite authority were already persisted by
        // /progress. This append-only event is analytics/personalization only.
    }
}
