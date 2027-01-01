/* =========================================
   ReSTEM AI — Client API duy nhất tới backend ReSTEM AI
   =========================================
   NƠI DUY NHẤT frontend gọi `/api/v1/*`. Cổng vào là `apiFetch`:
     - gắn ID token Firebase vào header `Authorization: Bearer ...`
     - gặp 401 → làm mới token ĐÚNG MỘT LẦN rồi thử lại; vẫn lỗi → ném ApiError
     - lỗi khác → ném ApiError kèm status + thông điệp tiếng Việt cho học sinh

   Vì sao phải đi qua đây: chấm điểm, XP và tiến độ do BACKEND tính. Client
   không bao giờ gửi điểm/XP lên, cũng không bao giờ nhận đáp án về — đáp án
   nằm ở `answer_keys`, collection server-only (xem db/firestore.rules).

   Không có API key nào trong file này. Backend nhận diện người dùng qua chính
   ID token của phiên đăng nhập, nên không cần và KHÔNG ĐƯỢC nhúng secret.
   Cũng không log token ra console — chỉ đặt vào header.

   CHỈ CÓ MỘT nguồn danh tính: `auth.currentUser`. Không còn đường tắt "token
   demo" nào — đường đó từng khiến một khoá localStorage cũ đè lên phiên thật.

   Bản port từ `archive/frontend-legacy/web/src/lib/api.ts` sang ES module
   thuần, bỏ bước build.
   ========================================= */

import { auth } from './firebase.js';
import { API_BASE } from './config.js';

const API_PREFIX = '/api/v1';

// Dọn ngay lúc nạp module, không đợi lời gọi API đầu tiên: trang chỉ hiển thị
// (không gọi backend) cũng phải thoát khỏi trạng thái "demo" cũ.
purgeLegacyDemoToken();

/** Lỗi từ backend — mang theo status để nơi gọi phân biệt 401/403/404/409. */
export class ApiError extends Error {
    constructor(status, message, detail) {
        super(message);
        this.name = 'ApiError';
        this.status = status;
        this.detail = detail ?? null;
    }
}

/** Thông điệp tiếng Việt theo status — hiện thẳng cho học sinh được. */
function messageForStatus(status) {
    if (status === 401) return 'Phiên đăng nhập đã hết hạn — em đăng nhập lại nhé.';
    if (status === 403) return 'Nội dung này không dành cho tài khoản của em.';
    if (status === 404) return 'Không tìm thấy nội dung này.';
    if (status === 409) return 'Bài này chưa chấm tự động được — em báo thầy cô giúp nhé.';
    if (status >= 500) return 'Máy chủ đang bận — em thử lại sau một chút nhé.';
    return `Máy chủ trả lỗi ${status} — em thử lại sau nhé.`;
}

/** Bóc `detail` trong body lỗi của FastAPI (nếu có) để log/hiển thị chính xác hơn. */
async function readErrorDetail(response) {
    try {
        const body = await response.clone().json();
        return body?.detail ?? null;
    } catch {
        return null;
    }
}

/**
 * Xoá `demoAuthToken` cũ còn sót trong localStorage.
 *
 * Trước đây apiFetch ưu tiên khoá này hơn phiên Firebase thật: hễ còn khoá là
 * MỌI lời gọi đều gửi token `demo:...`. Khi backend chạy thật (DEMO_MODE=false)
 * token đó không verify được → 401/403 hàng loạt, mà trang vẫn hiện tên người
 * dùng vì tên lấy từ `auth.currentUser` — nhìn như đã đăng nhập nhưng không làm
 * được gì. Trang đặt khoá (frontend/demo/) đã bị gỡ, nhưng trình duyệt nào từng
 * mở nó thì localStorage vẫn giữ; nên phải chủ động dọn ở đây, không thể chỉ
 * ngừng đọc.
 */
