/**
 * Ma trận test Firestore rules v2 (SPEC.md §4.4 + specs/p0-nen/spec.md workstream B
 * + specs/p1-content-factory/spec.md workstream D: courses/lessons published-only,
 * answer_keys/pipeline_runs/render_jobs/llm_cache client DENY toàn bộ).
 *
 * Chạy trong emulator: `npm run test:rules` (từ db/ hoặc root).
 * `firebase emulators:exec` set sẵn FIRESTORE_EMULATOR_HOST cho tiến trình con —
 * initializeTestEnvironment tự nhận host/port từ env.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import {
  assertFails,
  assertSucceeds,
  initializeTestEnvironment,
  type RulesTestEnvironment,
} from '@firebase/rules-unit-testing';
import { addDoc, collection, deleteDoc, doc, getDoc, getDocs, query, setDoc, updateDoc, where } from 'firebase/firestore';
import { afterAll, beforeAll, beforeEach, describe, test } from 'vitest';

const PROJECT_ID = 'restem-local';
const RULES_PATH = fileURLToPath(new URL('../firestore.rules', import.meta.url));

// UID cố định cho từng vai trong ma trận
const UID = {
  student: 'student1-uid',
  studentKhac: 'student2-uid',
  teacher: 'teacher1-uid',
  content: 'content1-uid',
  reviewer: 'reviewer1-uid',
  admin: 'admin1-uid',
  thieuClaim: 'norole-uid',
} as const;

let testEnv: RulesTestEnvironment;

/** Firestore client theo vai (custom claim `role` trong token). */
function dbAs(uid: string, role?: string) {
  const claims = role ? { role } : {};
  return testEnv.authenticatedContext(uid, claims).firestore();
}

function dbKhachVangLai() {
  return testEnv.unauthenticatedContext().firestore();
}

