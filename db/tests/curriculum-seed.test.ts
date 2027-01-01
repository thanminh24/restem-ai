/**
 * Seed giáo trình sinh từ frontend phải khớp nguồn — và tuyệt đối không mang đáp án.
 *
 * `db/seed/extract-frontend-curriculum.mjs` bê giáo trình ở
 * `frontend/shared/curriculum/*.js` sang schema backend. Hai điều phải giữ:
 *
 *   1. Không trôi nội dung — bài, bậc thang bloom, prerequisite, câu hỏi và
 *      phương án phải y hệt bản soạn tay. Seed lệch nghĩa là học sinh học một
 *      đằng, backend chấm một nẻo.
 *   2. Không lọt đáp án — `content_items` là thứ client đọc được. Đáp án chỉ
 *      được nằm ở `answer_keys` (rules DENY client, xem db/firestore.rules).
 *      Đây chính là lý do tồn tại của cả bước migrate: bản cũ nhét `answer`
 *      thẳng vào JS trình duyệt nên mở DevTools là thấy hết.
 *
 * Chạy lại extractor rồi chạy test này mỗi khi sửa giáo trình.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, test } from 'vitest';

const SEED_PATH = fileURLToPath(new URL('../seed/curriculum_from_frontend.json', import.meta.url));
const CURRICULUM_INDEX = fileURLToPath(
  new URL('../../frontend/shared/curriculum/index.js', import.meta.url),
);

interface Seed {
  courses: Array<{ id: string; status: string }>;
  lessons: Array<{
    id: string;
    course_id: string;
    title_vi: string;
    bloom: string;
    prerequisites: string[];
    concept_tags: string[];
    status: string;
  }>;
  content_items: Array<{
    id: string;
    lesson_id: string;
    type: string;
    cognitive_level: string;
    payload: Record<string, unknown>;
  }>;
  answer_keys: Record<string, { questions: Array<{ idx: number; correct: number; explain_vi: string }> }>;
}

const seed: Seed = JSON.parse(readFileSync(SEED_PATH, 'utf8'));
const { COURSES } = (await import(CURRICULUM_INDEX)) as {
  COURSES: Record<string, { id: string; nodes: any[] }>;
};

const allNodes = Object.entries(COURSES).flatMap(([courseId, course]) =>
  course.nodes.map((node: any) => ({ courseId, node })),
);
const quizNodes = allNodes.filter(({ node }) => node.quiz?.length);
const quizItemId = (nodeId: string) => `quiz_${nodeId.replace(/-/g, '_')}_chuan_01`;

const CONCEPT_TAG_WHITELIST = new Set([
  'bien_so', 'kieu_du_lieu', 'nhap_xuat', 'toan_tu', 'dieu_kien',
  'dieu_kien_long', 'vong_lap', 'vong_lap_long', 'ham', 'tham_so',
  'danh_sach', 'chuoi_ky_tu', 'su_kien_block', 'go_loi', 'thuat_toan',
]);

const BLOOM_LEVELS = ['nhan_biet', 'thong_hieu', 'van_dung', 'van_dung_cao'];

describe('seed giáo trình khớp nguồn frontend', () => {
  test('mọi node đều thành một lesson', () => {
    expect(seed.lessons).toHaveLength(allNodes.length);
    for (const { node } of allNodes) {
      expect(seed.lessons.find((l) => l.id === node.id)).toBeDefined();
    }
  });

  test('bậc thang bloom giữ nguyên nhãn soạn tay', () => {
    for (const { node } of allNodes) {
      const lesson = seed.lessons.find((l) => l.id === node.id)!;
      expect(lesson.bloom).toBe(node.bloom ?? 'nhan_biet');
      expect(BLOOM_LEVELS).toContain(lesson.bloom);
    }
  });

  test('tiêu đề và prerequisite không trôi', () => {
    for (const { node } of allNodes) {
      const lesson = seed.lessons.find((l) => l.id === node.id)!;
      expect(lesson.title_vi).toBe(node.title);
      expect([...lesson.prerequisites].sort()).toEqual([...(node.prerequisites ?? [])].sort());
    }
  });

  test('prerequisite chỉ trỏ tới bài có thật (DAG khép kín)', () => {
    const ids = new Set(seed.lessons.map((l) => l.id));
    for (const lesson of seed.lessons) {
      for (const prereq of lesson.prerequisites) expect(ids).toContain(prereq);
    }
  });

  test('concept_tags nằm trong whitelist backend', () => {
    for (const lesson of seed.lessons) {
      for (const tag of lesson.concept_tags) expect(CONCEPT_TAG_WHITELIST).toContain(tag);
    }
  });

  test('mọi content_item mang bậc thang hợp lệ (dữ liệu cho ladder)', () => {
    for (const item of seed.content_items) {
      expect(BLOOM_LEVELS).toContain(item.cognitive_level);
    }
  });

  test('bậc của item khớp bậc của bài chứa nó', () => {
    for (const item of seed.content_items) {
      const lesson = seed.lessons.find((l) => l.id === item.lesson_id)!;
      expect(item.cognitive_level).toBe(lesson.bloom);
    }
  });

  test('mọi course/lesson đều published (học sinh mới thấy được)', () => {
    for (const course of seed.courses) expect(course.status).toBe('published');
    for (const lesson of seed.lessons) expect(lesson.status).toBe('published');
  });
});

describe('quiz: câu hỏi sang content_items, đáp án sang answer_keys', () => {
  test('mỗi node có quiz sinh đúng một item + một answer key', () => {
    expect(Object.keys(seed.answer_keys)).toHaveLength(quizNodes.length);
    for (const { node } of quizNodes) {
      const id = quizItemId(node.id);
      expect(seed.content_items.find((i) => i.id === id)).toBeDefined();
      expect(seed.answer_keys[id]).toBeDefined();
    }
  });

  test('câu hỏi và phương án giữ nguyên, đúng thứ tự', () => {
    for (const { node } of quizNodes) {
      const item = seed.content_items.find((i) => i.id === quizItemId(node.id))!;
      const questions = item.payload.questions as Array<{ cau_hoi: string; lua_chon: string[] }>;
      expect(questions).toHaveLength(node.quiz.length);
      node.quiz.forEach((q: any, i: number) => {
        expect(questions[i].cau_hoi).toBe(q.q);
        expect(questions[i].lua_chon).toEqual(q.options);
      });
    }
  });

  test('mỗi câu trong answer_key có đáp án là số nguyên hợp lệ', () => {
    // Sau bước di trú, seed là NGUỒN SỰ THẬT của đáp án (frontend đã gỡ sạch),
    // nên không còn đối chiếu ngược lên frontend được nữa. Thứ phải canh ở đây
    // là đáp án còn nguyên vẹn: từng câu có `correct` là số nguyên trỏ đúng vào
    // một phương án có thật.
    for (const { node } of quizNodes) {
      const itemId = quizItemId(node.id);
      const key = seed.answer_keys[itemId];
      const item = seed.content_items.find((i) => i.id === itemId)!;
      const questions = item.payload.questions as Array<{ lua_chon: string[] }>;

      expect(key.questions).toHaveLength(questions.length);
      key.questions.forEach((q, i) => {
        expect(Number.isInteger(q.correct)).toBe(true);
        expect(q.correct).toBeGreaterThanOrEqual(0);
        expect(q.correct).toBeLessThan(questions[i].lua_chon.length);
      });
    }
  });
});

// Chốt chặn của bước di trú: trình duyệt không được cầm đáp án nữa.
// Test này đỏ = ai đó đã trả đáp án về `frontend/shared/curriculum/*.js`, và
// mọi việc chấm server-side lại thành vô nghĩa vì mở DevTools là đọc được.
describe('giáo trình frontend không còn đáp án nào', () => {
  test('không node nào còn field đáp án trong quiz', () => {
    for (const { node } of allNodes) {
      for (const q of node.quiz ?? []) {
        expect(q).not.toHaveProperty('answer');
        expect(q).not.toHaveProperty('explain');
      }
    }
  });

  test('bank placement phía client cũng không còn đáp án', () => {
    for (const course of Object.values(COURSES) as any[]) {
      for (const q of course.placement?.questions ?? []) {
        expect(q).not.toHaveProperty('answerIndex');
      }
    }
  });

  test('câu hỏi và phương án vẫn còn để hiển thị', () => {
    // Gỡ đáp án nhưng không được gỡ nhầm đề bài.
    expect(quizNodes.length).toBeGreaterThan(0);
    for (const { node } of quizNodes) {
      for (const q of node.quiz) {
        expect(typeof q.q).toBe('string');
        expect(q.options.length).toBeGreaterThan(1);
      }
    }
  });
});

// Nhóm test quan trọng nhất của file: nếu nó đỏ, đáp án đã quay lại phía client.
describe('không có đáp án nào lọt vào content_items', () => {
  test('không còn field đáp án trong toàn bộ content_items', () => {
    const blob = JSON.stringify(seed.content_items);
    for (const marker of ['"correct"', '"answer"', '"answerIndex"', '"explain_vi"']) {
      expect(blob).not.toContain(marker);
    }
  });

  test('payload quiz chỉ có đúng các field được phép', () => {
    const allowed = new Set(['idx', 'cau_hoi', 'lua_chon', 'concept_tag', 'distractor_tags']);
    for (const item of seed.content_items.filter((i) => i.type === 'quiz')) {
      const questions = item.payload.questions as Array<Record<string, unknown>>;
      for (const q of questions) {
        for (const field of Object.keys(q)) expect(allowed).toContain(field);
      }
    }
  });

  test('giá trị đáp án không suy ngược được từ item (kể cả khớp chuỗi)', () => {
    for (const { node } of quizNodes) {
      const itemId = quizItemId(node.id);
      const item = seed.content_items.find((i) => i.id === itemId)!;
      const key = seed.answer_keys[itemId];
      const questions = item.payload.questions as Array<Record<string, unknown>>;

      questions.forEach((q, i) => {
        // Đối chiếu với answer_key (nguồn sự thật của đáp án sau di trú), KHÔNG
        // đối chiếu với frontend — frontend đã sạch nên so ở đó là so với
        // undefined, test luôn xanh mà chẳng kiểm được gì.
        const dapAn = key.questions[i];
        // Bỏ `idx` ra trước khi soi: đó là THỨ TỰ câu hỏi, trùng số với đáp án
        // là chuyện ngẫu nhiên (câu idx=1 mà đáp án cũng là 1) chứ không phải rò.
        const { idx: _viTri, ...phanConLai } = q;
        expect(Object.values(phanConLai)).not.toContain(dapAn.correct);
        // Lời giải thích hé lộ đáp án nên cũng không được đi kèm câu hỏi.
        if (dapAn.explain_vi) expect(JSON.stringify(q)).not.toContain(dapAn.explain_vi);
      });
    }
  });
});