function purgeLegacyDemoToken() {
    try {
        if (localStorage.getItem('demoAuthToken') !== null) {
            localStorage.removeItem('demoAuthToken');
            console.warn('[api] Đã xoá demoAuthToken cũ — phiên đăng nhập thật được dùng từ đây.');
        }
    } catch { /* localStorage bị chặn (private mode) — không có gì để dọn */ }
}

async function requestWithToken(path, init, token) {
    const headers = new Headers(init.headers || {});
    headers.set('Authorization', `Bearer ${token}`);
    // Body FormData (ảnh detect / ảnh sản phẩm): để trình duyệt tự đặt
    // Content-Type kèm boundary — ép application/json ở đây là hỏng upload.
    const isFormData = typeof FormData !== 'undefined' && init.body instanceof FormData;
    if (init.body !== undefined && !isFormData && !headers.has('Content-Type')) {
        headers.set('Content-Type', 'application/json');
    }
    return fetch(`${API_BASE}${API_PREFIX}${path}`, { ...init, headers });
}

async function ensureOk(response) {
    if (!response.ok) {
        throw new ApiError(
            response.status,
            messageForStatus(response.status),
            await readErrorDetail(response),
        );
    }
    return response;
}

/**
 * Gọi backend kèm Bearer ID token. 401 → refresh token 1 lần rồi thử lại.
 * Thử lại ĐÚNG một lần: token mới mà vẫn 401 nghĩa là hết quyền thật, lặp thêm
 * chỉ tạo vòng lặp vô hạn chứ không cứu được gì.
 * @param {string} path đường dẫn SAU `/api/v1`, ví dụ '/learn/today'
 */
export async function apiFetch(path, init = {}) {
    purgeLegacyDemoToken();

    const user = auth.currentUser;
    if (!user) {
        throw new ApiError(401, 'Em chưa đăng nhập — hãy đăng nhập rồi thử lại nhé.');
    }

    const firstToken = await user.getIdToken();
    const first = await requestWithToken(path, init, firstToken);
    if (first.status !== 401) return ensureOk(first);

    const refreshedToken = await user.getIdToken(true);
    const retried = await requestWithToken(path, init, refreshedToken);
    return ensureOk(retried);
}

/** apiFetch + parse JSON. Dùng cho mọi endpoint trả JSON. */
export async function apiJson(path, init = {}) {
    const response = await apiFetch(path, init);
    if (response.status === 204) return null;
    return response.json();
}

const jsonBody = (body) => ({ body: JSON.stringify(body) });

/* =========================================================================
   /users — hồ sơ người dùng.
   Client KHÔNG còn ghi `users` trực tiếp (rules DENY): đăng ký đi qua backend,
   nơi uid và email đọc từ chính ID token nên không khai hộ người khác được.
   ========================================================================= */

/**
 * POST /users/me — dựng hồ sơ cho người vừa đăng nhập (Google hoặc email/mật khẩu).
 * Server trả `created: true` khi thực sự tạo mới. Gọi lại không ghi đè hồ sơ cũ,
 * nên không sợ đạp mất XP của người đã học lâu.
 * `role` chỉ đổi giao diện; quyền thật nằm ở custom claim, đổi qua /admin.
 */
export const registerProfile = ({ displayName, photoURL, phone, role } = {}) =>
    apiJson('/users/me', {
        method: 'POST',
        ...jsonBody({
            ...(displayName ? { display_name: displayName } : {}),
            ...(photoURL ? { photo_url: photoURL } : {}),
            ...(phone ? { phone } : {}),
            ...(role ? { role } : {}),
        }),
    });

/**
 * GET /users/me — hồ sơ của chính mình, hoặc `null` nếu chưa đăng ký.
 * 404 ở đây là câu trả lời hợp lệ ("người mới"), không phải lỗi — nên nuốt
 * đúng 404 và để mọi status khác ném tiếp.
 */
export async function fetchMyProfile() {
    try {
        return await apiJson('/users/me');
    } catch (err) {
        if (err instanceof ApiError && err.status === 404) return null;
        throw err;
    }
}