/** Seed dữ liệu mẫu bằng Admin (bypass rules) — mô phỏng backend Admin SDK ghi. */
async function seedFixtures() {
  await testEnv.withSecurityRulesDisabled(async (ctx) => {
    const db = ctx.firestore();

    // users
    await setDoc(doc(db, `users/${UID.student}`), {
      uid: UID.student,
      email: 'student1@example.com',
      role: 'student',
      xp: 10,
    });
    await setDoc(doc(db, `users/${UID.studentKhac}`), {
      uid: UID.studentKhac,
      email: 'student2@example.com',
      role: 'student',
      xp: 20,
    });

    // content_items (schema D5)
    await setDoc(doc(db, 'content_items/bai-published'), {
      title: 'Bài học đã xuất bản',
      status: 'published',
    });
    await setDoc(doc(db, 'content_items/bai-draft'), {
      title: 'Bài học nháp',
      status: 'draft',
    });

    // legacy chứa answer key
    await setDoc(doc(db, 'quizzes/quiz-1'), {
      authorId: UID.teacher,
      questions: [{ prompt: 'Câu hỏi?', correct: 'Phương án A' }],
    });
    await setDoc(doc(db, 'lectures/lecture-1'), {
      authorId: UID.teacher,
      exercises: [{ prompt: 'Bài tập', answer_key: 'Đáp án mẫu' }],
    });

    // courses/lessons — schema mới P1 (đè legacy, spec P1 "Seed + rules delta")
    await setDoc(doc(db, 'courses/course-published'), {
      title_vi: 'Nhập môn lập trình',
      grade_min: 6,
      grade_max: 9,
      status: 'published',
    });
    await setDoc(doc(db, 'courses/course-draft'), {
      title_vi: 'Khóa đang soạn',
      status: 'draft',
    });
    await setDoc(doc(db, 'lessons/lesson-published'), {
      course_id: 'course-published',
      title_vi: 'Vòng lặp: lặp lại N lần',
      concept_tags: ['vong_lap'],
      status: 'published',
    });
    await setDoc(doc(db, 'lessons/lesson-draft'), {
      course_id: 'course-published',
      title_vi: 'Bài đang soạn',
      concept_tags: ['ham'],
      status: 'draft',
    });

    // legacy khác
    await setDoc(doc(db, 'curricula/curr-pending'), { title: 'Giáo trình chờ', status: 'pending' });

    // fail-closed: doc THIẾU cả status lẫn isPublic → vai không-elevated DENY
    await setDoc(doc(db, 'lessons/lesson-khong-status'), {
      course_id: 'course-published',
      title_vi: 'Bài legacy thiếu status',
      concept_tags: ['bien_so'],
    });
    await setDoc(doc(db, 'curricula/curr-khong-field'), {
      title: 'Giáo trình legacy thiếu status/isPublic',
    });
    await setDoc(doc(db, 'posts/post-cong-khai'), { title: 'Bài đăng công khai', isPublic: true });
    await setDoc(doc(db, 'posts/post-an'), { title: 'Bài đăng ẩn', isPublic: false });

    // Bài cộng đồng do client đăng (shape của shared/schema.js buildPost/buildProject)
    await setDoc(doc(db, 'posts/post-cua-student'), {
      type: 'quick_post',
      title: 'Bài của student1',
      summary: 'Bài của student1',
      status: 'approved',
      is_verified: false,
      author_id: UID.student,
      author_name: 'Student Một',
      created_at: 1_000,
      likes: [],
      executions: 0,
    });
    await setDoc(doc(db, 'projects/du-an-cua-student'), {
      title: 'Dự án của student1',
      summary: 'Tái chế chai nhựa',
      type: 'community',
      status: 'approved',
      is_verified: false,
      author_id: UID.student,
      author_name: 'Student Một',
      created_at: 1_000,
      likes: [UID.studentKhac],
      executions: 3,
    });
    await setDoc(doc(db, 'posts/post-da-duyet'), {
      type: 'community',
      title: 'Bài đã được admin gắn tích xanh',
      status: 'approved',
      is_verified: true,
      author_id: UID.student,
      created_at: 1_000,
      likes: [],
      executions: 0,
    });
    await setDoc(doc(db, 'posts/post-bi-go'), {
      type: 'quick_post',
      title: 'Bài bị gỡ',
      status: 'rejected',
      is_verified: false,
      author_id: UID.student,
      created_at: 1_000,
      likes: [],
      executions: 0,
    });

    // P1 server-only tuyệt đối — client mọi vai DENY đọc lẫn ghi
    await setDoc(doc(db, 'answer_keys/bai-published'), {
      questions: [{ idx: 0, correct: 1, explain_vi: 'Vì vòng lặp giúp lặp lại không cần chép tay' }],
    });
    await setDoc(doc(db, 'pipeline_runs/run-1'), {
      lesson_id: 'lesson-published',
      current_step: 2,
      created_by: UID.content,
    });
    await setDoc(doc(db, 'render_jobs/job-1'), {
      item_id: 'bai-published',
      status: 'queued',
      script_vi: 'Xin chào các em',
    });
    await setDoc(doc(db, 'llm_cache/hash-abc'), { model: 'gemini', response: '{}' });

    // P4 (workstream C): bài luyện code — content_item exercise ĐÃ published
    // (học sinh đọc được ĐỀ), nhưng answer_keys (tests_all ẩn + solution_code)
    // vẫn DENY tuyệt đối phía client — gian lận tự khai điểm không lấy được đáp án
    await setDoc(doc(db, 'content_items/bt-code-published'), {
      title_vi: 'Luyện code: in tổng các số từ 1 đến N',
      type: 'exercise',
      status: 'published',
      payload: {
        kind_practice: 'python',
        starter_code: 'n = int(input())\n',
        tests_public: [{ idx: 0, kind: 'stdout', input: '3', expected: '6' }],
        hints: ['Gợi ý hướng: dùng vòng lặp cộng dồn.', 'Gợi ý cụ thể: for i in range(1, n+1).'],
      },
    });
    await setDoc(doc(db, 'answer_keys/bt-code-published'), {
      solution_code: 'print(sum(range(1, int(input()) + 1)))\n',
      tests_all: [
        { idx: 0, kind: 'stdout', input: '3', expected: '6', skill: 'vong_lap' },
        { idx: 1, kind: 'stdout', input: '10', expected: '55', skill: 'vong_lap' },
      ],
    });

    // dữ liệu cá nhân + server-only
    await setDoc(doc(db, 'mastery_scores/ms-student1'), { userId: UID.student, score: 0.7 });
    await setDoc(doc(db, 'events/evt-student1'), { userId: UID.student, type: 'lesson_completed' });
    await setDoc(doc(db, 'recommendation_logs/log-student1'), {
      userId: UID.student,
      reason_vi: 'Em vừa nắm vững kỹ năng biến số',
    });
    await setDoc(doc(db, `learner_profiles/${UID.student}`), {
      userId: UID.student,
      mastery: { 'skill-bien-so': 0.7 },
    });
    await setDoc(doc(db, 'xp_ledger/xp-student1'), { userId: UID.student, delta: 10 });
    await setDoc(doc(db, 'review_queue/rq-1'), { contentId: 'bai-draft', state: 'pending' });
    await setDoc(doc(db, 'rules_config/r1'), { ruleId: 'R1', enabled: true });

    // P2 (workstream C): schema field mới — events.student_uid,
    // recommendation_logs.student_id (§5.4 nguyên văn), teacher_overrides, demo_state
    await setDoc(doc(db, 'rules_config/R1_mastery_thap'), {
      ruleId: 'R1_mastery_thap',
      priority: 20,
      enabled: true,
      params: { mastery_below: 0.4, min_n_obs: 6 },
      reason_vi_template: 'Em làm đúng {quiz_score} câu về {skill}...',
      description_vi: 'mastery < 0.4 sau quiz (n ≥ 6) → chèn bài 🟢 củng cố',
    });
    await setDoc(doc(db, 'events/evt-p2-student1'), {
      student_uid: UID.student,
      type: 'quiz_submit',
      payload: { skill: 'vong_lap', correct: 1, total: 4 },
      at: '2026-07-21T19:42:03+00:00',
    });
    await setDoc(doc(db, 'recommendation_logs/log-p2-student1'), {
      student_id: UID.student,
      timestamp: '2026-07-21T19:42:03+00:00',
      trigger_event: 'quiz_submit',
      inputs: { skill: 'vong_lap', mastery_before: 0.35, mastery_after: 0.28 },
      rule_fired: 'R1_mastery_thap',
      recommendation: { content_id: 'bt_vonglap_cungco_03', variant: '🟢 củng cố' },
      reason_vi: 'Em làm đúng 1/4 câu về vòng lặp...',
      teacher_override: null,
    });
    await setDoc(doc(db, 'teacher_overrides/ov-1'), {
      student_uid: UID.student,
      teacher_uid: UID.teacher,
      content_id: 'bai-published',
      until: '2026-07-28T00:00:00+00:00',
      reason_vi: 'Cô muốn em ôn lại phần này trước',
      at: '2026-07-21T00:00:00+00:00',
    });
    await setDoc(doc(db, 'demo_state/clock'), {
      offset_days: 3,
      set_at: '2026-07-21T00:00:00+00:00',
    });

    // P3 (workstream C): attempts (bài làm quiz — field student_uid) +
    // xp_ledger khóa tất định {uid}__{reason}__{ref} (spec P3 "Collections")
    await setDoc(doc(db, 'attempts/att-student1'), {
      student_uid: UID.student,
      item_id: 'quiz_blockly_loops_chuan_01',
      kind: 'quiz',
      answers: [0, 2, 1, 3],
      score_pct: 75,
      at: '2026-07-22T13:00:00+00:00',
    });
    await setDoc(
      doc(db, `xp_ledger/${UID.student}__quiz_pass__quiz_blockly_loops_chuan_01`),
      {
        student_uid: UID.student,
        delta: 20,
        reason: 'quiz_pass',
        ref: 'quiz_blockly_loops_chuan_01',
        at: '2026-07-22T13:00:05+00:00',
      },
    );

    // P5 (workstream C): stem_projects (đọc đăng nhập) + stem_submissions (DENY
    // read mọi vai — vision chỉ qua API) + feed_posts (đọc đăng nhập, write DENY)
    await setDoc(doc(db, 'stem_projects/den-ngu-chai'), {
      title_vi: 'Đèn ngủ từ chai nhựa',
      difficulty: 'de',
      age_min: 8,
      age_max: 15,
      materials: { plastic_bottle: 1 },
      concept_tags: ['vong_lap', 'dieu_kien'],
      safety_warnings: ['Nhờ người lớn khi cắt và khi dùng đèn/điện.'],
    });
    await setDoc(doc(db, 'stem_submissions/sub-student1'), {
      student_uid: UID.student,
      lesson_id: 'blockly-loops',
      project_id: 'den-ngu-chai',
      photo_path: 'stem/sub-student1.jpg',
      praise_vi: 'Hoan hô em! Em đã gom đủ vật liệu và bắt tay vào làm.',
      vision_feedback_vi: 'Nhận xét chi tiết chờ duyệt — chỉ GV thấy.',
      status: 'pending_review',
      at: '2026-07-24T09:00:00+00:00',
    });
    await setDoc(doc(db, 'feed_posts/post-lop-1'), {
      student_uid: UID.student,
      ten_hien_thi: 'Học sinh 1',
      project_title_vi: 'Đèn ngủ từ chai nhựa',
      photo_path: 'stem/sub-student1.jpg',
      feedback_vi: 'Sản phẩm rất sáng tạo, em làm tốt lắm!',
      at: '2026-07-24T10:00:00+00:00',
    });
  });
}

