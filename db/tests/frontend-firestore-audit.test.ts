/**
 * Frontend không được đọc/ghi thẳng collection mà rules đã đóng.
 *
 * VÌ SAO CÓ FILE NÀY — bài học phải trả giá:
 * Bộ "e2e" trước đó xanh 24/24 trong khi hai tính năng (quản lý lớp học và soạn
 * giáo án) đã chết hoàn toàn. Nó không bắt được, vì nó gọi API bằng Python và
 * KHÔNG hề chạy một dòng frontend nào — mà lỗi lại nằm ở chỗ frontend gọi thẳng
 * Firestore vào collection rules đã DENY.
 *
 * Test này soi mã nguồn frontend thay vì soi hành vi: bất kỳ ai thêm một
 * `setDoc(doc(db,'classes',...))` mới cũng sẽ làm nó đỏ ngay, kể cả khi không có
 * ai viết test hành vi cho tính năng đó. Rẻ, và bắt đúng loại lỗi đã lọt.
 *
 * Không thay thế test hành vi — nó chỉ chặn đúng một kiểu sai, nhưng là kiểu
 * sai đã thực sự lọt qua mọi tầng còn lại.
 */
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join, relative } from 'node:path';
import { describe, expect, test } from 'vitest';

const FRONTEND = fileURLToPath(new URL('../../frontend', import.meta.url));
const RULES = readFileSync(fileURLToPath(new URL('../firestore.rules', import.meta.url)), 'utf8');

/** Collection mà rules DENY hoàn toàn với client — frontend đụng vào là hỏng. */
const DENIED_COLLECTIONS = [
  'users', 'studentProgress', 'recommendations', 'placementResults',
  'emailIndex', 'classes', 'classCodes', 'lesson_projects',
  'content_items', 'answer_keys', 'xp_ledger', 'attempts', 'events',
  'ladder_scores',
];

/** Ghi được từ client theo quyết định đã ký (ngoại lệ có chủ đích). */
const CLIENT_WRITABLE = ['posts', 'projects'];

const WRITE_FNS = ['setDoc', 'addDoc', 'updateDoc', 'deleteDoc'];

/**
 * `frontend/tools/` là script bảo trì chạy tay, không phải đường người dùng đi.
 * Bỏ qua có chủ đích — nhưng ghi rõ ở đây để không ai tưởng là đã quét hết.
 */
const IGNORED_DIRS = ['tools', 'node_modules'];

function walk(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (IGNORED_DIRS.includes(entry)) continue;
      out.push(...walk(full));
    } else if (/\.(js|html)$/.test(entry)) {
      out.push(full);
    }
  }
  return out;
}

const FILES = walk(FRONTEND).map((f) => ({
  path: relative(FRONTEND, f),
  src: readFileSync(f, 'utf8'),
}));

/** Bỏ comment để khỏi báo động vì một dòng giải thích nhắc tên collection. */
function stripComments(src: string): string {
  return src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
}

describe('frontend không ghi thẳng vào collection rules đã đóng', () => {
  for (const collection of DENIED_COLLECTIONS) {
    test(`không có write nào tới '${collection}'`, () => {
      const viPham: string[] = [];
      for (const { path, src } of FILES) {
        const code = stripComments(src);
        for (const fn of WRITE_FNS) {
          // setDoc(doc(db, 'users', ...)) / addDoc(collection(db, 'classes'))
          const re = new RegExp(`${fn}\\s*\\(\\s*(?:doc|collection)\\s*\\([^)]*['"\`]${collection}['"\`]`, 'g');
          if (re.test(code)) viPham.push(`${path} → ${fn}('${collection}')`);
        }
      }
      expect(viPham).toEqual([]);
    });
  }

  test('rules thật sự đóng những collection này (test không tự huyễn hoặc)', () => {
    // Nếu ai đó nới rules, danh sách trên phải được xem lại — chứ không phải để
    // test tiếp tục xanh vì nó đang canh một điều không còn đúng.
    for (const collection of DENIED_COLLECTIONS) {
      expect(RULES).toContain(collection);
    }
  });

  test('ngoại lệ đã ký (posts/projects) vẫn ghi được từ client', () => {
    // Bảo vệ chiều ngược lại: siết nhầm hai collection này sẽ làm chết trang
    // cộng đồng, và đó là quyết định đã được chốt là ĐƯỢC ghi trực tiếp.
    const community = FILES.find((f) => f.path === 'community/scripts.js');
    expect(community).toBeDefined();
    const code = stripComments(community!.src);
    for (const collection of CLIENT_WRITABLE) {
      expect(code).toMatch(new RegExp(`addDoc\\s*\\(\\s*collection\\s*\\([^)]*['"\`]${collection}['"\`]`));
    }
  });
});