/**
 * PATCH /users/me — đổi tên hiển thị / ảnh của chính mình.
 * Không có đường sửa xp/role/email qua đây — đó là chủ đích.
 */
export const updateMyProfile = ({ displayName, photoURL, coverPhotoURL } = {}) =>
    apiJson('/users/me', {
        method: 'PATCH',
        ...jsonBody({
            ...(displayName !== undefined ? { display_name: displayName } : {}),
            ...(photoURL !== undefined ? { photo_url: photoURL } : {}),
            ...(coverPhotoURL !== undefined ? { cover_photo_url: coverPhotoURL } : {}),
        }),
    });

/**
 * POST /users/me/xp — báo với server rằng em vừa làm một việc đáng thưởng.
 * Client KHÔNG gửi số điểm: server có bảng riêng, và cộng trùng bị chặn bằng
 * khoá tất định (action + ref).
 */
export const awardXp = (action, ref) =>
    apiJson('/users/me/xp', { method: 'POST', ...jsonBody({ action, ...(ref ? { ref } : {}) }) });

/* =========================================================================
   /ai — sinh nội dung. Key Gemini nằm ở SERVER, không còn trong bundle.
   ========================================================================= */

/**
 * POST /ai/generate — nhờ server gọi Gemini hộ.
 * Chỉ giáo viên/admin gọi được. 503 nghĩa là AI đang bận, không phải nội dung rỗng.
 */
export const generateText = (prompt, mucDich) =>
    apiJson('/ai/generate', {
        method: 'POST',
        ...jsonBody({ prompt, ...(mucDich ? { muc_dich: mucDich } : {}) }),
    }).then((r) => r.text);

/* =========================================================================
   /detect — nhận diện vật liệu tái chế.
   ========================================================================= */

/**
 * POST /detect — gửi ảnh, nhận vật liệu đã gộp kèm số lượng.
 *
 * Trình duyệt KHÔNG gọi thẳng HF Space nữa. Space chỉ chạy YOLO (metadata của
 * nó trả `gemini_available: false`), nên phần nhận nhãn vật liệu và kiểm tra an
 * toàn phải do backend làm — key Gemini nằm ở đó. Đi qua backend cũng là chỗ
 * duy nhất áp được đăng nhập và giới hạn tần suất.
 *
 * Trả về: { is_safe, safety_reason, items[], detections[], gemini_labels[],
 *           annotated_image_base64 }
 * `items` = [{ name, label, quantity, manual_input_required, note }] — dùng cái
 * này để hiển thị, `detections` chỉ là hộp thô để vẽ khung.
 *
 * @param {File|Blob} file ảnh JPEG/PNG
 * @param {{runSafetyCheck?: boolean}} opts
 */
export function detectMaterials(file, { runSafetyCheck = true } = {}) {
    const form = new FormData();
    form.append('file', file);
    form.append('run_safety_check', String(runSafetyCheck));
    // Không đặt Content-Type — trình duyệt tự thêm boundary cho multipart.
    return apiJson('/detect', { method: 'POST', body: form });
}

/**
 * POST /stem/projects/match — rank the canonical STEM project bank for the
 * confirmed materials and current lesson. The backend owns learner/profile,
 * concept-tag and 50/30/20 scoring; the browser only renders the result.
 */
export const matchStemProjects = (materials, lessonId) =>
    apiJson('/stem/projects/match', {
        method: 'POST',
        ...jsonBody({ materials, lesson_id: lessonId }),
    });

/* =========================================================================
   /admin — quản trị theo VAI THẬT (custom claim), không so email.
   ========================================================================= */

/** GET /admin/users — danh sách user + vai. 403 nếu người gọi không phải admin. */
export const fetchAdminUsers = (limit) =>
    apiJson(`/admin/users${limit ? `?limit=${encodeURIComponent(limit)}` : ''}`);