beforeAll(async () => {
  testEnv = await initializeTestEnvironment({
    projectId: PROJECT_ID,
    firestore: { rules: readFileSync(RULES_PATH, 'utf8') },
  });
});

beforeEach(async () => {
  await testEnv.clearFirestore();
  await seedFixtures();
});

afterAll(async () => {
  await testEnv.cleanup();
});

// ---------------------------------------------------------------------------
describe('content_items — học sinh chỉ thấy published (bất biến I2)', () => {
  test('học sinh đọc được content_items đã published', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, 'content_items/bai-published')));
  });

  test('học sinh KHÔNG đọc được content_items draft', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'content_items/bai-draft')));
  });

  test('học sinh KHÔNG list được content_items khi query không lọc published', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDocs(collection(db, 'content_items')));
  });

  test('học sinh list được content_items khi query lọc status == published', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(
      getDocs(query(collection(db, 'content_items'), where('status', '==', 'published'))),
    );
  });

  test('content đọc được content_items draft (đội nội dung)', async () => {
    const db = dbAs(UID.content, 'content');
    await assertSucceeds(getDoc(doc(db, 'content_items/bai-draft')));
  });

  test('reviewer đọc được content_items draft', async () => {
    const db = dbAs(UID.reviewer, 'reviewer');
    await assertSucceeds(getDoc(doc(db, 'content_items/bai-draft')));
  });

  test('user thiếu claim role bị coi là student — KHÔNG đọc được draft', async () => {
    const db = dbAs(UID.thieuClaim);
    await assertFails(getDoc(doc(db, 'content_items/bai-draft')));
  });

  test('khách chưa đăng nhập KHÔNG đọc được content_items published', async () => {
    const db = dbKhachVangLai();
    await assertFails(getDoc(doc(db, 'content_items/bai-published')));
  });

  test('client KHÔNG ghi được content_items (kể cả vai admin — chỉ backend ghi)', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(
      setDoc(doc(db, 'content_items/bai-moi'), { title: 'Chèn từ client', status: 'published' }),
    );
  });
});

// ---------------------------------------------------------------------------
describe('users — hồ sơ riêng tư, client không ghi', () => {
  test('học sinh đọc được hồ sơ của chính mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, `users/${UID.student}`)));
  });

  test('học sinh KHÔNG đọc được hồ sơ của bạn', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, `users/${UID.studentKhac}`)));
  });

  test('giáo viên đọc được hồ sơ học sinh', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, `users/${UID.student}`)));
  });

  test('user KHÔNG tự sửa role của mình từ client', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(updateDoc(doc(db, `users/${UID.student}`), { role: 'admin' }));
  });

  test('user KHÔNG tự cộng xp của mình từ client', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(updateDoc(doc(db, `users/${UID.student}`), { xp: 999999 }));
  });

  test('client KHÔNG tự tạo hồ sơ user mới', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(setDoc(doc(db, 'users/uid-tu-tao'), { uid: 'uid-tu-tao', role: 'admin' }));
  });
});

// ---------------------------------------------------------------------------
describe('legacy quizzes/lectures — chứa answer key, học sinh không đọc trực tiếp', () => {
  test('học sinh KHÔNG đọc trực tiếp quizzes (answer key)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'quizzes/quiz-1')));
  });

  test('học sinh KHÔNG đọc trực tiếp lectures (answer key trong exercises)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'lectures/lecture-1')));
  });

  test('giáo viên đọc được quizzes', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, 'quizzes/quiz-1')));
  });

  test('client KHÔNG ghi được quizzes', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(setDoc(doc(db, 'quizzes/quiz-moi'), { authorId: UID.teacher }));
  });
});

// ---------------------------------------------------------------------------
describe('P1 courses/lessons — student/teacher chỉ đọc published, client write DENY', () => {
  test('học sinh đọc được lessons published', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, 'lessons/lesson-published')));
  });

  test('học sinh KHÔNG đọc được lessons draft', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'lessons/lesson-draft')));
  });

  test('học sinh list được lessons khi query lọc status == published', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(
      getDocs(query(collection(db, 'lessons'), where('status', '==', 'published'))),
    );
  });

  test('giáo viên KHÔNG đọc được lessons draft (chỉ content team thấy draft)', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(getDoc(doc(db, 'lessons/lesson-draft')));
  });

  test('content đọc được lessons draft (đội nội dung)', async () => {
    const db = dbAs(UID.content, 'content');
    await assertSucceeds(getDoc(doc(db, 'lessons/lesson-draft')));
  });

  test('học sinh đọc được courses published', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, 'courses/course-published')));
  });

  test('học sinh KHÔNG đọc được courses draft', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'courses/course-draft')));
  });

  test('reviewer đọc được courses draft', async () => {
    const db = dbAs(UID.reviewer, 'reviewer');
    await assertSucceeds(getDoc(doc(db, 'courses/course-draft')));
  });

  test('khách chưa đăng nhập KHÔNG đọc được lessons published', async () => {
    const db = dbKhachVangLai();
    await assertFails(getDoc(doc(db, 'lessons/lesson-published')));
  });

  test('học sinh KHÔNG ghi lessons từ client', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(setDoc(doc(db, 'lessons/lesson-moi'), { status: 'published' }));
  });

  test('client KHÔNG ghi được courses (kể cả vai admin — chỉ backend ghi)', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(
      setDoc(doc(db, 'courses/course-moi'), { title_vi: 'Chèn từ client', status: 'published' }),
    );
  });
});

