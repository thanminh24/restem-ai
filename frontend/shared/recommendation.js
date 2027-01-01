/* =========================================
   ReSTEM AI — Bộ máy đề xuất lộ trình (rule-based, giải thích được)
   =========================================
   ĐÂY LÀ LÕI CỦA OUTCOME RUBRIC #1: "gợi ý cá nhân hóa per-student theo thời
   gian thực, có log và GIẢI THÍCH ĐƯỢC".

   VÌ SAO RULE-BASED CHỨ KHÔNG PHẢI GỌI LLM:
   - Giải thích được tự nhiên: mỗi đề xuất kèm lý do dựa trên con số cụ thể
     (mastery từng kỹ năng, số lần sai, thời gian) — đúng yêu cầu "explainable".
   - KHÔNG phụ thuộc API trả phí -> tránh anti-pattern "phụ thuộc API đắt mà
     tổ chức phi lợi nhuận không scale nổi". Chạy hoàn toàn ở client, miễn phí.
   - Chạy được trên dữ liệu THẬT, lộn xộn (không chỉ data mẫu sạch): thuật toán
     suy giảm mượt (graceful) khi thiếu tín hiệu.
   - (LLM chỉ dùng ở outcome #2 — soạn nội dung — nơi nó thực sự thêm giá trị.)

   Toàn bộ hàm ở đây là PURE (không đụng Firebase), nên test được ngay bằng
   tools/recommendation-playground.html.
   ========================================= */

export const ENGINE_VERSION = 'rec-1.0.0';

/* Ngưỡng cấu hình — đặt tên rõ để giải thích được. */
const MASTERY_THRESHOLD = 0.7;   // >= coi như đã nắm một kỹ năng
const STRUGGLE_ATTEMPTS = 3;     // sai/làm lại >= số lần này là dấu hiệu đang vật lộn
const STRUGGLE_SCORE = 0.5;      // điểm gần nhất dưới mức này -> đang vật lộn
const STRUGGLE_HINTS = 3;        // xin gợi ý nhiều -> đang vật lộn
const BREEZE_SCORE = 0.9;        // làm rất tốt -> có thể tăng tốc/bỏ qua bài dễ

/* ---------- Tiện ích đọc mô hình học sinh ---------- */

const skillMastery = (model, skillId) => {
    const v = model?.perSkill?.[skillId];
    return typeof v === 'number' ? v : 0;
};

const nodeState = (model, nodeId) => model?.nodeStatus?.[nodeId] || null;

/** Một node coi như "đã xong" nếu đã completed, HOẶC mọi kỹ năng nó dạy đều đạt mastery. */
function isMastered(course, model, node) {
    const st = nodeState(model, node.id);
    if (st?.status === 'completed') return true;
    return node.teaches.every((skillId) => skillMastery(model, skillId) >= MASTERY_THRESHOLD);
}

/** Node đủ điều kiện học (mọi tiên quyết đã xong) nhưng bản thân chưa xong. */
function isReady(course, model, node) {
    if (isMastered(course, model, node)) return false;
    return node.prerequisites.every((preId) => {
        const pre = course.nodes.find((n) => n.id === preId);
        return pre ? isMastered(course, model, pre) : true;
    });
}

/** Học sinh có đang vật lộn với node đang học không? Dựa trên tín hiệu THẬT. */
function isStruggling(st) {
    if (!st) return false;
    const manyAttempts = (st.attempts || 0) >= STRUGGLE_ATTEMPTS;
    const lowScore = typeof st.lastScore === 'number' && st.lastScore < STRUGGLE_SCORE;
    const manyHints = (st.hintsUsed || 0) >= STRUGGLE_HINTS;
    return (manyAttempts && lowScore) || manyHints;
}