/** POST /admin/users/{uid}/role — gán custom claim vai. Chỉ admin. */
export const setUserRole = (uid, role) =>
    apiJson(`/admin/users/${encodeURIComponent(uid)}/role`, {
        method: 'POST',
        ...jsonBody({ role }),
    });

/** DELETE /admin/users/{uid} — reversible soft-deactivation, admin only. */
export const deactivateUser = (uid) =>
    apiJson(`/admin/users/${encodeURIComponent(uid)}`, { method: 'DELETE' });

/**
 * Người đang đăng nhập có phải admin THẬT không.
 * Hỏi server thay vì so email trong JS: danh sách email ở client ai cũng sửa
 * được bằng DevTools, còn vai thật nằm ở custom claim do server cấp.
 */
export async function isRealAdmin() {
    try {
        await fetchAdminUsers(1);
        return true;
    } catch (err) {
        if (err instanceof ApiError && (err.status === 403 || err.status === 401)) return false;
        throw err;
    }
}

/* =========================================================================
   /classes — lớp học. Mã lớp do server cấp (cần transaction để duy nhất).
   ========================================================================= */

export const createClass = (name) =>
    apiJson('/classes', { method: 'POST', ...jsonBody({ name }) });

/** Lớp mình dạy. Luôn theo uid trong token — không truyền uid được. */
export const fetchTeacherClasses = () =>
    apiJson('/classes').then((r) => r.classes || []);

/** Lớp mình đang học. */
export const fetchMyClasses = () =>
    apiJson('/classes/mine').then((r) => r.members || []);

export const fetchClassMembers = (classId) =>
    apiJson(`/classes/${encodeURIComponent(classId)}/members`).then((r) => r.members || []);

export const fetchClassRequests = (classId) =>
    apiJson(`/classes/${encodeURIComponent(classId)}/requests`).then((r) => r.requests || []);

/** HS xin vào lớp bằng mã — luôn xin cho chính mình. */
export const joinClassByCode = (code) =>
    apiJson('/classes/join', { method: 'POST', ...jsonBody({ code }) });

export const approveClassRequest = (classId, studentUid) =>
    apiJson(`/classes/${encodeURIComponent(classId)}/requests/${encodeURIComponent(studentUid)}/approve`,
        { method: 'POST' });

export const rejectClassRequest = (classId, studentUid) =>
    apiJson(`/classes/${encodeURIComponent(classId)}/requests/${encodeURIComponent(studentUid)}/reject`,
        { method: 'POST' });

/** GV xoá thành viên, hoặc HS tự rời lớp (server phân biệt theo người gọi). */
export const removeClassMember = (classId, memberUid) =>
    apiJson(`/classes/${encodeURIComponent(classId)}/members/${encodeURIComponent(memberUid)}`,
        { method: 'DELETE' });

/* =========================================================================
   /lesson-projects — giáo án riêng của giáo viên.
   ========================================================================= */

export const createLessonProject = (title, payload) =>
    apiJson('/lesson-projects', { method: 'POST', ...jsonBody({ title, payload }) });

export const fetchLessonProjects = () =>
    apiJson('/lesson-projects').then((r) => r.projects || []);

export const fetchLessonProject = (id) =>
    apiJson(`/lesson-projects/${encodeURIComponent(id)}`);

export const updateLessonProject = (id, title, payload) =>
    apiJson(`/lesson-projects/${encodeURIComponent(id)}`,
        { method: 'PATCH', ...jsonBody({ title, payload }) });

export const deleteLessonProject = (id) =>
    apiJson(`/lesson-projects/${encodeURIComponent(id)}`, { method: 'DELETE' });

/* =========================================================================
   /learn — luồng học chính (P3). Bất biến: body KHÔNG bao giờ mang điểm/XP,
   server tự tính; đề quiz trả về KHÔNG kèm đáp án.
   ========================================================================= */

/**
 * GET /learn/today — "Hôm nay của em": bài kế tiếp + XP/level/streak + quiz_due.
 * Always pass `courseId` from the open course — without it the reco engine can
 * recommend a lesson from another course (backend scopes by ?course_id=).
 * @param {string|{ studentUid?: string, courseId?: string }} [opts]
 *        string = legacy studentUid-only call
 */