// ---------------------------------------------------------------------------
describe('P1 server-only tuyệt đối — answer_keys/pipeline_runs/render_jobs/llm_cache client DENY', () => {
  test('học sinh KHÔNG đọc được answer_keys (kể cả của item đã published)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'answer_keys/bai-published')));
  });

  test('content KHÔNG đọc được answer_keys trực tiếp từ client', async () => {
    const db = dbAs(UID.content, 'content');
    await assertFails(getDoc(doc(db, 'answer_keys/bai-published')));
  });

  test('admin cũng KHÔNG đọc/ghi answer_keys từ client (chỉ backend Admin SDK)', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(getDoc(doc(db, 'answer_keys/bai-published')));
    await assertFails(
      setDoc(doc(db, 'answer_keys/bai-gia'), { questions: [{ idx: 0, correct: 0 }] }),
    );
  });

  test('content KHÔNG đọc được llm_cache', async () => {
    const db = dbAs(UID.content, 'content');
    await assertFails(getDoc(doc(db, 'llm_cache/hash-abc')));
  });

  test('content KHÔNG đọc được pipeline_runs trực tiếp (chỉ qua API backend)', async () => {
    const db = dbAs(UID.content, 'content');
    await assertFails(getDoc(doc(db, 'pipeline_runs/run-1')));
  });

  test('reviewer KHÔNG đọc được render_jobs trực tiếp', async () => {
    const db = dbAs(UID.reviewer, 'reviewer');
    await assertFails(getDoc(doc(db, 'render_jobs/job-1')));
  });

  test('client KHÔNG ghi được pipeline_runs/render_jobs/llm_cache', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(setDoc(doc(db, 'pipeline_runs/run-gia'), { current_step: 8 }));
    await assertFails(setDoc(doc(db, 'render_jobs/job-gia'), { status: 'done' }));
    await assertFails(setDoc(doc(db, 'llm_cache/hash-gia'), { response: 'x' }));
  });
});

// ---------------------------------------------------------------------------
describe('P4 delta: answer_keys bài luyện code — client DENY kể cả item đã published', () => {
  test('học sinh ĐỌC được ĐỀ bài luyện code đã published (content_items)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, 'content_items/bt-code-published')));
  });

  test('học sinh KHÔNG đọc được answer_keys bài luyện code (tests_all ẩn + solution_code)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'answer_keys/bt-code-published')));
  });

  test('teacher KHÔNG đọc được answer_keys bài luyện code từ client', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(getDoc(doc(db, 'answer_keys/bt-code-published')));
  });

  test('content KHÔNG đọc được answer_keys bài luyện code từ client', async () => {
    const db = dbAs(UID.content, 'content');
    await assertFails(getDoc(doc(db, 'answer_keys/bt-code-published')));
  });

  test('admin cũng KHÔNG đọc/ghi answer_keys bài luyện code (chỉ backend Admin SDK re-run)', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(getDoc(doc(db, 'answer_keys/bt-code-published')));
    await assertFails(
      setDoc(doc(db, 'answer_keys/bt-code-gia'), {
        solution_code: 'print(0)',
        tests_all: [{ idx: 0, kind: 'stdout', input: '', expected: '0', skill: 'vong_lap' }],
      }),
    );
  });
});

// ---------------------------------------------------------------------------
describe('fail-closed: doc thiếu status/isPublic → vai không-elevated DENY', () => {
  test('lessons thiếu status: học sinh KHÔNG đọc được', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'lessons/lesson-khong-status')));
  });

  test('lessons thiếu status: giáo viên KHÔNG đọc được (lessons chỉ content team thấy ngoài published)', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(getDoc(doc(db, 'lessons/lesson-khong-status')));
  });

  test('lessons thiếu status: content đọc được', async () => {
    const db = dbAs(UID.content, 'content');
    await assertSucceeds(getDoc(doc(db, 'lessons/lesson-khong-status')));
  });

  test('lessons thiếu status: admin đọc được', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertSucceeds(getDoc(doc(db, 'lessons/lesson-khong-status')));
  });

  test('curricula legacy thiếu cả status lẫn isPublic: học sinh KHÔNG đọc được', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'curricula/curr-khong-field')));
  });

  test('curricula legacy thiếu field: user thiếu claim role cũng KHÔNG đọc được', async () => {
    const db = dbAs(UID.thieuClaim);
    await assertFails(getDoc(doc(db, 'curricula/curr-khong-field')));
  });

  test('curricula legacy thiếu field: teacher (elevated) vẫn đọc được', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, 'curricula/curr-khong-field')));
  });

  test('posts legacy chỉ có isPublic nhưng thiếu status: học sinh KHÔNG đọc được', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'posts/post-cong-khai')));
  });

  test('posts legacy isPublic false và thiếu status: học sinh KHÔNG đọc được', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'posts/post-an')));
  });
});

// ---------------------------------------------------------------------------
describe('legacy curricula/progress — khóa theo visibility, write DENY', () => {
  test('học sinh KHÔNG đọc được curricula status=pending', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'curricula/curr-pending')));
  });

  test('học sinh KHÔNG ghi progress từ client (trước đây cho phép — nay khóa)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, 'progress/p-moi'), { userId: UID.student, lectureId: 'lecture-1' }),
    );
  });
});