// Bộ dò ở trên khớp `setDoc(doc(db,'users',...))` — tức là chỉ bắt được cách
// viết TRỰC TIẾP. Ba đường vòng dưới đây nó không thấy, nên chặn ở mức thô hơn:
// không cho dùng chúng trong frontend chút nào. Frontend hiện không cần
// batch/transaction (mọi ghi nhiều bước đã về backend), nên cấm hẳn rẻ hơn là
// cố phân tích tĩnh xem chúng ghi vào đâu.
describe('không có đường vòng nào lách được bộ dò', () => {
  test('không dùng writeBatch / runTransaction ở frontend', () => {
    const viPham = FILES
      .filter(({ src }) => /\b(writeBatch|runTransaction)\s*\(/.test(stripComments(src)))
      .map((f) => f.path);
    expect(viPham).toEqual([]);
  });

  test('tên collection ghép động trong lời GHI phải là collection cho phép', () => {
    // `updateDoc(doc(db, someVar, id))` khiến bộ dò chính mù. Không cấm hẳn —
    // moderation của admin dùng chung một hàm cho posts/projects là hợp lý.
    // Thay vào đó ĐÒI CHỨNG MINH: giá trị có thể có của biến đó không được rơi
    // vào collection đã bị rules đóng.
    //
    // Chỉ soi lời GHI: đọc `users/{uid}` của chính mình là hợp lệ (rules cho),
    // nên gộp cả đọc vào đây sẽ báo động giả và rồi bị tắt đi vì phiền.
    const viPham: string[] = [];
    const MOI_COLLECTION = [...DENIED_COLLECTIONS, ...CLIENT_WRITABLE];

    for (const { path, src } of FILES) {
      const code = stripComments(src);
      const re = new RegExp(
        `\\b(?:${WRITE_FNS.join('|')})\\s*\\(\\s*(?:doc|collection)\\s*\\(\\s*db\\s*,\\s*(?!['"\`])([^,)]+)`,
        'g',
      );
      let m: RegExpExecArray | null;

      while ((m = re.exec(code)) !== null) {
        const bieuThuc = m[1].trim();

        // Ternary toàn literal: doc(db, x ? 'posts' : 'projects', id).
        // Chỉ xét literal nào THỰC SỰ là tên collection — 'quick_post' trong
        // điều kiện so sánh không phải collection, đừng bắt nhầm.
        const literals = [...bieuThuc.matchAll(/['"`]([a-zA-Z_]+)['"`]/g)]
          .map((x) => x[1])
          .filter((c) => MOI_COLLECTION.includes(c));
        if (literals.length > 0) {
          const xau = literals.filter((c) => DENIED_COLLECTIONS.includes(c));
          if (xau.length) viPham.push(`${path} → ghi vào ${[...new Set(xau)].join(',')}`);
          continue;
        }

        // Biến trần: truy mọi giá trị chuỗi từng gán cho nó trong file.
        const bien = bieuThuc.match(/^[A-Za-z_$][\w$]*/)?.[0];
        if (!bien) { viPham.push(`${path} → biểu thức không đọc được: ${bieuThuc}`); continue; }

        const ganRe = new RegExp(`${bien}\\s*[=:]\\s*[^;\\n]*?['"\`]([a-zA-Z_]+)['"\`]`, 'g');
        const giaTri = [...code.matchAll(ganRe)]
          .map((g) => g[1])
          .filter((c) => MOI_COLLECTION.includes(c));
        if (!giaTri.length) {
          viPham.push(`${path} → '${bien}' không truy được giá trị collection nào`);
          continue;
        }
        const xau = giaTri.filter((c) => DENIED_COLLECTIONS.includes(c));
        if (xau.length) viPham.push(`${path} → '${bien}' có thể là ${[...new Set(xau)].join(',')}`);
      }
    }

    expect(viPham).toEqual([]);
  });
});

describe('mọi lời gọi backend đi qua shared/api.js', () => {
  test('không module nào tự fetch /api/v1 ngoài api.js', () => {
    const viPham = FILES
      .filter((f) => f.path !== 'shared/api.js')
      .filter(({ src }) => /fetch\s*\(\s*[`'"][^`'"]*\/api\/v1/.test(stripComments(src)))
      .map((f) => f.path);
    expect(viPham).toEqual([]);
  });

  test('không còn API key của bên thứ ba nào bị nhúng ngoài config', () => {
    // Key Gemini đã chuyển hẳn về server; chốt lại để không ai vô tình mang về.
    const viPham = FILES
      .filter((f) => !f.path.startsWith('shared/config'))
      .filter(({ src }) => /generativelanguage\.googleapis\.com|GEMINI_API_KEY/.test(stripComments(src)))
      .map((f) => f.path);
    expect(viPham).toEqual([]);
  });
});

describe('regressions caught by the real browser verification', () => {
  test('detect uses backend stem matcher instead of the unrelated projects collection', () => {
    const detect = FILES.find((f) => f.path === 'detect/main.js');
    const api = FILES.find((f) => f.path === 'shared/api.js');
    expect(detect).toBeDefined();
    expect(api).toBeDefined();
    const code = stripComments(detect!.src);
    expect(code).toContain('matchStemProjects(');
    expect(code).not.toMatch(/collection\s*\(\s*db\s*,\s*['"`]projects['"`]/);
    expect(api!.src).toContain("apiJson('/stem/projects/match'");
  });

  test('classroom does not display a rejected join result as success', () => {
    const classroom = FILES.find((f) => f.path === 'classroom/app.js');
    expect(classroom).toBeDefined();
    expect(classroom!.src).toContain('if (!res?.ok)');
    expect(classroom!.src).toContain("dialog.error(res?.message");
  });

  test('new Google users must choose student or teacher before profile creation', () => {
    const login = readFileSync(join(FRONTEND, 'login.html'), 'utf8');
    expect(login).toContain('signInWithPopup(auth, provider)');
    expect(login).toContain("data-role=\"student\"");
    expect(login).toContain("data-role=\"teacher\"");
    expect(login).toContain('const profile = await fetchMyProfile()');
    expect(login).toContain("roleModal.classList.add('show')");
    expect(login).toContain('await createUserProfile(pendingGoogleUser, role');
    expect(login).toContain('const profile = await registerProfile({');
  });

  test('course dashboard renders server XP and current recommendation', () => {
    const courses = FILES.find((f) => f.path === 'courses/app.js');
    const page = readFileSync(join(FRONTEND, 'courses/index.html'), 'utf8');
    expect(courses).toBeDefined();
    expect(page).toContain('id="learnerStatus"');
    expect(courses!.src).toContain('function renderLearnerStatus()');
    expect(courses!.src).toContain('today.xp_total');
    expect(courses!.src).toContain('today.streak_days');
    expect(courses!.src).toContain('Gợi ý hiện tại từ máy cá nhân hóa');
    expect(courses!.src).toContain('next.reason_vi');
  });

  test('daily login reward is applied before today stats are fetched', () => {
    const engine = FILES.find((f) => f.path === 'shared/course-engine/index.js');
    expect(engine).toBeDefined();
    expect(engine!.src.indexOf('await postLoginPing()')).toBeLessThan(
      engine!.src.indexOf('today = await fetchToday'),
    );
  });

  test('learn/today is scoped to the open course via course_id', () => {
    const engine = FILES.find((f) => f.path === 'shared/course-engine/index.js');
    const api = FILES.find((f) => f.path === 'shared/api.js');
    expect(engine).toBeDefined();
    expect(api).toBeDefined();
    expect(engine!.src).toContain('fetchToday({ courseId: course.id })');
    expect(api!.src).toContain("q.set('course_id', opts.courseId)");
  });

  test('course state treats teacher 403 on placement as no-placement, not a hard fail', () => {
    const engine = FILES.find((f) => f.path === 'shared/course-engine/index.js');
    expect(engine).toBeDefined();
    expect(engine!.src).toContain('err.status !== 404 && err.status !== 403');
  });

  test('learner status never surfaces internal rule_fired codes', () => {
    const courses = FILES.find((f) => f.path === 'courses/app.js');
    expect(courses).toBeDefined();
    expect(courses!.src).not.toContain('next.rule_fired');
  });

  test('curriculum outline save refetches CurriculumOut after thin PATCH envelope', () => {
    const lesson = FILES.find((f) => f.path === 'lesson/app.js');
    expect(lesson).toBeDefined();
    const start = lesson!.src.indexOf('async function saveCurriculumOutline');
    const end = lesson!.src.indexOf("$('saveCurriculumOutlineBtn')");
    const body = lesson!.src.slice(start, end);
    expect(body).toContain('await patchCurriculumOutline(');
    expect(body).toContain('await fetchCurriculum(');
    expect(body).not.toMatch(/activeCurriculum\s*=\s*await patchCurriculumOutline/);
  });

  test('normal local login clears persisted Firebase emulator mode', () => {
    const firebase = FILES.find((f) => f.path === 'shared/firebase.js');
    expect(firebase).toBeDefined();
    expect(firebase!.src).toContain("requestedFirebaseMode === '0'");
    expect(firebase!.src).toContain("window.location.pathname.endsWith('/login.html')");
    expect(firebase!.src).toContain("sessionStorage.removeItem('firebaseEmulator')");
  });

  test('community leaderboard reads through backend, never private users collection', () => {
    const community = FILES.find((f) => f.path === 'community/scripts.js');
    expect(community).toBeDefined();
    const code = stripComments(community!.src);
    expect(code).toContain('fetchLeaderboard()');
    expect(code).not.toMatch(/collection\s*\(\s*db\s*,\s*['"`]users['"`]/);
  });

  test('admin imports raw when rendering conditional raw attributes', () => {
    const admin = FILES.find((f) => f.path === 'admin/main.js');
    expect(admin).toBeDefined();
    expect(admin!.src).toMatch(
      /import\s*\{[^}]*\braw\b[^}]*\}\s*from\s*['"]\.\.\/shared\/dom\.js['"]/s,
    );
  });

  test('curriculum renderers preserve RawHtml arrays instead of joining them first', () => {
    const lesson = FILES.find((f) => f.path === 'lesson/app.js');
    expect(lesson).toBeDefined();
    const start = lesson!.src.indexOf('function renderCurriculumOutline');
    const end = lesson!.src.indexOf('async function pollRegeneratedLecture');
    const renderers = lesson!.src.slice(start, end);
    expect(renderers).toContain('map((entry, index) => raw(');
    expect(renderers).toContain('lectures.map((lecture) => raw(');
    expect(renderers).not.toMatch(/\)\)\.join\(['"]{2}\)/);
  });
});