/** Học sinh có đang học rất trơn tru không (để cân nhắc tăng tốc/bỏ qua bài dễ)? */
function isBreezing(st) {
    if (!st) return false;
    return (st.status === 'completed')
        && typeof st.lastScore === 'number' && st.lastScore >= BREEZE_SCORE
        && (st.attempts || 1) <= 1
        && (st.hintsUsed || 0) === 0;
}

const fmtPct = (v) => `${Math.round(v * 100)}%`;

/* ---------- Dựng mô hình năng lực từ bài kiểm tra đầu vào ---------- */

/**
 * Chấm placement KHÔNG chỉ tính tổng điểm — mà phân tích TỪNG NHÓM kỹ năng.
 *
 * @param {object} course
 * @param {object} answers  { [questionId]: selectedIndex }
 * @returns {{ perSkill: object, analysis: object, suggestedStartNodeId: string }}
 */
export function buildStudentModelFromPlacement(course, answers = {}) {
    const bySkill = {};   // skillId -> { correct, total }

    for (const q of course.placement.questions) {
        bySkill[q.skill] ||= { correct: 0, total: 0 };
        bySkill[q.skill].total += 1;
        if (answers[q.id] === q.answerIndex) bySkill[q.skill].correct += 1;
    }

    const perSkill = {};
    const known = [];      // kỹ năng đã nắm
    const gaps = [];       // kỹ năng còn yếu
    for (const skill of course.skills) {
        const s = bySkill[skill.id];
        // Kỹ năng không có câu hỏi placement -> mặc định 0 (chưa có bằng chứng).
        const mastery = s && s.total ? s.correct / s.total : 0;
        perSkill[skill.id] = mastery;
        if (s && s.total) (mastery >= course.placement.passThreshold ? known : gaps)
            .push({ id: skill.id, name: skill.name, mastery });
    }

    // Điểm bắt đầu: node "xa nhất" mà mọi tiên quyết đã được placement chứng minh là nắm.
    const model = { perSkill, nodeStatus: {} };
    const ready = course.nodes
        .filter((n) => n.kind !== 'remedial' && isReady(course, model, n))
        .sort((a, b) => a.order - b.order);
    const suggestedStartNodeId = (ready[0] || course.nodes[0]).id;

    return {
        perSkill,
        suggestedStartNodeId,
        analysis: {
            known,
            gaps,
            // Diễn giải bằng lời cho học sinh/giáo viên đọc.
            summary: gaps.length
                ? `Em đã nắm tốt: ${known.map((k) => k.name).join(', ') || 'chưa rõ'}. ` +
                  `Cần củng cố: ${gaps.map((g) => `${g.name} (${fmtPct(g.mastery)})`).join(', ')}.`
                : `Em nắm khá đều các kỹ năng đầu vào — có thể bắt đầu ở mức cao hơn.`
        }
    };
}

/* ---------- Đề xuất bài tiếp theo (theo thời gian thực) ---------- */

/**
 * Trả về bài học nên làm tiếp cho học sinh, KÈM LÝ DO.
 *
 * @returns {{
 *   type: 'remedial'|'advance'|'continue'|'project'|'completed',
 *   node: object|null,
 *   reasons: string[],           // giải thích được, bằng tiếng Việt, có số liệu
 *   confidence: number,          // 0..1
 *   adjustment: string|null,     // ghi lại vì sao lộ trình được điều chỉnh
 *   alternatives: object[]       // vài lựa chọn thay thế
 * }}
 */