// ---------------------------------------------------------------------------
describe('mastery_scores — chính chủ + teacher/admin đọc, client không ghi', () => {
  test('học sinh KHÔNG ghi mastery_scores từ client', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, 'mastery_scores/ms-gian-lan'), { userId: UID.student, score: 1.0 }),
    );
  });

  test('học sinh KHÔNG tự sửa mastery_scores của mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(updateDoc(doc(db, 'mastery_scores/ms-student1'), { score: 1.0 }));
  });

  test('học sinh đọc được mastery_scores của chính mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, 'mastery_scores/ms-student1')));
  });

  test('học sinh KHÔNG đọc được mastery_scores của bạn', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertFails(getDoc(doc(db, 'mastery_scores/ms-student1')));
  });
});

// ---------------------------------------------------------------------------
describe('server-only: events / recommendation_logs / learner_profiles / xp_ledger', () => {
  test('học sinh KHÔNG ghi events từ client (append chỉ qua backend)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(setDoc(doc(db, 'events/evt-gia'), { userId: UID.student, type: 'fake' }));
  });

  test('học sinh KHÔNG ghi recommendation_logs từ client', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, 'recommendation_logs/log-gia'), { userId: UID.student, reason_vi: 'giả' }),
    );
  });

  test('ngay cả admin cũng KHÔNG ghi events từ client (chỉ Admin SDK backend)', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(setDoc(doc(db, 'events/evt-admin'), { userId: UID.admin, type: 'x' }));
  });

  test('học sinh đọc được recommendation_logs CỦA MÌNH', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, 'recommendation_logs/log-student1')));
  });

  test('học sinh KHÔNG đọc được recommendation_logs của bạn', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertFails(getDoc(doc(db, 'recommendation_logs/log-student1')));
  });

  test('content team KHÔNG đọc được learner_profiles (chỉ số liệu gộp qua API)', async () => {
    const db = dbAs(UID.content, 'content');
    await assertFails(getDoc(doc(db, `learner_profiles/${UID.student}`)));
  });

  test('học sinh đọc được learner_profile của chính mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, `learner_profiles/${UID.student}`)));
  });

  test('giáo viên đọc được learner_profile của học sinh', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, `learner_profiles/${UID.student}`)));
  });

  test('học sinh KHÔNG ghi learner_profiles từ client', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, `learner_profiles/${UID.student}`), { userId: UID.student, mastery: {} }),
    );
  });

  test('học sinh KHÔNG ghi xp_ledger từ client', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(setDoc(doc(db, 'xp_ledger/xp-gia'), { userId: UID.student, delta: 9999 }));
  });

  test('reviewer đọc được review_queue, học sinh thì KHÔNG', async () => {
    const dbReviewer = dbAs(UID.reviewer, 'reviewer');
    await assertSucceeds(getDoc(doc(dbReviewer, 'review_queue/rq-1')));
    const dbStudent = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(dbStudent, 'review_queue/rq-1')));
  });

  test('client KHÔNG ghi rules_config (config-as-data chỉ backend ghi)', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(setDoc(doc(db, 'rules_config/r99'), { ruleId: 'R99', enabled: false }));
  });
});

// ---------------------------------------------------------------------------
describe('P2 delta: rules_config CHỈ teacher/admin đọc, write DENY', () => {
  test('teacher đọc được rules_config', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, 'rules_config/R1_mastery_thap')));
  });

  test('admin đọc được rules_config', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertSucceeds(getDoc(doc(db, 'rules_config/R1_mastery_thap')));
  });

  test('học sinh KHÔNG đọc được rules_config', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'rules_config/R1_mastery_thap')));
  });

  test('content KHÔNG đọc được rules_config (spec P2: chỉ teacher/admin)', async () => {
    const db = dbAs(UID.content, 'content');
    await assertFails(getDoc(doc(db, 'rules_config/R1_mastery_thap')));
  });

  test('reviewer KHÔNG đọc được rules_config', async () => {
    const db = dbAs(UID.reviewer, 'reviewer');
    await assertFails(getDoc(doc(db, 'rules_config/R1_mastery_thap')));
  });

  test('teacher KHÔNG ghi được rules_config (chỉnh ngưỡng qua API backend)', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(
      updateDoc(doc(db, 'rules_config/R1_mastery_thap'), { enabled: false }),
    );
  });
});

// ---------------------------------------------------------------------------
describe('P2 delta: teacher_overrides — teacher/admin đọc, write DENY (qua API)', () => {
  test('teacher đọc được teacher_overrides', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, 'teacher_overrides/ov-1')));
  });

  test('admin đọc được teacher_overrides', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertSucceeds(getDoc(doc(db, 'teacher_overrides/ov-1')));
  });

  test('học sinh KHÔNG đọc được teacher_overrides (kể cả override của chính mình)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'teacher_overrides/ov-1')));
  });

  test('teacher KHÔNG ghi teacher_overrides trực tiếp (phải qua POST /reco/override)', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(
      setDoc(doc(db, 'teacher_overrides/ov-gia'), {
        student_uid: UID.student,
        teacher_uid: UID.teacher,
        content_id: 'bai-published',
      }),
    );
  });

  test('admin cũng KHÔNG ghi teacher_overrides từ client', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(
      updateDoc(doc(db, 'teacher_overrides/ov-1'), { content_id: 'bai-draft' }),
    );
  });
});

// ---------------------------------------------------------------------------
describe('P2 delta: demo_state DENY TUYỆT ĐỐI mọi vai', () => {
  test('admin KHÔNG đọc được demo_state', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(getDoc(doc(db, 'demo_state/clock')));
  });

  test('admin KHÔNG ghi được demo_state (đồng hồ ảo chỉ backend chỉnh)', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(setDoc(doc(db, 'demo_state/clock'), { offset_days: 999 }));
  });

  test('teacher KHÔNG đọc được demo_state', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(getDoc(doc(db, 'demo_state/clock')));
  });

  test('học sinh KHÔNG đọc được demo_state', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'demo_state/clock')));
  });
});

