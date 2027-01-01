/* =========================================================================
   Rút giáo trình frontend ra JSON seed cho backend
   =========================================================================
   Chạy:  node db/seed/extract-frontend-curriculum.mjs
   Ra:    db/seed/curriculum_from_frontend.json

   VÌ SAO CÓ FILE NÀY
   `frontend/shared/curriculum/*.js` là nơi giáo trình được soạn thật: từng bài
   có `bloom` (nhan_biet | thong_hieu | van_dung | van_dung_cao) và quiz kèm
   đáp án. Chừng nào đáp án còn nằm trong JS của trình duyệt thì học sinh mở
   DevTools là thấy, và mọi việc "chấm điểm" ở client đều không đáng tin.

   Script này import CHÍNH các module đó (không parse chuỗi, không chép tay) rồi
   đổi sang schema backend:
     - mỗi node  -> 1 `lessons` doc (giữ nguyên bloom = bậc thang NB/TH/VD/VDC)
     - phần lý thuyết/ví dụ/luyện tập -> 1 `content_items` type 'slide'
     - quiz của node -> 1 `content_items` type 'quiz' KHÔNG chứa đáp án
     - đáp án tách sang `answer_keys` — collection server-only, client không
       bao giờ đọc được (xem db/firestore.rules)
   KHÔNG rút bank placement: đề kiểm tra đầu vào phục vụ học sinh đến từ
   `db/seed/placement_bank.json` qua `/reco/placement/*`, không đọc giáo trình
   frontend. Rút ra ở đây chỉ sinh dữ liệu chết và làm người sau tưởng sửa
   `*_PLACEMENT` ở frontend là đổi được đề — không đổi gì cả.

   ⚠️ DI TRÚ MỘT LẦN — ĐÃ CHẠY XONG.
   Sau khi chạy, đáp án đã bị GỠ khỏi `frontend/shared/curriculum/*.js` (đó
   chính là mục đích). Từ thời điểm đó, `curriculum_from_frontend.json` là
   NGUỒN SỰ THẬT của đáp án, không phải frontend nữa.

   Chạy lại script trên frontend đã sạch đáp án sẽ sinh ra answer_keys RỖNG và
   ghi đè mất bộ đáp án thật. Vì vậy có chốt chặn ở cuối file: thấy quiz mà
   không thấy đáp án thì dừng, không ghi. Muốn sửa đáp án -> sửa thẳng file
   JSON seed. Muốn sửa câu chữ bài học -> sửa frontend rồi chạy lại (chốt chặn
   sẽ bảo toàn phần answer_keys đang có).
   ========================================================================= */

import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const HERE = dirname(fileURLToPath(import.meta.url));
const CURRICULUM_DIR = resolve(HERE, '../../frontend/shared/curriculum');
const OUT_FILE = resolve(HERE, 'curriculum_from_frontend.json');

/* Whitelist concept tag của backend (db/seed/emulator_seed.py CONCEPT_TAG_WHITELIST).
   Seed nào mang tag ngoài danh sách này sẽ bị validator từ chối. */
const CONCEPT_TAG_WHITELIST = new Set([
    'bien_so', 'kieu_du_lieu', 'nhap_xuat', 'toan_tu', 'dieu_kien',
    'dieu_kien_long', 'vong_lap', 'vong_lap_long', 'ham', 'tham_so',
    'danh_sach', 'chuoi_ky_tu', 'su_kien_block', 'go_loi', 'thuat_toan',
]);

/* Kỹ năng frontend -> concept tag backend.
   Kỹ năng STEM (sci_*, `${unit}_${phase}`) CỐ Ý không có mặt: whitelist backend
   thuần lập trình, không có tag khoa học nào để ánh xạ. Bài STEM vì thế ra
   concept_tags rỗng (rỗng vẫn hợp lệ) và đi tuyến /stem riêng, không dựa vào
   so khớp concept của bộ máy reco. */
const SKILL_TO_CONCEPT_TAG = {
    py_env: 'nhap_xuat',
    py_io: 'nhap_xuat',
    py_types: 'kieu_du_lieu',
    py_operators: 'toan_tu',
    py_cond: 'dieu_kien',
    py_loop_for: 'vong_lap',
    py_loop_while: 'vong_lap',
    py_func: 'ham',
    py_list: 'danh_sach',
    py_string: 'chuoi_ky_tu',
    py_project: 'thuat_toan',
    py_oop: 'thuat_toan',
    py_algo: 'thuat_toan',
};

const BLOOM_LEVELS = new Set(['nhan_biet', 'thong_hieu', 'van_dung', 'van_dung_cao']);