export function recommendNext(course, model) {
    const reasons = [];

    // 1) Ưu tiên xử lý: học sinh đang VẬT LỘN với bài đang học -> hạ độ khó / bổ trợ.
    const inProgress = course.nodes.find((n) => nodeState(model, n.id)?.status === 'in_progress');
    if (inProgress && isStruggling(nodeState(model, inProgress.id))) {
        const st = nodeState(model, inProgress.id);
        const remedial = course.nodes.find((n) => n.kind === 'remedial' && n.remediates === inProgress.id);
        reasons.push(
            `Em đang gặp khó ở "${inProgress.title}" ` +
            `(đã thử ${st.attempts || 0} lần, điểm gần nhất ${fmtPct(st.lastScore || 0)}` +
            `${st.hintsUsed ? `, dùng ${st.hintsUsed} gợi ý` : ''}).`
        );
        if (remedial) {
            reasons.push(`Vì vậy hệ thống chèn bài bổ trợ dễ hơn "${remedial.title}" để củng cố trước khi quay lại.`);
            return {
                type: 'remedial', node: remedial, reasons, confidence: 0.85,
                adjustment: `Giảm độ khó: chèn bài bổ trợ ${remedial.id} do học sinh vật lộn ở ${inProgress.id}.`,
                alternatives: []
            };
        }
        reasons.push('Hệ thống gợi ý ôn lại phần này chậm hơn và xin hỗ trợ từ giáo viên.');
        return {
            type: 'continue', node: inProgress, reasons, confidence: 0.6,
            adjustment: `Giữ nguyên bài nhưng cảnh báo: học sinh vật lộn ở ${inProgress.id}.`,
            alternatives: []
        };
    }

    // 2) Tập "biên giới": các bài đã đủ điều kiện học nhưng chưa xong.
    const frontier = course.nodes
        .filter((n) => isReady(course, model, n))
        .sort((a, b) => a.order - b.order);

    if (frontier.length === 0) {
        // Không còn bài nào sẵn sàng: hoặc đã xong hết, hoặc bị kẹt tiên quyết.
        const anyUnfinished = course.nodes.some((n) => !isMastered(course, model, n));
        if (!anyUnfinished) {
            reasons.push('Chúc mừng! Em đã hoàn thành toàn bộ lộ trình Scratch tiểu học.');
            return { type: 'completed', node: null, reasons, confidence: 1, adjustment: null, alternatives: [] };
        }
        reasons.push('Em cần hoàn thành một số bài tiên quyết trước khi mở khóa bài tiếp theo.');
        return { type: 'continue', node: inProgress || null, reasons, confidence: 0.5, adjustment: null, alternatives: [] };
    }

    // 3) Nếu học sinh vừa học rất trơn (breezing) và bài kế là bài bổ trợ/dễ -> bỏ qua để tăng tốc.
    const lastCompleted = course.nodes
        .filter((n) => nodeState(model, n.id)?.status === 'completed')
        .sort((a, b) => (nodeState(model, b.id)?.completedAt || 0) - (nodeState(model, a.id)?.completedAt || 0))[0];
    const breezing = lastCompleted && isBreezing(nodeState(model, lastCompleted.id));

    // 4) Chọn ứng viên: ưu tiên BÀI HỌC KỸ NĂNG trước, chỉ nổi DỰ ÁN (project) khi
    //    không còn bài lesson nào sẵn sàng. Vì node project dạy kỹ năng 'project'
    //    (luôn = 0 lúc đầu), nếu chấm chung nó sẽ luôn thắng và đẩy học sinh vào
    //    dự án lớn trước khi học xong kỹ năng cốt lõi — không đúng sư phạm.
    const readyNonRemedial = frontier.filter((n) => n.kind !== 'remedial');
    const lessons = readyNonRemedial.filter((n) => n.kind !== 'project');
    const candidates = lessons.length ? lessons : readyNonRemedial;

    const scored = candidates
        .map((n) => {
            const weakestTaught = Math.min(...n.teaches.map((s) => skillMastery(model, s)));
            let score = 0;
            score += (1 - weakestTaught) * 2;       // càng yếu kỹ năng bài dạy -> càng nên học
            score += (3 - n.difficulty) * 0.3;      // hơi ưu tiên bài vừa sức
            score -= n.order * 0.001;               // giữ đúng tiến trình khi hòa điểm
            return { node: n, score, weakestTaught };
        })
        .sort((a, b) => b.score - a.score);

    const top = scored[0];
    const chosen = top.node;

    // 5) Dựng lý do giải thích được.
    const masteredNames = course.skills
        .filter((s) => skillMastery(model, s.id) >= MASTERY_THRESHOLD)
        .map((s) => s.name);
    if (masteredNames.length) {
        reasons.push(`Em đã nắm vững: ${masteredNames.join(', ')}.`);
    }
    if (top.weakestTaught < MASTERY_THRESHOLD) {
        const weakSkill = course.skills.find((s) => n_teaches_weak(chosen, model, s.id));
        reasons.push(
            `Bài "${chosen.title}" được chọn vì nó xây dựng kỹ năng em còn yếu ` +
            `(${weakSkill ? weakSkill.name : chosen.area}, hiện ${fmtPct(top.weakestTaught)}).`
        );
    } else {
        reasons.push(`Bài "${chosen.title}" là bước tiếp theo hợp lý trong lộ trình.`);
    }
    reasons.push(`Mọi bài tiên quyết của "${chosen.title}" đã hoàn thành nên em có thể học ngay.`);

    let type = chosen.kind === 'project' ? 'project' : 'advance';
    let adjustment = null;
    if (breezing) {
        adjustment = `Tăng tốc: học sinh vừa hoàn thành ${lastCompleted.id} rất tốt (điểm ${fmtPct(nodeState(model, lastCompleted.id).lastScore)}), bỏ qua bài luyện thêm.`;
        reasons.push('Vì em vừa làm rất tốt, hệ thống cho em tiến thẳng mà không cần luyện thêm.');
    }

    return {
        type,
        node: chosen,
        reasons,
        confidence: Math.min(0.5 + top.score / 4, 0.98),
        adjustment,
        alternatives: scored.slice(1, 3).map((s) => s.node)
    };
}