// ---------------------------------------------------------------------------
describe('P2 delta: chính chủ đọc events (student_uid) + recommendation_logs (student_id §5.4)', () => {
  test('học sinh đọc được event CỦA MÌNH (field student_uid)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, 'events/evt-p2-student1')));
  });

  test('học sinh KHÔNG đọc được event của bạn (field student_uid)', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertFails(getDoc(doc(db, 'events/evt-p2-student1')));
  });

  test('giáo viên đọc được events của học sinh (field student_uid)', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, 'events/evt-p2-student1')));
  });

  test('học sinh đọc được recommendation_log CỦA MÌNH (field student_id)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, 'recommendation_logs/log-p2-student1')));
  });

  test('học sinh KHÔNG đọc được recommendation_log của bạn (field student_id)', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertFails(getDoc(doc(db, 'recommendation_logs/log-p2-student1')));
  });

  test('giáo viên đọc được recommendation_logs (dashboard D1)', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, 'recommendation_logs/log-p2-student1')));
  });

  test('content KHÔNG đọc được recommendation_logs (chỉ gộp ẩn danh qua API)', async () => {
    const db = dbAs(UID.content, 'content');
    await assertFails(getDoc(doc(db, 'recommendation_logs/log-p2-student1')));
  });

  test('học sinh KHÔNG ghi được events dù gắn student_uid của mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, 'events/evt-p2-gia'), {
        student_uid: UID.student,
        type: 'quiz_result',
        payload: { mastery_after: 1.0 },
      }),
    );
  });
});

// ---------------------------------------------------------------------------
describe('P3 delta: attempts — chính chủ + teacher/admin đọc, MỌI write DENY', () => {
  test('học sinh đọc được attempt CỦA MÌNH (field student_uid)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, 'attempts/att-student1')));
  });

  test('học sinh KHÔNG đọc được attempt của bạn khác', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertFails(getDoc(doc(db, 'attempts/att-student1')));
  });

  test('giáo viên đọc được attempts của học sinh', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, 'attempts/att-student1')));
  });

  test('admin đọc được attempts', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertSucceeds(getDoc(doc(db, 'attempts/att-student1')));
  });

  test('content KHÔNG đọc được attempts (bài làm là dữ liệu riêng tư)', async () => {
    const db = dbAs(UID.content, 'content');
    await assertFails(getDoc(doc(db, 'attempts/att-student1')));
  });

  test('học sinh KHÔNG ghi được attempt dù gắn student_uid của mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, 'attempts/att-gia'), {
        student_uid: UID.student,
        item_id: 'quiz_blockly_loops_chuan_01',
        kind: 'quiz',
        answers: [0, 0, 0, 0],
        score_pct: 100,
        at: '2026-07-22T13:30:00+00:00',
      }),
    );
  });

  test('học sinh KHÔNG sửa được score_pct attempt của mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(updateDoc(doc(db, 'attempts/att-student1'), { score_pct: 100 }));
  });

  test('admin cũng KHÔNG ghi attempts từ client (chỉ backend Admin SDK)', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(
      setDoc(doc(db, 'attempts/att-admin'), { student_uid: UID.student, score_pct: 0 }),
    );
  });
});

// ---------------------------------------------------------------------------
describe('P3 delta: xp_ledger khóa tất định — chính chủ đọc (student_uid), write DENY', () => {
  const XP_KEY = `xp_ledger/${UID.student}__quiz_pass__quiz_blockly_loops_chuan_01`;

  test('học sinh đọc được bút toán XP CỦA MÌNH (field student_uid)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, XP_KEY)));
  });

  test('học sinh KHÔNG đọc được bút toán XP của bạn khác', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertFails(getDoc(doc(db, XP_KEY)));
  });

  test('giáo viên đọc được xp_ledger của học sinh', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, XP_KEY)));
  });

  test('content KHÔNG đọc được xp_ledger', async () => {
    const db = dbAs(UID.content, 'content');
    await assertFails(getDoc(doc(db, XP_KEY)));
  });

  test('học sinh KHÔNG tự ghi bút toán XP với khóa tất định của mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, `xp_ledger/${UID.student}__login_daily__2026-07-22`), {
        student_uid: UID.student,
        delta: 9999,
        reason: 'login_daily',
        ref: '2026-07-22',
        at: '2026-07-22T13:00:00+00:00',
      }),
    );
  });

  test('admin KHÔNG sửa delta bút toán từ client', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(updateDoc(doc(db, XP_KEY), { delta: 9999 }));
  });
});

// ---------------------------------------------------------------------------
describe('P5 delta: stem_projects — đọc đăng nhập, write DENY', () => {
  test('học sinh đọc được stem_projects', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, 'stem_projects/den-ngu-chai')));
  });

  test('giáo viên đọc được stem_projects', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, 'stem_projects/den-ngu-chai')));
  });

  test('học sinh list được stem_projects (thư viện dự án)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDocs(collection(db, 'stem_projects')));
  });

  test('khách chưa đăng nhập KHÔNG đọc được stem_projects', async () => {
    const db = dbKhachVangLai();
    await assertFails(getDoc(doc(db, 'stem_projects/den-ngu-chai')));
  });

  test('học sinh KHÔNG ghi stem_projects từ client', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(setDoc(doc(db, 'stem_projects/proj-gia'), { title_vi: 'Giả' }));
  });

  test('admin cũng KHÔNG ghi stem_projects từ client (chỉ backend seed)', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(
      setDoc(doc(db, 'stem_projects/proj-gia'), { title_vi: 'Chèn từ client' }),
    );
  });
});

// ---------------------------------------------------------------------------
describe('P5 delta: stem_submissions — DENY read mọi vai (vision qua API), write DENY', () => {
  test('học sinh KHÔNG đọc trực tiếp bài nộp CỦA MÌNH (vision qua API strip)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'stem_submissions/sub-student1')));
  });

  test('học sinh KHÔNG list được stem_submissions', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDocs(collection(db, 'stem_submissions')));
  });

  test('giáo viên KHÔNG đọc trực tiếp stem_submissions từ client (qua API)', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(getDoc(doc(db, 'stem_submissions/sub-student1')));
  });

  test('admin KHÔNG đọc trực tiếp stem_submissions từ client', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(getDoc(doc(db, 'stem_submissions/sub-student1')));
  });

  test('học sinh KHÔNG ghi được stem_submissions từ client (XP/status chỉ backend)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, 'stem_submissions/sub-gia'), {
        student_uid: UID.student,
        project_id: 'den-ngu-chai',
        status: 'approved',
      }),
    );
  });

  test('học sinh KHÔNG tự sửa status bài nộp của mình (tự duyệt)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(updateDoc(doc(db, 'stem_submissions/sub-student1'), { status: 'approved' }));
  });
});