export function fetchToday(opts = {}) {
    if (typeof opts === 'string') opts = { studentUid: opts };
    const q = new URLSearchParams();
    if (opts.studentUid) q.set('student_uid', opts.studentUid);
    if (opts.courseId) q.set('course_id', opts.courseId);
    const qs = q.toString();
    return apiJson(`/learn/today${qs ? `?${qs}` : ''}`);
}

/** POST /learn/unit-done — server ghi event + cộng XP idempotent (nộp lại không cộng đôi). */
export const postUnitDone = (itemId) =>
    apiJson('/learn/unit-done', { method: 'POST', ...jsonBody({ item_id: itemId }) });

/** GET /learn/quiz/next?lesson_id= — 1 quiz đúng biến thể theo hồ sơ, KHÔNG đáp án. */
export const fetchLearnQuiz = (lessonId) =>
    apiJson(`/learn/quiz/next?lesson_id=${encodeURIComponent(lessonId)}`);

/** POST /learn/quiz/submit — chấm server-side, cập nhật mastery, trả nhánh đi tiếp. */
export const submitLearnQuiz = (itemId, answers) =>
    apiJson('/learn/quiz/submit', { method: 'POST', ...jsonBody({ item_id: itemId, answers }) });

/** POST /learn/login-ping — điểm danh: XP +1 idempotent theo ngày + streak. */
export const postLoginPing = () => apiJson('/learn/login-ping', { method: 'POST' });

/** GET /learn/leaderboard — top 10 + hạng của em (chỉ XP nỗ lực). */
export const fetchLeaderboard = () => apiJson('/learn/leaderboard');

/* =========================================================================
   /content — chấm quiz độc lập (P1). Đáp án đọc từ `answer_keys` server-only.
   ========================================================================= */

/** POST /content/quiz/{item_id}/grade → { score, per_question[] }. 409 nếu thiếu answer key. */
export const gradeQuiz = (itemId, answers) =>
    apiJson(`/content/quiz/${encodeURIComponent(itemId)}/grade`, {
        method: 'POST',
        ...jsonBody({ answers }),
    });

/**
 * GET /content/items?lesson_id= — nội dung của một bài, trả về MẢNG item.
 * Với vai học sinh, server chỉ trả bản `published` và đã strip field đáp án
 * khỏi payload. Đây là đường LẤY ĐỀ QUIZ: đề đến từ server, không còn nằm sẵn
 * trong bundle JS như bản cũ.
 *
 * Endpoint bọc kết quả trong `{items: [...]}` — bóc luôn ở đây để nơi gọi nhận
 * đúng một mảng. Trả thẳng cả phong bì ra ngoài thì `.find()` phía trên nổ
 * TypeError và học sinh không thấy quiz nào cả.
 */
export const fetchContentItems = async (lessonId) => {
    const body = await apiJson(`/content/items?lesson_id=${encodeURIComponent(lessonId)}`);
    if (Array.isArray(body)) return { items: body, ladder: null };
    return { items: body?.items || [], ladder: body?.ladder || null };
};

/** GET /content/courses — published course catalog (student/teacher). */
export const fetchContentCourses = () =>
    apiJson('/content/courses').then((r) => (Array.isArray(r) ? r : (r?.courses || [])));

/** GET /content/lessons?course_id= — published lessons for one course. */
export const fetchContentLessons = (courseId) =>
    apiJson(`/content/lessons?course_id=${encodeURIComponent(courseId)}`)
        .then((r) => (Array.isArray(r) ? r : (r?.lessons || [])));

/* =========================================================================
   /reco — cá nhân hóa (P2).
   ========================================================================= */

/** GET /reco/next?student_uid= — bài kế tiếp + lý do; server đồng thời ghi log. */
export const fetchNextLesson = (studentUid) =>
    apiJson(`/reco/next?student_uid=${encodeURIComponent(studentUid)}`);