/** Helper: skill mà bài đang dạy và học sinh còn yếu nhất (để nêu tên trong lý do). */
function n_teaches_weak(node, model, skillId) {
    if (!node.teaches.includes(skillId)) return false;
    return skillMastery(model, skillId) < MASTERY_THRESHOLD;
}

/* ---------- Bản ghi log đề xuất (rubric yêu cầu "log per-student") ---------- */

/**
 * Chuẩn hóa một lần đề xuất thành bản ghi để lưu vào collection `recommendations`.
 * Ghi lại đầy đủ đầu vào + đầu ra + lý do để có thể kiểm chứng và demo.
 *
 * @param {string} studentId
 * @param {object} model      snapshot mô hình học sinh tại thời điểm đề xuất
 * @param {object} rec        kết quả từ recommendNext()
 * @param {number} atMillis   thời điểm (truyền vào để test tất định, tránh Date.now trong pure fn)
 */
export function buildRecommendationLog(studentId, model, rec, atMillis) {
    return {
        studentId,
        at: atMillis,
        engineVersion: ENGINE_VERSION,
        inputSnapshot: {
            perSkill: { ...(model.perSkill || {}) },
            // chỉ giữ trạng thái các node đã có tương tác, cho gọn
            activeNodes: Object.keys(model.nodeStatus || {})
        },
        recommendedNodeId: rec.node ? rec.node.id : null,
        recommendedTitle: rec.node ? rec.node.title : null,
        type: rec.type,
        reasons: rec.reasons,
        adjustment: rec.adjustment,
        confidence: rec.confidence,
        alternativeNodeIds: (rec.alternatives || []).map((n) => n.id)
    };
}

/* =========================================================================
   PHÂN MỨC BLOOM (nhận biết / thông hiểu / vận dụng / vận dụng cao)
   =========================================================================
   Thang năng lực theo chuẩn Việt Nam, dùng cho khóa học (courses/). Đây là phần
   THÊM MỚI, hoàn toàn không đụng tới recommendNext() — mọi node có gắn `bloom`
   hay không đều chạy engine y như cũ. classifyLevels() chỉ đọc field `level` mà
   ta gắn vào từng câu hỏi placement; engine bỏ qua field này.
   ========================================================================= */