// ---------------------------------------------------------------------------
describe('P5 delta: feed_posts — đọc mọi user đăng nhập, write DENY toàn bộ', () => {
  test('học sinh đọc được feed_posts (feed lớp)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, 'feed_posts/post-lop-1')));
  });

  test('bạn học khác cũng đọc được feed_posts', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertSucceeds(getDoc(doc(db, 'feed_posts/post-lop-1')));
  });

  test('giáo viên đọc được feed_posts', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, 'feed_posts/post-lop-1')));
  });

  test('học sinh list được feed_posts (dòng thời gian lớp)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDocs(collection(db, 'feed_posts')));
  });

  test('khách chưa đăng nhập KHÔNG đọc được feed_posts', async () => {
    const db = dbKhachVangLai();
    await assertFails(getDoc(doc(db, 'feed_posts/post-lop-1')));
  });

  test('học sinh KHÔNG ghi feed_posts từ client (chỉ backend tạo khi duyệt)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, 'feed_posts/post-gia'), {
        student_uid: UID.student,
        project_title_vi: 'Tự đăng',
      }),
    );
  });

  test('admin cũng KHÔNG ghi feed_posts từ client', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(updateDoc(doc(db, 'feed_posts/post-lop-1'), { feedback_vi: 'sửa' }));
  });
});

// ---------------------------------------------------------------------------
// posts/projects là NGOẠI LỆ DUY NHẤT được client ghi trực tiếp. Ma trận dưới
// đây khoá đúng phạm vi ngoại lệ đó: đăng bài của chính mình thì được, còn
// mạo danh / tự phong tích xanh / tự duyệt / nhồi like hộ người khác thì không.
describe('cộng đồng: posts/projects client ghi trực tiếp có kẹp', () => {
  test('học sinh query được feed khi lọc status approved', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(
      getDocs(query(collection(db, 'posts'), where('status', '==', 'approved'))),
    );
  });

  test('học sinh KHÔNG query feed không lọc vì có thể lộ bài rejected', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDocs(collection(db, 'posts')));
  });

  test('giáo viên query được feed không lọc để kiểm duyệt', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDocs(collection(db, 'posts')));
  });

  test('học sinh đăng bài mới đứng tên chính mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(
      addDoc(collection(db, 'posts'), {
        type: 'quick_post',
        title: 'Bài mới',
        status: 'approved',
        is_verified: false,
        author_id: UID.student,
        likes: [],
        executions: 0,
      }),
    );
  });

  test('học sinh KHÔNG đăng bài mạo danh người khác', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      addDoc(collection(db, 'posts'), {
        type: 'quick_post',
        title: 'Mạo danh',
        status: 'approved',
        is_verified: false,
        author_id: UID.studentKhac,
        likes: [],
        executions: 0,
      }),
    );
  });

  test('học sinh KHÔNG tự gắn tích xanh khi đăng', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      addDoc(collection(db, 'posts'), {
        type: 'quick_post',
        title: 'Tự phong tích xanh',
        status: 'approved',
        is_verified: true,
        author_id: UID.student,
        likes: [],
        executions: 0,
      }),
    );
  });

  test('học sinh KHÔNG tự dựng bài type=system', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      addDoc(collection(db, 'projects'), {
        title: 'Giả bài hệ thống',
        type: 'system',
        status: 'approved',
        is_verified: false,
        author_id: UID.student,
        likes: [],
        executions: 0,
      }),
    );
  });

  test('admin dựng được bài hệ thống có tích xanh', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertSucceeds(
      addDoc(collection(db, 'projects'), {
        title: 'Bài hệ thống',
        type: 'system',
        status: 'approved',
        is_verified: true,
        author_id: UID.admin,
        likes: [],
        executions: 0,
      }),
    );
  });

  test('chủ bài sửa được nội dung bài của mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(
      updateDoc(doc(db, 'posts/post-cua-student'), { title: 'Sửa tiêu đề', author_id: UID.student }),
    );
  });

  test('chủ bài KHÔNG tự phong tích xanh khi sửa', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      updateDoc(doc(db, 'posts/post-cua-student'), { is_verified: true, author_id: UID.student }),
    );
  });

  test('chủ bài KHÔNG sang tên bài cho người khác', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(updateDoc(doc(db, 'posts/post-cua-student'), { author_id: UID.studentKhac }));
  });

  test('người khác KHÔNG sửa được nội dung bài không phải của mình', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertFails(updateDoc(doc(db, 'posts/post-cua-student'), { title: 'Phá bài người khác' }));
  });

  test('người khác thả được like của CHÍNH MÌNH lên bài người khác', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertSucceeds(
      updateDoc(doc(db, 'posts/post-cua-student'), { likes: [UID.studentKhac] }),
    );
  });

  test('KHÔNG nhồi được uid người khác vào mảng likes', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertFails(
      updateDoc(doc(db, 'posts/post-cua-student'), { likes: [UID.studentKhac, UID.teacher] }),
    );
  });

  test('KHÔNG gỡ được like của người khác', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(updateDoc(doc(db, 'projects/du-an-cua-student'), { likes: [] }));
  });

  test('bộ đếm executions chỉ tăng đúng 1', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertSucceeds(updateDoc(doc(db, 'projects/du-an-cua-student'), { executions: 4 }));
  });

  test('KHÔNG thổi bộ đếm executions nhảy cóc', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertFails(updateDoc(doc(db, 'projects/du-an-cua-student'), { executions: 999 }));
  });

  test('chủ bài xoá được bài của mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(deleteDoc(doc(db, 'posts/post-cua-student')));
  });

  test('người khác KHÔNG xoá được bài không phải của mình', async () => {
    const db = dbAs(UID.studentKhac, 'student');
    await assertFails(deleteDoc(doc(db, 'posts/post-cua-student')));
  });

  test('admin xoá được bài của người khác (kiểm duyệt)', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertSucceeds(deleteDoc(doc(db, 'posts/post-cua-student')));
  });

  test('bài status=rejected ẩn với học sinh', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'posts/post-bi-go')));
  });

  test('bài status=rejected vẫn hiện với teacher (kiểm duyệt)', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertSucceeds(getDoc(doc(db, 'posts/post-bi-go')));
  });

  test('học sinh thường KHÔNG tự gỡ bài (đặt status=rejected)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      updateDoc(doc(db, 'posts/post-cua-student'), { status: 'rejected', author_id: UID.student }),
    );
  });

  test('tác giả KHÔNG tự lật bài đã bị admin gỡ về approved', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      updateDoc(doc(db, 'posts/post-bi-go'), { status: 'approved', author_id: UID.student }),
    );
  });

  test('admin lật lại được bài đã gỡ (khôi phục sau kiểm duyệt)', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertSucceeds(updateDoc(doc(db, 'posts/post-bi-go'), { status: 'approved' }));
  });

  test('tác giả vẫn sửa được bài ĐÃ được admin gắn tích xanh', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(
      updateDoc(doc(db, 'posts/post-da-duyet'), { title: 'Sửa chính tả', author_id: UID.student }),
    );
  });

  test('tác giả KHÔNG gỡ tích xanh khỏi bài của mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      updateDoc(doc(db, 'posts/post-da-duyet'), { is_verified: false, author_id: UID.student }),
    );
  });

  test('khách chưa đăng nhập KHÔNG đọc được posts', async () => {
    const db = dbKhachVangLai();
    await assertFails(getDoc(doc(db, 'posts/post-cua-student')));
  });
});