/**
 * POST /reco/events — ghi event append-only.
 * Học sinh CHỈ được gửi các type trong danh sách này; `quiz_submit`/`code_submit`
 * là server-only (backend tự ghi khi chấm) nên client gửi sẽ bị 4xx — đó là
 * chủ đích chống gian lận, đừng "sửa" bằng cách gọi thay.
 */
export const STUDENT_EVENT_TYPES = Object.freeze([
    'login', 'lesson_start', 'lesson_done', 'lesson_abandon',
    'video_progress', 'slide_progress', 'content_progress',
]);

export const postEvent = ({ studentUid, type, payload = {} }) =>
    apiJson('/reco/events', {
        method: 'POST',
        ...jsonBody({ student_uid: studentUid, type, payload }),
    });

/**
 * GET /reco/placement/questions?grade= — đề placement KHÔNG đáp án.
 * `grade` (6–9) BẮT BUỘC, server 422 nếu thiếu hoặc ngoài khoảng.
 * Endpoint này chỉ mở cho vai `student`: giáo viên/admin gọi sẽ bị 403.
 */
export const fetchPlacementQuestions = (grade) =>
    apiJson(`/reco/placement/questions?grade=${encodeURIComponent(grade)}`);

/**
 * POST /reco/placement/submit — server chấm từ answer_keys + khởi tạo mastery.
 * `answers`: [{ question_id, answer_index }] hoặc { question_id, khong_biet: true }
 * cho câu "Em chưa học phần này". Nộp lại = làm lại từ đầu (server ghi đè).
 */
export const submitPlacement = ({ grade, answers }) =>
    apiJson('/reco/placement/submit', {
        method: 'POST',
        ...jsonBody({ grade, answers }),
    });

/** GET /reco/placement/results — persisted result for the current student. */
export const fetchPlacementResult = () => apiJson('/reco/placement/results');

/* =========================================================================
   /curriculum — teacher-owned structured curriculum authoring.
   ========================================================================= */
export const generateCurriculum = (payload) =>
    apiJson('/curriculum/generate', { method: 'POST', ...jsonBody(payload) });

export const fetchCurriculum = (curriculumId) =>
    apiJson(`/curriculum/${encodeURIComponent(curriculumId)}`);

export const patchCurriculumOutline = (curriculumId, outline) =>
    apiJson(`/curriculum/${encodeURIComponent(curriculumId)}/outline`, {
        method: 'PATCH', ...jsonBody({ outline }),
    });

export const patchCurriculumStatus = (curriculumId, status) =>
    apiJson(`/curriculum/${encodeURIComponent(curriculumId)}/status`, {
        method: 'PATCH', ...jsonBody({ status }),
    });

export const regenerateLecture = (curriculumId, lectureOrder, reason = null) =>
    apiJson(`/curriculum/${encodeURIComponent(curriculumId)}/regenerate/${lectureOrder}`, {
        method: 'POST', ...jsonBody(reason ? { reason } : {}),
    });

export const fetchCurriculumLectures = (curriculumId) =>
    apiJson(`/curriculum/${encodeURIComponent(curriculumId)}/lectures`);

/* =========================================================================
   /progress — tiến độ theo curriculum.
   ========================================================================= */

/** POST /progress — đánh dấu hoàn thành 1 lecture (idempotent phía server). */
export const postProgress = ({ lectureId, curriculumId, quizScore = null }) =>
    apiJson('/progress', {
        method: 'POST',
        ...jsonBody({
            lecture_id: lectureId,
            curriculum_id: curriculumId,
            ...(quizScore === null ? {} : { quiz_score: quizScore }),
        }),
    });

/** GET /progress/{curriculum_id} — rollup: tổng bài, đã xong, %, danh sách. */
export const fetchProgress = (curriculumId) =>
    apiJson(`/progress/${encodeURIComponent(curriculumId)}`);