/** id doc: `lessons` giữ nguyên id gạch ngang, id item đổi sang gạch dưới cho khớp seed cũ. */
const itemSlug = (lessonId) => String(lessonId).replace(/-/g, '_');

/** Bậc thang của node. Thiếu bloom -> 'nhan_biet' (bậc thấp nhất, an toàn nhất). */
function bloomOf(node) {
    return BLOOM_LEVELS.has(node.bloom) ? node.bloom : 'nhan_biet';
}

/** concept_tags của một node, đã lọc theo whitelist backend. */
function conceptTagsOf(node) {
    const skills = node.teaches?.length ? node.teaches : [node.area].filter(Boolean);
    const tags = skills.map((s) => SKILL_TO_CONCEPT_TAG[s]).filter(Boolean);
    return [...new Set(tags)].filter((t) => CONCEPT_TAG_WHITELIST.has(t));
}

/** Node -> lessons doc. `kind` backend chỉ nhận lesson|project; remedial gộp về lesson. */
function toLesson(node, courseId, order) {
    return {
        id: node.id,
        course_id: courseId,
        title_vi: node.title,
        stage: 'A',
        order,
        kind: node.kind === 'project' ? 'project' : 'lesson',
        concept_tags: conceptTagsOf(node),
        prerequisites: [...(node.prerequisites || [])],
        est_minutes: node.estMinutes || 20,
        status: 'published',
        // Bậc thang NB/TH/VD/VDC — giữ nguyên nhãn đã soạn tay ở frontend.
        bloom: bloomOf(node),
        // Pha 5E (chỉ node STEM). 5E là cách SOẠN nội dung cho từng bậc thang,
        // không phải trục thứ hai song song — nên nó đi kèm bloom, không thay bloom.
        ...(node.phase ? { phase_5e: node.phase } : {}),
        ...(node.widget ? { widget: node.widget } : {}),
    };
}

/** Phần dạy của node -> content_item 'slide' (không có gì phải giấu). */
function toSlideItem(node, courseId) {
    return {
        id: `slide_${itemSlug(node.id)}_chuan_01`,
        lesson_id: node.id,
        course_id: courseId,
        type: 'slide',
        variant: { difficulty: 'chuan', grade_voice: 'thcs' },
        skill: [...(node.teaches || [])],
        title_vi: node.title,
        est_minutes: node.estMinutes || 20,
        status: 'published',
        origin: 'frontend_curriculum',
        // Bậc thang nhận thức — tên field theo hợp đồng backend
        // (backend/content/schemas.py CognitiveLevel), giá trị giữ nguyên nhãn
        // đã soạn tay ở frontend.
        cognitive_level: bloomOf(node),
        payload: {
            muc_tieu_vi: node.objective || '',
            khai_niem: [...(node.concepts || [])],
            ly_thuyet_vi: node.theory || '',
            ...(node.example ? { vi_du: { code: node.example.code || '', giai_thich_vi: node.example.explain || '' } } : {}),
            hoat_dong_vi: node.activity || '',
            luyen_tap_vi: node.practice || '',
        },
    };
}

/**
 * Quiz của node -> { item, answerKey }.
 * Item KHÔNG mang `answer`/`explain`: đó là hai field khiến bản frontend chấm
 * được ngay trong trình duyệt. Chúng chuyển hết sang answer_keys.
 */
function toQuizItem(node, courseId) {
    const itemId = `quiz_${itemSlug(node.id)}_chuan_01`;
    const conceptTag = conceptTagsOf(node)[0] || null;

    const questions = node.quiz.map((q, idx) => ({
        idx,
        cau_hoi: q.q,
        lua_chon: [...q.options],
        ...(conceptTag ? { concept_tag: conceptTag } : {}),
        distractor_tags: {},
    }));

    const answerKey = {
        questions: node.quiz.map((q, idx) => ({
            idx,
            correct: q.answer,
            explain_vi: q.explain || '',
        })),
    };

    const item = {
        id: itemId,
        lesson_id: node.id,
        course_id: courseId,
        type: 'quiz',
        variant: { difficulty: 'chuan', grade_voice: 'thcs' },
        skill: [...(node.teaches || [])],
        title_vi: `Kiểm tra nhanh: ${node.title}`,
        est_minutes: Math.max(3, Math.round((node.quiz.length || 1) * 1.5)),
        status: 'published',
        origin: 'frontend_curriculum',
        cognitive_level: bloomOf(node),
        payload: { questions },
    };

    return { item, answerKey };
}