// ---------------------------------------------------------------------------
// Cá nhân hóa: frontend từng ghi thẳng vào 3 collection này. Chốt lại là DENY
// để lần rewire sau không vô tình mở lại — điểm/tiến độ chỉ backend ghi.
describe('cá nhân hóa: studentProgress/placementResults/recommendations DENY', () => {
  test('học sinh KHÔNG ghi studentProgress dù gắn studentId của mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, `studentProgress/${UID.student}__course1__node1`), {
        studentId: UID.student,
        mastery: 1,
      }),
    );
  });

  test('học sinh KHÔNG đọc studentProgress trực tiếp (rollup qua API)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, `studentProgress/${UID.student}__course1__node1`)));
  });

  test('học sinh KHÔNG ghi placementResults (chấm đầu vào chỉ backend)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, `placementResults/${UID.student}__course1`), {
        studentId: UID.student,
        level: 'hard',
      }),
    );
  });

  test('học sinh KHÔNG append recommendations từ client', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      addDoc(collection(db, 'recommendations'), { studentId: UID.student, nodeId: 'node1' }),
    );
  });

  test('admin cũng KHÔNG ghi studentProgress từ client', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(
      setDoc(doc(db, `studentProgress/${UID.student}__course1__node1`), { mastery: 1 }),
    );
  });
});

// ---------------------------------------------------------------------------
// Giáo án riêng + lớp học: giữ DENY tới khi router backend hạ cánh (Phase 06).
describe('lesson_projects/classes/classCodes — backend-routed, client DENY', () => {
  test('giáo viên KHÔNG ghi lesson_projects trực tiếp', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(
      addDoc(collection(db, 'lesson_projects'), { authorId: UID.teacher, title: 'Giáo án' }),
    );
  });

  test('giáo viên KHÔNG đọc lesson_projects trực tiếp', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(getDoc(doc(db, 'lesson_projects/gp-1')));
  });

  test('giáo viên KHÔNG tạo lớp trực tiếp', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(setDoc(doc(db, 'classes/lop-1'), { ownerId: UID.teacher, name: '6A' }));
  });

  test('học sinh KHÔNG tự thêm mình vào members của lớp', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, `classes/lop-1/members/${UID.student}`), { uid: UID.student }),
    );
  });

  test('học sinh KHÔNG tra được classCodes từ client (uniqueness cần transaction)', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(getDoc(doc(db, 'classCodes/ABC123')));
  });

  test('emailIndex không tồn tại: mọi truy cập bị mặc định deny chặn', async () => {
    const db = dbAs(UID.teacher, 'teacher');
    await assertFails(getDoc(doc(db, 'emailIndex/a@b.com')));
    await assertFails(setDoc(doc(db, 'emailIndex/a@b.com'), { uid: UID.student }));
  });
});

// ---------------------------------------------------------------------------
// Hồ sơ người dùng do backend tạo lúc đăng ký, KHÔNG phải client. Chốt lại ở
// đây vì `login.html` từng setDoc thẳng vào users/{uid} — nếu ai đó nới rules
// để "sửa nhanh đăng ký" thay vì gọi route backend, mấy test này phải đỏ.
describe('users — client không tự dựng/sửa hồ sơ (đăng ký đi qua backend)', () => {
  test('người dùng KHÔNG tự tạo doc users của chính mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(
      setDoc(doc(db, `users/${UID.student}`), { uid: UID.student, role: 'student', xp: 0 }),
    );
  });

  test('người dùng KHÔNG tự cộng XP cho mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(updateDoc(doc(db, `users/${UID.student}`), { xp: 15 }));
  });

  test('người dùng KHÔNG tự phong mình làm teacher', async () => {
    const db = dbAs(UID.student, 'student');
    await assertFails(updateDoc(doc(db, `users/${UID.student}`), { role: 'teacher' }));
  });

  test('người dùng vẫn đọc được hồ sơ của chính mình', async () => {
    const db = dbAs(UID.student, 'student');
    await assertSucceeds(getDoc(doc(db, `users/${UID.student}`)));
  });
});

// ---------------------------------------------------------------------------
describe('mặc định deny', () => {
  test('collection lạ bị chặn đọc lẫn ghi', async () => {
    const db = dbAs(UID.admin, 'admin');
    await assertFails(getDoc(doc(db, 'collection-la/doc-1')));
    await assertFails(setDoc(doc(db, 'collection-la/doc-1'), { x: 1 }));
  });
});