/** Thang mức, thấp -> cao. (Dưới cả 4 mức này là 'chua_dat'.) */
export const LEVELS = ['nhan_biet', 'thong_hieu', 'van_dung', 'van_dung_cao'];

export const LEVEL_LABELS = {
    chua_dat: 'Chưa đạt',
    nhan_biet: 'Nhận biết',
    thong_hieu: 'Thông hiểu',
    van_dung: 'Vận dụng',
    van_dung_cao: 'Vận dụng cao'
};

/** Hạng của một mức để so sánh; 'chua_dat'/không rõ -> -1. */
export const levelRank = (lvl) => LEVELS.indexOf(lvl);

/**
 * Phân loại năng lực từ bài kiểm tra đầu vào theo THANG BLOOM.
 * Khác buildStudentModelFromPlacement (tính mastery phẳng cho engine), hàm này
 * "leo thang": chỉ đạt mức trên khi đã vững mức dưới — đúng bản chất thang Bloom.
 *
 * Mỗi câu hỏi placement cần gắn thêm { level: 'nhan_biet'|... }.
 *
 * @returns {{ overall: string, perSkillLevel: object, perSkillBands: object }}
 *   overall: mức tổng; perSkillLevel: mức từng kỹ năng (null nếu không có câu hỏi);
 *   perSkillBands: { skillId: { level: mastery } } để vẽ chi tiết.
 */
export function classifyLevels(course, answers = {}) {
    const PASS = course?.placement?.passThreshold ?? 0.6;
    const buckets = {};   // skillId -> level -> { correct, total }

    for (const q of course.placement.questions) {
        if (!LEVELS.includes(q.level)) continue;
        (buckets[q.skill] ||= {});
        (buckets[q.skill][q.level] ||= { correct: 0, total: 0 });
        buckets[q.skill][q.level].total += 1;
        if (answers[q.id] === q.answerIndex) buckets[q.skill][q.level].correct += 1;
    }

    const perSkillLevel = {};
    const perSkillBands = {};

    for (const skill of course.skills) {
        const b = buckets[skill.id];
        if (!b) { perSkillLevel[skill.id] = null; continue; }   // không có bằng chứng (vd kỹ năng nâng cao)

        let reached = 'chua_dat';
        for (const lvl of LEVELS) {         // leo từ thấp lên
            const cell = b[lvl];
            if (!cell) continue;            // không có câu ở mức này -> bỏ qua, không chặn
            const mastery = cell.correct / cell.total;
            (perSkillBands[skill.id] ||= {})[lvl] = mastery;
            if (mastery >= PASS) reached = lvl;   // đạt -> leo tiếp
            else break;                            // trượt một bậc -> dừng leo
        }
        perSkillLevel[skill.id] = reached;
    }

    // Mức tổng = hạng k cao nhất mà >=60% kỹ năng ĐƯỢC ĐÁNH GIÁ đạt tối thiểu hạng k.
    const assessed = course.skills.map((s) => s.id).filter((id) => perSkillLevel[id] !== null);
    let overall = 'chua_dat';
    for (let k = LEVELS.length - 1; k >= 0; k--) {
        const frac = assessed.filter((id) => levelRank(perSkillLevel[id]) >= k).length / (assessed.length || 1);
        if (frac >= 0.6) { overall = LEVELS[k]; break; }
    }

    return { overall, perSkillLevel, perSkillBands };
}

/** Fallback: quy mastery phẳng 0..1 về mức Bloom (cho course không gắn `level`). */
export function masteryToLevel(m) {
    if (m >= 0.9) return 'van_dung_cao';
    if (m >= 0.7) return 'van_dung';
    if (m >= 0.5) return 'thong_hieu';
    if (m >= 0.25) return 'nhan_biet';
    return 'chua_dat';
}