function toCourse(course, order) {
    return {
        id: course.id,
        title_vi: course.title,
        mo_ta_vi: course.subtitle || '',
        grade_min: 6,
        grade_max: 9,
        order,
        status: 'published',
    };
}

/* ---------------------------------------------------------------- chạy ---- */

const { COURSES } = await import(`${CURRICULUM_DIR}/index.js`);

const out = {
    _meta: {
        nguon: 'db/seed/extract-frontend-curriculum.mjs — sinh tự động từ frontend/shared/curriculum/*.js',
        vi_sao: 'Đưa giáo trình và ĐÁP ÁN ra khỏi trình duyệt: đáp án về answer_keys (server-only) để backend chấm, client hết tự chấm được.',
        bac_thang: 'Field `bloom` trên lessons và content_items chính là bậc NB/TH/VD/VDC — nhãn soạn tay ở frontend, không suy ra từ thống kê.',
        khong_sua_tay: 'File sinh ra tự động — sửa giáo trình ở frontend rồi chạy lại script, đừng sửa trực tiếp file JSON.',
    },
    courses: [],
    lessons: [],
    content_items: [],
    answer_keys: {},
};

let courseOrder = 0;
for (const [courseId, course] of Object.entries(COURSES)) {
    courseOrder += 1;
    out.courses.push(toCourse(course, courseOrder));

    let lessonOrder = 0;
    for (const node of course.nodes) {
        lessonOrder += 10;
        out.lessons.push(toLesson(node, courseId, lessonOrder));
        out.content_items.push(toSlideItem(node, courseId));

        if (node.quiz?.length) {
            const { item, answerKey } = toQuizItem(node, courseId);
            out.content_items.push(item);
            out.answer_keys[item.id] = answerKey;
        }
    }
}

/* ---- Chốt chặn: đừng bao giờ ghi đè đáp án thật bằng bộ rỗng -------------
   Frontend đã được gỡ đáp án sau lần di trú đầu, nên lần chạy sau `quiz` chỉ
   còn câu hỏi + phương án. Nếu cứ ghi thẳng thì answer_keys thành rỗng và
   toàn bộ quiz chuyển sang 409 "chưa có đáp án" — hỏng âm thầm đúng kiểu khó
   truy nhất. Ở đây ta giữ lại answer_keys của file cũ và chỉ cập nhật phần
   câu chữ. */
/* Đếm theo `correct` CÓ THẬT, không đếm số lượng key: frontend đã gỡ đáp án thì
   `q.answer` là undefined, JSON.stringify nuốt mất field — bộ key vẫn "đủ 16
   cái" nhưng rỗng ruột. Đếm nhầm chỗ này là ghi đè sạch đáp án mà không báo. */
const quizItemCount = out.content_items.filter((i) => i.type === 'quiz').length;
const coCorrect = Object.values(out.answer_keys)
    .flatMap((k) => k.questions)
    .filter((q) => Number.isInteger(q.correct)).length;
if (quizItemCount > 0 && coCorrect === 0) {
    let cu = null;
    try {
        cu = JSON.parse(readFileSync(OUT_FILE, 'utf8'));
    } catch {
        throw new Error(
            'Frontend không còn đáp án và cũng chưa có seed cũ để giữ lại. ' +
            'Không ghi file rỗng — kiểm tra lại nguồn giáo trình.',
        );
    }
    const giuLai = cu.answer_keys || {};
    const thieu = out.content_items
        .filter((i) => i.type === 'quiz')
        .map((i) => i.id)
        .filter((id) => !giuLai[id]);
    if (thieu.length) {
        throw new Error(
            `Quiz mới chưa có đáp án trong seed cũ: ${thieu.join(', ')}. ` +
            `Thêm đáp án thẳng vào ${OUT_FILE} rồi chạy lại.`,
        );
    }
    out.answer_keys = giuLai;
    console.log(`  ℹ giữ lại ${Object.keys(giuLai).length} answer_keys từ seed cũ (frontend đã sạch đáp án)`);
}

writeFileSync(OUT_FILE, `${JSON.stringify(out, null, 2)}\n`, 'utf8');

const byBloom = out.lessons.reduce((acc, l) => ({ ...acc, [l.bloom]: (acc[l.bloom] || 0) + 1 }), {});
console.log(`✓ ${OUT_FILE}`);
console.log(`  courses=${out.courses.length} lessons=${out.lessons.length} ` +
    `content_items=${out.content_items.length} answer_keys=${Object.keys(out.answer_keys).length}`);
console.log(`  bậc thang:`, byBloom);
