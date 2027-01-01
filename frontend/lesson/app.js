/* =========================================
   ReSTEM AI — Trợ Lý Soạn Giáo Án
   =========================================
   Hợp nhất script.js + project-manager.js cũ thành MỘT module ESM.

   Bản trước tách làm hai file nạp qua <script> toàn cục và lưu song song vào
   HAI collection (`lessons` và `lesson_projects`) với schema khác nhau, khiến:
     - Nút "Lưu vào thư viện" luôn bị firestore.rules từ chối (ghi `uid` thay vì `authorId`).
     - Hai hàm cùng vẽ vào #historyList, cái nào chạy sau thắng.
     - Cộng XP hai lần cho một lần lưu.

   Giờ chỉ còn DUY NHẤT collection lesson_projects, một luồng lưu, và cộng XP
   đúng một lần cho mỗi dự án.
   ========================================= */

// Chỉ còn phần đăng nhập: giáo án đã chuyển hẳn sang backend nên trang này
// không đụng Firestore nữa.
import { auth, onAuthStateChanged, signOut } from '../shared/firebase.js';

import { dialog } from '../shared/dialog.js';
import {
    $, html, raw, escapeHtml, formatRelativeTime, setButtonLoading,
    sanitizeGeneratedHtml, avatarUrl,
} from '../shared/dom.js';
import { toMillis } from '../shared/schema.js';
import {
    generateText, detectMaterials, createLessonProject, updateLessonProject,
    fetchLessonProjects, fetchLessonProject, deleteLessonProject,
    generateCurriculum, fetchCurriculum, patchCurriculumOutline,
    patchCurriculumStatus, regenerateLecture, fetchCurriculumLectures,
} from '../shared/api.js';
import { fetchRole, ROLES } from '../shared/session.js';

/* ============================================================
   CẤU HÌNH AI
   ============================================================ */
// Không còn hằng số endpoint AI nào ở đây: cả Gemini (generateText) lẫn nhận
// diện vật liệu (detectMaterials) đều đi qua backend trong shared/api.js.

/* ============================================================
   TRẠNG THÁI
   ============================================================ */

const emptyProject = () => ({
    id: null,
    title: '',
    grade: 'THCS',
    duration: 45,
    subject: '',
    objectives: '',
    materials: '',
    status: 'draft',            // draft | lesson_created | worksheet_created | script_created
    currentStep: 1,
    lessonPlan: null,           // { html, createdAt }
    worksheet: null,            // { student, teacher, type, focus, createdAt }
    videoScript: null,          // { html, createdAt }
    teacherNotes: '',
    authorId: null,
    authorName: null
});

let currentUser = null;
let currentProject = emptyProject();
let currentStep = 1;
let allProjects = [];           // thư viện đã nạp, phục vụ tìm kiếm tại chỗ
let activeCurriculum = null;

const STATUS_META = {
    draft: { label: 'Nháp', percent: 20 },
    lesson_created: { label: 'Đã có giáo án', percent: 40 },
    worksheet_created: { label: 'Đã có phiếu BT', percent: 60 },
    script_created: { label: 'Đã có kịch bản video', percent: 80 },
    completed: { label: 'Hoàn thành', percent: 100 }
};
const statusLabel = (s) => (STATUS_META[s] || STATUS_META.draft).label;
const statusPercent = (s) => (STATUS_META[s] || STATUS_META.draft).percent;

/* ============================================================
   XÁC THỰC
   ============================================================ */

onAuthStateChanged(auth, async (user) => {
    if (!user) {
        currentUser = null;
        redirectToLogin();
        return;
    }

    // Soạn giáo án chỉ dành cho GIÁO VIÊN — theo custom claim mà backend cấp
    // khi đăng ký và kiểm lại trên mọi request.
    const role = await fetchRole(user.uid);
    if (role !== ROLES.TEACHER) {
        sessionStorage.setItem(
            'roleBlockMsg',
            'Chức năng soạn giáo án chỉ dành cho tài khoản giáo viên.'
        );
        window.location.href = '../index.html';
        return;
    }

    currentUser = user;
    if ($('userInfo')) {
        $('userInfo').style.display = 'flex';
        $('userAvatar').src = avatarUrl(user.displayName, user.photoURL);
        $('userName').textContent = user.displayName || 'Giáo viên';
    }
    loadProjectLibrary();
});

// Chặn lách bằng nút back: kiểm tra lại khi tab hiện lên.
document.addEventListener('visibilitychange', () => {
    if (!document.hidden && !currentUser) redirectToLogin();
});

function redirectToLogin() {
    sessionStorage.setItem('redirectAfterLogin', window.location.href);
    window.location.href = '../login.html';
}

$('logoutBtn')?.addEventListener('click', async () => {
    await signOut(auth);
    showToast('Đã đăng xuất');
});

/* ============================================================
   ĐIỀU HƯỚNG BƯỚC
   ============================================================ */

/**
 * Hiện một bước bất kỳ (1–5).
 * Sidebar chỉ có 3 mục (bước 1–3); bước 4/5 là tính năng thêm nên phải bọc
 * guard — bản trước querySelector thẳng vào mục không tồn tại và ném lỗi khi
 * khôi phục một dự án đang ở bước 4/5.
 */
function showStep(step) {
    currentStep = step;
    document.querySelectorAll('.step-content').forEach((el) => el.classList.remove('active'));
    $(`step-${step}`)?.classList.add('active');

    document.querySelectorAll('.step-item').forEach((el, index) => {
        el.classList.toggle('completed', index + 1 < step && step <= 3);
        el.classList.toggle('active', index + 1 === step);
    });

    window.scrollTo({ top: 0, behavior: 'smooth' });
}

/** Môn Lập trình -> không cần vật liệu, bỏ qua Bước 2. */
const isCodingSubject = () => ($('subject')?.value || currentProject.subject) === 'Lập trình';

/**
 * Cập nhật luồng theo môn học: môn Lập trình chỉ có 2 bước (bỏ "Vật Liệu").
 *
 * Bài lập trình thuần không có vật liệu vật lý nào để chụp, nên bắt giáo viên đi
 * qua bước nhận diện vật liệu là một ngõ cụt: validateStep(2) chặn không cho đi
 * tiếp khi ô vật liệu rỗng. Vì vậy khi môn là Lập trình thì ẩn hẳn mục Bước 2 ở
 * sidebar, đánh số lại mục còn lại và sửa nhãn "Bước x/y" cho khớp — nếu chỉ ẩn
 * mà vẫn để "Bước 3/3" thì người dùng tưởng mình bị nhảy cóc mất một bước.
 */
function applyCodingFlow(coding) {
    const step2Item = document.querySelector('.step-item[data-step="2"]');
    if (step2Item) step2Item.style.display = coding ? 'none' : '';

    const sub = document.querySelector('.progress-subtitle');
    if (sub) sub.textContent = coding ? '2 bước đơn giản' : '3 bước đơn giản';

    // Mục "Tạo Giáo Án" là bước cuối: đánh số theo luồng đang chạy, không cứng '3'.
    const step3Number = document.querySelector('.step-item[data-step="3"] .step-number');
    if (step3Number) step3Number.textContent = coding ? '2' : '3';

    const b1 = document.querySelector('#step-1 .step-badge');
    const b3 = document.querySelector('#step-3 .step-badge');
    if (b1) b1.textContent = coding ? 'Bước 1/2' : 'Bước 1/3';
    if (b3) b3.textContent = coding ? 'Bước 2/2' : 'Bước 3/3';
}

window.nextStep = (step) => {
    if (!validateStep(currentStep)) return;
    saveStepData(currentStep);
    // Từ Bước 1: nếu là Lập trình thì bỏ qua Bước 2 (vật liệu), sang thẳng tạo giáo án.
    if (currentStep === 1 && isCodingSubject()) {
        currentProject.materials = '';
        applyCodingFlow(true);
        return showStep(3);
    }
    if (currentStep === 1) applyCodingFlow(false);
    showStep(step);
};
window.prevStep = (step) => {
    // Ở giáo án Lập trình, nút "Quay lại" của Bước 3 phải về Bước 1 (không có Bước 2).
    if (step === 2 && isCodingSubject()) return showStep(1);
    showStep(step);
};
window.goToWorksheet = () => showStep(4);
window.goToScript = () => showStep(6);
window.backToLesson = () => showStep(3);

// Đổi môn -> cập nhật ngay luồng (ẩn/hiện Bước 2 vật liệu).
$('subject')?.addEventListener('change', () => applyCodingFlow(isCodingSubject()));

function validateStep(step) {
    if (step === 1 && !$('subject').value.trim()) {
        showToast('Vui lòng nhập môn học', 'error');
        $('subject').focus();
        return false;
    }
    if (step === 2 && !$('materials').value.trim()) {
        showToast('Vui lòng nhập vật liệu hoặc tải ảnh lên', 'error');
        return false;
    }
    return true;
}

function saveStepData(step) {
    if (step === 1) {
        currentProject.title = $('projectName')?.value?.trim()
            || `${$('subject').value} - ${$('grade').value}`;
        currentProject.grade = $('grade').value;
        currentProject.duration = parseInt($('duration').value, 10) || 45;  // số, không phải chuỗi
        currentProject.subject = $('subject').value.trim();
        currentProject.objectives = $('objectives').value.trim();
    } else if (step === 2) {
        currentProject.materials = $('materials').value.trim();
    }
}

window.resetWorkflow = () => {
    currentProject = emptyProject();
    if ($('projectName')) $('projectName').value = '';
    $('grade').value = 'THCS';
    $('duration').value = 45;
    $('subject').value = '';
    $('objectives').value = '';
    $('materials').value = '';

    ['lessonPreview', 'completionActions', 'worksheetPreview', 'scriptPreview']
        .forEach((id) => { if ($(id)) $(id).style.display = 'none'; });

    applyCodingFlow(false);     // môn đã bị xoá -> quay về luồng 3 bước mặc định
    showStep(1);
    showToast('Đã reset, bắt đầu bài mới!');
};

/* ============================================================
   GỌI GEMINI
   ============================================================ */

/**
 * Gọi AI qua BACKEND — key Gemini không còn nằm trong trình duyệt.
 *
 * Bản trước gọi thẳng endpoint Gemini với key lấy từ
 * shared/config.js. Web tĩnh thì key buộc phải có mặt trong bundle mới gọi
 * được, nên ai mở tab Network cũng copy được và xài hết quota của dự án. Không
 * có cách nào che ở phía client — chỉ có cách chuyển lời gọi về server.
 *
 * Việc xoay vòng key khi hết quota giờ là chuyện của server
 * (backend/shared/gemini_client.py đã có sẵn pool), nên ở đây không còn vòng lặp
 * thử từng key nữa.
 *
 * @param {Array<{text:string}>} parts các mảnh prompt (giữ nguyên chữ ký cũ)
 */
async function geminiGenerate(parts) {
    const prompt = parts.map((p) => p?.text || '').join('\n').trim();
    if (!prompt) throw new Error('Chưa có nội dung để gửi cho AI.');
    return generateText(prompt, 'soan_giao_an');
}

/** Trích JSON từ phản hồi (bỏ rào ```json, cắt lấy phần {...}). */
function parseJsonResponse(text) {
    let clean = text.trim().replace(/^```json\s*/i, '').replace(/^```\s*/i, '').replace(/\s*```$/i, '');
    const first = clean.indexOf('{');
    const last = clean.lastIndexOf('}');
    if (first >= 0 && last > first) clean = clean.slice(first, last + 1);

    try {
        return JSON.parse(clean);
    } catch {
        // Dự phòng: bóc riêng title + htmlContent nếu JSON hơi lệch.
        const title = clean.match(/"title"\s*:\s*"([^"]+)"/)?.[1];
        const htmlContent = clean.match(/"htmlContent"\s*:\s*"([\s\S]+?)"\s*}/)?.[1];
        if (title && htmlContent) {
            return { title, htmlContent: htmlContent.replace(/\\n/g, '\n').replace(/\\t/g, '\t') };
        }
        throw new Error('Không thể phân tích phản hồi từ AI. Vui lòng thử lại.');
    }
}

/* ============================================================
   BƯỚC 2 — NHẬN DIỆN VẬT LIỆU
   ============================================================ */

$('yoloBtn')?.addEventListener('click', () => $('hiddenYoloInput')?.click());

$('hiddenYoloInput')?.addEventListener('change', async (e) => {
    const file = e.target.files[0];
    if (!file) return;

    const status = $('statusStep2');
    const restore = setButtonLoading($('yoloBtn'), '<i class="ri-loader-4-line" style="animation:spin 1s linear infinite"></i> Đang nhận diện...');
    status.textContent = 'AI đang phân tích ảnh...';

    try {
        // Qua BACKEND, không gọi thẳng HF Space: Space chỉ có YOLO, phần nhãn
        // vật liệu + kiểm tra an toàn do backend chạy bằng key Gemini của nó.
        const data = await detectMaterials(file);

        if (data.is_safe === false) {
            status.textContent = `Ảnh không phù hợp: ${data.safety_reason || 'vui lòng chọn ảnh khác'}`;
            showToast('Ảnh không phù hợp, vui lòng chọn ảnh khác', 'error');
            return;
        }

        // `items` đã gộp theo loại kèm số lượng. Bản trước đọc `label_counts` —
        // một field CHƯA BAO GIỜ tồn tại — nên ô vật liệu bị đặt thành chuỗi
        // rỗng trong khi vẫn báo "thành công", và bước 2 chặn không cho đi tiếp.
        const items = data.items || [];
        if (!items.length) {
            status.textContent = 'Không nhận ra vật liệu nào — em nhập tay giúp nhé.';
            showToast('Chưa nhận ra vật liệu, vui lòng nhập tay', 'error');
            return;
        }

        // quantity = 0 nghĩa là AI thấy nhưng không đếm được → ghi tên, không bịa số.
        $('materials').value = items
            .map((it) => (it.quantity > 0 ? `${it.quantity} ${it.label}` : it.label))
            .join(', ');

        const needManual = items.filter((it) => it.manual_input_required).length;
        status.textContent = needManual
            ? `✓ Đã nhận diện — ${needManual} loại cần em tự điền số lượng.`
            : '✓ Đã nhận diện thành công!';
        showToast('Nhận diện vật liệu thành công!');
    } catch (error) {
        // Không kết nối được máy chủ AI: giữ nguyên ô nhập để giáo viên tự điền,
        // KHÔNG bịa ra vật liệu giả như bản trước.
        console.warn(error);
        status.textContent = 'Không kết nối được máy chủ AI. Vui lòng nhập tay danh sách vật liệu.';
        showToast('Không kết nối được AI, vui lòng nhập tay', 'error');
    } finally {
        restore();
    }
});

/* ============================================================
   BƯỚC 3 — TẠO GIÁO ÁN
   ============================================================ */

$('generateLessonBtn')?.addEventListener('click', async () => {
    const status = $('statusStep3');
    const restore = setButtonLoading($('generateLessonBtn'), '<i class="ri-loader-4-line" style="animation:spin 1s linear infinite"></i> AI đang soạn bài...');
    status.textContent = 'Đang kết nối tới Gemini AI...';

    // Bài Lập trình đi tắt qua Bước 2 nên `materials` luôn rỗng. Nói rõ cho AI là
    // "không có vật liệu" thay vì đưa một dòng trống — bản trước để trống khiến AI
    // tự bịa ra dụng cụ thủ công cho một bài học chỉ cần máy tính.
    const coding = currentProject.subject === 'Lập trình';
    const materialsLine = coding
        ? 'Đây là bài LẬP TRÌNH thuần — KHÔNG dùng vật liệu/dụng cụ vật lý; tập trung vào máy tính, phần mềm và ví dụ code cụ thể.'
        : `Chủ đề/Vật liệu sử dụng: ${currentProject.materials}.`;

    const prompt = `
        Đóng vai giáo viên giỏi bậc THCS. Soạn giáo án chi tiết môn ${currentProject.subject} (Lập trình hoặc STEM) cho học sinh THCS.
        Thời lượng: ${currentProject.duration} phút.
        ${materialsLine}
        Mục tiêu bài học: ${currentProject.objectives}.

        QUAN TRỌNG: Trả về JSON hợp lệ với cấu trúc:
        { "title": "Tên bài học (ngắn gọn, hấp dẫn)", "htmlContent": "Nội dung HTML của giáo án" }

        Lưu ý khi tạo htmlContent:
        - TRÌNH BÀY CHUẨN GIÁO ÁN THEO CÔNG VĂN 5512 của Bộ GD&ĐT Việt Nam, gồm đầy đủ:
          I. MỤC TIÊU (Kiến thức, Năng lực, Phẩm chất);
          II. THIẾT BỊ DẠY HỌC VÀ HỌC LIỆU;
          III. TIẾN TRÌNH DẠY HỌC theo 4 hoạt động (1. Mở đầu/Xác định vấn đề; 2. Hình thành kiến thức mới; 3. Luyện tập; 4. Vận dụng),
          mỗi hoạt động ghi rõ: a) Mục tiêu, b) Nội dung, c) Sản phẩm, d) Tổ chức thực hiện.
        - Dùng <h3> cho đề mục, <h4> cho hoạt động; dùng <ul>, <p>, <table> khi cần; KHÔNG dùng Markdown; KHÔNG dùng <html>/<body>
        - Trong HTML, dùng dấu nháy đơn (') cho thuộc tính
        Chỉ trả về JSON object, không thêm text nào khác.`;

    try {
        const data = parseJsonResponse(await geminiGenerate([{ text: prompt }]));

        currentProject.title = data.title;
        const safeLessonHtml = sanitizeGeneratedHtml(data.htmlContent);
        currentProject.lessonPlan = { html: safeLessonHtml, createdAt: Date.now() };
        currentProject.status = 'lesson_created';
        currentProject.currentStep = 3;

        $('lessonTitle').textContent = data.title;
        $('lessonContent').innerHTML = safeLessonHtml;
        $('lessonPreview').style.display = 'block';
        $('completionActions').style.display = 'block';
        if ($('saveLessonBtn')) $('saveLessonBtn').style.display = 'inline-flex';

        status.textContent = '✓ Đã soạn xong giáo án!';
        showToast('Tạo giáo án thành công!');

        // Kéo màn hình xuống chỗ giáo án vừa sinh.
        //
        // Khối kết quả nằm DƯỚI nút bấm, mà nút lại ở giữa màn hình, nên sau khi
        // soạn xong nội dung rơi ra ngoài vùng nhìn thấy: người dùng bấm nút,
        // thấy y nguyên màn hình cũ, tưởng nút hỏng. Không cuộn thì mọi thứ chạy
        // đúng mà vẫn bị coi là lỗi.
        $('lessonPreview')?.scrollIntoView({ behavior: 'smooth', block: 'start' });

        // Tự lưu vào thư viện (tạo doc mới -> cộng XP đúng một lần).
        //
        // Hỏng thì phải NÓI. Trước đây chỉ console.error: giáo viên đọc được
        // "✓ Đã soạn xong giáo án!" rồi đóng tab, đinh ninh bài đã nằm trong thư
        // viện — trong khi POST /lesson-projects có thể trả 503/403 và bài bay
        // sạch. Nút "Lưu vào thư viện" đã hiện sẵn ở trên, nên chỉ cần chỉ họ bấm.
        try {
            await saveProject();
        } catch (saveError) {
            console.error('Tự lưu thất bại:', saveError);
            status.textContent = '✓ Đã soạn xong giáo án — nhưng CHƯA lưu được vào thư viện.';
            showToast(
                `Chưa lưu được vào thư viện: ${saveError?.message || 'lỗi không rõ'}. `
                + 'Thầy/cô bấm "Lưu vào thư viện" để thử lại nhé.',
                'error'
            );
        }
    } catch (error) {
        console.error(error);
        status.textContent = 'Lỗi: ' + error.message;
        showToast('Lỗi khi tạo giáo án: ' + error.message, 'error');
    } finally {
        restore();
    }
});

/* Structured curriculum is the primary authoring path.  The older freeform
 * lesson generator above remains explicitly a single-lesson/note fallback. */
function renderCurriculumOutline(curriculum) {
    const container = $('curriculumOutline');
    if (!container) return;
    container.innerHTML = html`${(curriculum.outline || []).map((entry, index) => raw(`
        <div class="form-group" data-outline-order="${index + 1}">
            <label>Bài ${index + 1}</label>
            <input class="form-input curriculum-title" value="${escapeHtml(entry.title || '')}">
            <textarea class="form-textarea curriculum-objectives" rows="2">${escapeHtml((entry.objectives || []).join('\n'))}</textarea>
        </div>`))}`;
}

function renderCurriculumLectures(lectures) {
    const container = $('curriculumLectures');
    if (!container) return;
    container.innerHTML = html`${lectures.map((lecture) => raw(`
        <article class="preview-container" style="display:block;margin-top:16px">
            <h3>${escapeHtml(`${lecture.order}. ${lecture.title}`)}</h3>
            <div class="preview-body">${sanitizeGeneratedHtml(lecture.content || '')}</div>
            <p>${escapeHtml(`Bài tập: ${(lecture.exercises || []).length} · Câu hỏi: ${(lecture.quiz || []).length}`)}</p>
            <button class="btn btn-outline curriculum-regenerate" data-order="${lecture.order}">Tạo lại bài này</button>
        </article>`))}`;
    container.querySelectorAll('.curriculum-regenerate').forEach((button) => {
        button.addEventListener('click', async () => {
            const order = Number(button.dataset.order);
            const before = lectures.find((lecture) => lecture.order === order)?.updated_at || null;
            button.disabled = true;
            try {
                await regenerateLecture(activeCurriculum.curriculum_id, Number(button.dataset.order));
                $('curriculumStatus').textContent = 'Đang tạo lại bài giảng...';
                const refreshed = await pollRegeneratedLecture(activeCurriculum.curriculum_id, order, before);
                renderCurriculumLectures(refreshed);
                $('curriculumStatus').textContent = 'Đã tạo lại bài giảng.';
            } catch (error) {
                $('curriculumStatus').textContent = `Lỗi tạo lại bài giảng: ${error.message}`;
                showToast(error.message, 'error');
            } finally {
                button.disabled = false;
            }
        });
    });
}

async function pollRegeneratedLecture(curriculumId, order, previousUpdatedAt) {
    for (let attempt = 0; attempt < 60; attempt += 1) {
        const [result, curriculum] = await Promise.all([
            fetchCurriculumLectures(curriculumId),
            fetchCurriculum(curriculumId),
        ]);
        if (curriculum.last_error) {
            throw new Error(curriculum.last_error);
        }
        const lecture = (result.lectures || []).find((item) => item.order === order);
        if (lecture && lecture.updated_at && lecture.updated_at !== previousUpdatedAt) {
            return result.lectures;
        }
        await new Promise((resolve) => setTimeout(resolve, 1500));
    }
    throw new Error('Bài giảng chưa tạo lại xong; thầy/cô thử tải lại sau ít phút.');
}

async function pollCurriculum(curriculumId, desiredStatus) {
    for (let attempt = 0; attempt < 60; attempt += 1) {
        const curriculum = await fetchCurriculum(curriculumId);
        activeCurriculum = curriculum;
        $('curriculumStatus').textContent = curriculum.status === 'failed'
            ? `Không thể tạo chương trình: ${curriculum.error || 'lỗi không rõ'}`
            : `Trạng thái: ${curriculum.status}${curriculum.queue_position ? ` (còn ${curriculum.queue_position} lượt)` : ''}`;
        if (curriculum.status === desiredStatus || curriculum.status === 'failed') return curriculum;
        await new Promise((resolve) => setTimeout(resolve, 1500));
    }
    throw new Error('Tạo chương trình đang mất nhiều thời gian hơn dự kiến; thầy/cô tải lại trang để kiểm tra tiến độ.');
}

$('generateCurriculumBtn')?.addEventListener('click', async () => {
    saveStepData(1);
    if (!currentProject.subject) return showToast('Hãy chọn môn học trước khi tạo chương trình.', 'error');
    const restore = setButtonLoading($('generateCurriculumBtn'), '<i class="ri-loader-4-line"></i> Đang tạo đề cương...');
    try {
        const generated = await generateCurriculum({
            track: $('curriculumTrack').value,
            subject: currentProject.title,
            requirements: currentProject.objectives || null,
            lecture_count: 5,
            difficulty: $('curriculumDifficulty').value,
        });
        const curriculum = await pollCurriculum(generated.curriculum_id, 'draft');
        if (curriculum.status === 'failed') throw new Error(curriculum.error || 'Tạo đề cương thất bại.');
        $('curriculumPreview').style.display = 'block';
        $('curriculumTitle').textContent = `Đề cương: ${curriculum.subject}`;
        renderCurriculumOutline(curriculum);
    } catch (error) {
        $('curriculumStatus').textContent = `Lỗi: ${error.message}`;
        showToast(`Không tạo được đề cương: ${error.message}`, 'error');
    } finally {
        restore();
    }
});

async function saveCurriculumOutline() {
    if (!activeCurriculum) return;
    const outline = [...document.querySelectorAll('#curriculumOutline [data-outline-order]')].map((row, index) => ({
        order: index + 1,
        title: row.querySelector('.curriculum-title').value.trim(),
        objectives: row.querySelector('.curriculum-objectives').value.split('\n').map((v) => v.trim()).filter(Boolean),
    })).filter((entry) => entry.title);
    if (!outline.length) throw new Error('Đề cương cần ít nhất một bài học.');
    const curriculumId = activeCurriculum.curriculum_id;
    // PATCH /outline returns a thin {curriculum_id,outline,lecture_count} envelope —
    // not CurriculumOut. Refetch so later approve/poll still see status/subject/error.
    await patchCurriculumOutline(curriculumId, outline);
    activeCurriculum = await fetchCurriculum(curriculumId);
    $('curriculumStatus').textContent = 'Đã lưu đề cương; thầy/cô có thể duyệt để tạo bài giảng.';
}

$('saveCurriculumOutlineBtn')?.addEventListener('click', () => {
    saveCurriculumOutline().catch((error) => showToast(error.message, 'error'));
});

$('approveCurriculumBtn')?.addEventListener('click', async () => {
    if (!activeCurriculum) return;
    await saveCurriculumOutline();
    await patchCurriculumStatus(activeCurriculum.curriculum_id, 'approved');
    const curriculum = await pollCurriculum(activeCurriculum.curriculum_id, 'approved');
    if (curriculum.status === 'failed') return;
    const result = await fetchCurriculumLectures(activeCurriculum.curriculum_id);
    renderCurriculumLectures(result.lectures || []);
});

/* ---------- Sửa giáo án tại chỗ ---------- */

$('editLessonBtn')?.addEventListener('click', () => {
    const content = $('lessonContent');
    const editing = content.getAttribute('contenteditable') === 'true';
    content.setAttribute('contenteditable', editing ? 'false' : 'true');
    $('editLessonBtn').innerHTML = editing ? '<i class="ri-edit-line"></i>' : '<i class="ri-save-line"></i>';
    if (editing) {
        if (currentProject.lessonPlan) {
            currentProject.lessonPlan.html = sanitizeGeneratedHtml(content.innerHTML);
            content.innerHTML = currentProject.lessonPlan.html;
        }
        showToast('Đã lưu chỉnh sửa');
    } else {
        content.focus();
        showToast('Chế độ chỉnh sửa');
    }
});

/* ============================================================
   BƯỚC 4 — PHIẾU BÀI TẬP
   ============================================================ */

$('generateWorksheetBtn')?.addEventListener('click', async () => {
    const status = $('statusWorksheet');
    const wsType = $('wsType').value;
    const wsFocus = $('wsFocus').value;

    const restore = setButtonLoading($('generateWorksheetBtn'), '<i class="ri-loader-4-line" style="animation:spin 1s linear infinite"></i> Đang tạo phiếu...');
    status.textContent = `Đang tạo phiếu ${wsType === 'group' ? 'nhóm' : 'cá nhân'}...`;

    const spec = wsType === 'group'
        ? `Tạo PHIẾU HỌC TẬP NHÓM. Có bảng (table border='1' style='border-collapse:collapse;width:100%;max-width:600px') để điền kết quả thực hành, các cột: Bước thực hiện, Hiện tượng quan sát, Kết quả/Giải thích. Thêm phần "Phân công nhiệm vụ" ở đầu.`
        : `Tạo PHIẾU BÀI TẬP CÁ NHÂN gồm 3 câu trắc nghiệm (A, B, C, D) và 1 câu tự luận ngắn.`;

    const context = currentProject.title
        ? `Dựa trên bài học: "${currentProject.title}" (Môn: ${currentProject.subject}, Lớp: ${currentProject.grade}).`
        : `Tạo phiếu bài tập cho môn ${currentProject.subject || 'học'} lớp ${currentProject.grade}.`;

    const prompt = `
        ${context}
        ${spec}
        Yêu cầu đặc biệt của giáo viên: "${wsFocus}".
        Công thức toán dùng LaTeX: \\(...\\) cho inline, \\[...\\] cho display.

        QUAN TRỌNG: Trả về đúng format sau (KHÔNG dùng JSON):
        ===STUDENT_VERSION===
        [HTML phiếu cho học sinh - KHÔNG có đáp án]
        ===END_STUDENT===
        ===TEACHER_VERSION===
        [HTML đáp án chi tiết cho giáo viên]
        ===END_TEACHER===
        Dùng font-family:'Baloo 2',Arial,sans-serif. Bảng style='border-collapse:collapse;width:100%;max-width:700px;margin:20px auto'.
        KHÔNG thêm text nào ngoài 2 phần trên.`;

    try {
        const response = await geminiGenerate([{ text: prompt }]);
        const student = response.match(/===STUDENT_VERSION===([\s\S]*?)===END_STUDENT===/)?.[1]?.trim();
        const teacher = response.match(/===TEACHER_VERSION===([\s\S]*?)===END_TEACHER===/)?.[1]?.trim();
        if (!student || !teacher) throw new Error('Không tìm thấy dấu phân cách trong phản hồi');

        // Lưu RIÊNG hai bản — bản trước lưu cả chuỗi thô nên khi xuất PDF/Word lộ
        // ra các dấu ===STUDENT_VERSION===.
        currentProject.worksheet = {
            student: sanitizeGeneratedHtml(student),
            teacher: sanitizeGeneratedHtml(teacher),
            type: wsType, focus: wsFocus,
            createdAt: Date.now()
        };
        if (currentProject.status === 'lesson_created') currentProject.status = 'worksheet_created';

        renderWorksheet(currentProject.worksheet);
        $('worksheetPreview').style.display = 'block';
        status.textContent = '✓ Đã tạo xong phiếu bài tập!';
        showToast('Tạo phiếu bài tập thành công!');

        if (currentUser && currentProject.id) {
            try { await saveProject(); } catch (err) { console.error('Lưu phiếu thất bại:', err); }
        }
    } catch (error) {
        console.error(error);
        status.textContent = 'Lỗi: ' + error.message;
        showToast('Lỗi khi tạo phiếu: ' + error.message, 'error');
    } finally {
        restore();
    }
});

/** Vẽ phiếu bài tập kèm nút chuyển bản HS/GV và tải DOCX. Dùng cho cả tạo mới lẫn khôi phục. */
function renderWorksheet(worksheet) {
    $('worksheetContent').innerHTML = html`
        <div style="font-family:'Baloo 2',Arial,sans-serif">
            <div style="margin-bottom:20px;display:flex;gap:10px;justify-content:center;flex-wrap:wrap">
                <button id="viewStudentBtn" class="btn btn-primary">Phiếu Học Sinh</button>
                <button id="viewTeacherBtn" class="btn btn-outline">Đáp Án GV</button>
                <button id="downloadDocxBtn" class="btn btn-success"><i class="ri-file-word-line"></i> Tải DOCX</button>
            </div>
            <div id="worksheetDisplay">${raw(sanitizeGeneratedHtml(worksheet.student))}</div>
        </div>`;

    const showView = (view) => {
        $('worksheetDisplay').innerHTML = sanitizeGeneratedHtml(
            view === 'teacher' ? worksheet.teacher : worksheet.student
        );
        $('worksheetDisplay').dataset.view = view;      // để nút sửa biết đang xem bản nào
        $('viewStudentBtn').className = `btn ${view === 'student' ? 'btn-primary' : 'btn-outline'}`;
        $('viewTeacherBtn').className = `btn ${view === 'teacher' ? 'btn-primary' : 'btn-outline'}`;
        window.MathJax?.typesetPromise?.().catch(() => {});
    };

    $('viewStudentBtn').addEventListener('click', () => showView('student'));
    $('viewTeacherBtn').addEventListener('click', () => showView('teacher'));
    $('downloadDocxBtn').addEventListener('click', downloadWorksheetDocx);
    showView('student');

    window.MathJax?.typesetPromise?.().catch(() => {});
}

/* Sửa phiếu tại chỗ: bật contenteditable cho bản đang xem, lưu lại đúng bản đó. */
$('editWorksheetBtn')?.addEventListener('click', () => {
    const display = $('worksheetDisplay');
    if (!display || !currentProject.worksheet) return;

    const editing = display.getAttribute('contenteditable') === 'true';
    display.setAttribute('contenteditable', editing ? 'false' : 'true');
    $('editWorksheetBtn').innerHTML = editing ? '<i class="ri-edit-line"></i>' : '<i class="ri-save-line"></i>';

    if (editing) {
        const view = display.dataset.view === 'teacher' ? 'teacher' : 'student';
        currentProject.worksheet[view] = sanitizeGeneratedHtml(display.innerHTML);
        display.innerHTML = currentProject.worksheet[view];
        showToast('Đã lưu chỉnh sửa phiếu');
    } else {
        display.focus();
        showToast('Chế độ chỉnh sửa');
    }
});

function downloadWorksheetDocx() {
    const ws = currentProject.worksheet;
    if (!ws || !window.htmlDocx) return;

    const docHtml = `
        <!DOCTYPE html><html><head><meta charset="UTF-8"><style>
            body{font-family:'Times New Roman',serif;font-size:14pt;line-height:1.5}
            h1{text-align:center;color:#10b981;font-size:24pt}
            table{border-collapse:collapse;width:100%;margin:20pt 0}
            table,th,td{border:1px solid black;padding:8pt}
            .page-break{page-break-before:always}
        </style></head><body>
            <div><h1>PHIẾU BÀI TẬP</h1>
                <p style="text-align:center">${escapeHtml(currentProject.title || 'Bài học')} — Môn: ${escapeHtml(currentProject.subject || '')} — Lớp: ${escapeHtml(currentProject.grade || '')}</p>
                <hr>${ws.student}</div>
            <div class="page-break"><h1 style="color:#ef4444">ĐÁP ÁN GIÁO VIÊN</h1><hr>${ws.teacher}</div>
        </body></html>`;

    const link = document.createElement('a');
    link.href = URL.createObjectURL(window.htmlDocx.asBlob(docHtml));
    link.download = `Phieu_BT_${(currentProject.title || 'BaiHoc').replace(/[^a-zA-Z0-9]/g, '_')}.docx`;
    link.click();
    showToast('Đã tải xuống file DOCX!');
}

/* ============================================================
   BƯỚC 6 — KỊCH BẢN VIDEO & DÀN Ý SLIDE
   ============================================================ */

$('generateScriptBtn')?.addEventListener('click', async () => {
    if (!currentProject.lessonPlan?.html) {
        return showToast('Hãy tạo giáo án trước khi làm kịch bản video', 'error');
    }
    const status = $('statusScript');
    const focus = $('scriptFocus')?.value?.trim() || '';
    const restore = setButtonLoading($('generateScriptBtn'), '<i class="ri-loader-4-line" style="animation:spin 1s linear infinite"></i> AI đang soạn kịch bản...');
    status.textContent = 'Đang tạo kịch bản video & dàn ý slide...';

    // Rút gọn giáo án để nhắc ngữ cảnh (bỏ thẻ HTML, cắt bớt).
    const lessonText = currentProject.lessonPlan.html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim().substring(0, 1500);

    const prompt = `
        Bạn là chuyên gia thiết kế bài giảng số cho giáo viên THCS.
        Dựa trên giáo án sau (môn ${currentProject.subject}, ${currentProject.duration} phút):
        "${lessonText}"
        ${focus ? `Yêu cầu riêng của giáo viên: "${focus}".` : ''}

        Hãy GỢI Ý cho giáo viên hai phần, trả về HTML (KHÔNG dùng Markdown, KHÔNG <html>/<body>, dùng nháy đơn cho thuộc tính):

        <h3>🎬 KỊCH BẢN VIDEO BÀI GIẢNG</h3>
        - Chia video thành các phân đoạn (mở đầu/hook, giới thiệu, nội dung chính theo hoạt động, thực hành, tổng kết).
        - Với mỗi phân đoạn: thời lượng gợi ý, mục tiêu, LỜI THOẠI/lời dẫn gợi ý cho giáo viên, và hình ảnh/thao tác nên quay.
        - Dùng <table border='1' style='border-collapse:collapse;width:100%'> với các cột: Phân đoạn | Thời lượng | Lời dẫn gợi ý | Hình ảnh/Thao tác.

        <h3>📊 DÀN Ý SLIDE</h3>
        - Liệt kê từng slide nên có gì: tiêu đề slide, các ý chính (gạch đầu dòng), gợi ý hình ảnh/biểu đồ/hoạt động.
        - Dùng <ol> cho danh sách slide, mỗi slide là một <li> có tiêu đề in đậm và <ul> các ý.

        Chỉ trả về HTML của hai phần trên.`;

    try {
        let out = await geminiGenerate([{ text: prompt }]);
        // Bỏ rào ```html nếu model lỡ thêm.
        out = out.replace(/^```html\s*/i, '').replace(/^```\s*/i, '').replace(/\s*```$/i, '').trim();

        const safeScriptHtml = sanitizeGeneratedHtml(out);
        currentProject.videoScript = { html: safeScriptHtml, createdAt: Date.now() };
        if (currentProject.status === 'lesson_created' || currentProject.status === 'worksheet_created') {
            currentProject.status = 'script_created';
        }

        $('scriptContent').innerHTML = safeScriptHtml;
        $('scriptPreview').style.display = 'block';
        status.textContent = '✓ Đã tạo xong kịch bản video & dàn ý slide!';
        showToast('Tạo kịch bản thành công!');

        if (currentUser && currentProject.id) {
            try { await saveProject(); } catch (err) { console.error('Lưu kịch bản thất bại:', err); }
        }
    } catch (error) {
        console.error(error);
        status.textContent = 'Lỗi: ' + error.message;
        showToast('Lỗi khi tạo kịch bản: ' + error.message, 'error');
    } finally {
        restore();
    }
});

/* Sửa kịch bản tại chỗ. */
$('editScriptBtn')?.addEventListener('click', () => {
    const content = $('scriptContent');
    if (!content || !currentProject.videoScript) return;
    const editing = content.getAttribute('contenteditable') === 'true';
    content.setAttribute('contenteditable', editing ? 'false' : 'true');
    $('editScriptBtn').innerHTML = editing ? '<i class="ri-edit-line"></i>' : '<i class="ri-save-line"></i>';
    if (editing) {
        currentProject.videoScript.html = sanitizeGeneratedHtml(content.innerHTML);
        content.innerHTML = currentProject.videoScript.html;
        showToast('Đã lưu chỉnh sửa kịch bản');
    } else {
        content.focus();
        showToast('Chế độ chỉnh sửa');
    }
});

/* ============================================================
   XUẤT PDF / WORD
   ============================================================ */

/** Ghép giáo án + phiếu (nếu có) thành một khối HTML dùng chung cho PDF & Word. */
function buildExportHtml() {
    if (!currentProject.lessonPlan?.html) return null;
    let out = currentProject.lessonPlan.html;
    if (currentProject.worksheet) {
        out += `<div style="page-break-before:always;margin-top:30px">
            <h2 style="text-align:center;margin-bottom:20px">PHIẾU BÀI TẬP</h2>
            ${currentProject.worksheet.student}
            <h2 style="text-align:center;margin:20px 0;color:#ef4444">ĐÁP ÁN GIÁO VIÊN</h2>
            ${currentProject.worksheet.teacher}</div>`;
    }
    if (currentProject.videoScript) {
        out += `<div style="page-break-before:always;margin-top:30px">
            <h2 style="text-align:center;margin-bottom:20px">KỊCH BẢN VIDEO &amp; DÀN Ý SLIDE</h2>
            ${currentProject.videoScript.html}</div>`;
    }
    return out;
}

$('exportPdfBtn')?.addEventListener('click', () => {
    const body = buildExportHtml();
    if (!body) return showToast('Chưa có giáo án để xuất', 'error');
    if (!window.html2pdf) return showToast('Thư viện xuất PDF chưa được tải', 'error');

    const element = document.createElement('div');
    element.style.cssText = 'max-width:800px;margin:0 auto;padding:20px;font-family:"Times New Roman",serif';
    element.innerHTML = `<h1 style="text-align:center;text-transform:uppercase;margin-bottom:20px">${escapeHtml(currentProject.title)}</h1>
        <div style="line-height:1.8">${body}</div>`;

    window.html2pdf().set({
        margin: [15, 15, 15, 15],
        filename: `${currentProject.title || 'GiaoAn'}.pdf`,
        image: { type: 'jpeg', quality: 0.95 },
        html2canvas: { scale: 2, useCORS: true, width: 800 },
        jsPDF: { unit: 'mm', format: 'a4', orientation: 'portrait' },
        pagebreak: { mode: ['avoid-all', 'css', 'legacy'] }
    }).from(element).save();
    showToast('Đang xuất PDF...');
});

$('exportDocxBtn')?.addEventListener('click', () => {
    const body = buildExportHtml();
    if (!body) return showToast('Chưa có giáo án để xuất', 'error');

    const content = document.createElement('div');
    content.innerHTML = body;
    content.querySelectorAll('table').forEach((t) => {
        t.setAttribute('border', '1');
        t.style.cssText = 'border-collapse:collapse;width:100%;max-width:650px';
    });
    content.querySelectorAll('td, th').forEach((c) => { c.style.border = '1px solid black'; c.style.padding = '8px'; });

    const source = `<html xmlns:o='urn:schemas-microsoft-com:office:office' xmlns:w='urn:schemas-microsoft-com:office:word' xmlns='http://www.w3.org/TR/REC-html40'><head><meta charset='utf-8'><title>${escapeHtml(currentProject.title)}</title><style>body{font-family:'Times New Roman';font-size:13pt;max-width:700px;margin:0 auto}</style></head><body><h1 style="text-align:center">${escapeHtml(currentProject.title)}</h1>${content.innerHTML}</body></html>`;

    const link = document.createElement('a');
    link.href = 'data:application/vnd.ms-word;charset=utf-8,' + encodeURIComponent(source);
    link.download = `${currentProject.title || 'GiaoAn'}.doc`;
    link.click();
    showToast('Đang xuất Word...');
});

/* ============================================================
   LƯU / TẢI / XOÁ — chỉ collection lesson_projects
   ============================================================ */

$('saveLessonBtn')?.addEventListener('click', async () => {
    if (!currentUser) return showToast('Vui lòng đăng nhập để lưu!', 'error');
    if (!currentProject.title) return showToast('Chưa có nội dung để lưu!', 'error');

    const restore = setButtonLoading($('saveLessonBtn'), '<i class="ri-loader-4-line" style="animation:spin 1s linear infinite"></i> Đang lưu...');
    try {
        await saveProject();
        showToast('Đã lưu vào thư viện!');
    } catch (error) {
        console.error('Lỗi lưu:', error);
        showToast('Lỗi khi lưu: ' + error.message, 'error');
    } finally {
        restore();
    }
});

/**
 * Lưu dự án hiện tại. Tạo mới hoặc cập nhật tuỳ currentProject.id.
 * XP CHỈ cộng khi tạo doc mới -> mỗi dự án thưởng đúng một lần, không thể lặp lại
 * bằng cách bấm lưu nhiều lần (bản trước cộng +5 hai lần cho một lần lưu).
 */
async function saveProject() {
    if (!currentUser) throw new Error('Vui lòng đăng nhập để lưu dự án');
    if (!currentProject.title) throw new Error('Chưa có nội dung để lưu');

    const payload = {
        title: currentProject.title,
        grade: currentProject.grade,
        duration: currentProject.duration,
        subject: currentProject.subject,
        objectives: currentProject.objectives,
        materials: currentProject.materials,
        status: currentProject.status,
        currentStep: currentStep,
        lessonPlan: currentProject.lessonPlan,
        worksheet: currentProject.worksheet,
        videoScript: currentProject.videoScript,
        teacherNotes: currentProject.teacherNotes,
    };

    // Giáo án lưu qua BACKEND: rules đóng `lesson_projects` với client, và tác
    // giả được lấy từ token nên không ai lưu giáo án đứng tên người khác.
    if (currentProject.id) {
        await updateLessonProject(currentProject.id, currentProject.title, payload);
    } else {
        const created = await createLessonProject(currentProject.title, payload);
        currentProject.id = created.id;
    }

    loadProjectLibrary();
    return currentProject.id;
}

async function loadProjectLibrary() {
    if (!currentUser) return;
    const container = $('historyList');

    try {
        // Server đã lọc theo tác giả (uid trong token) — không truyền uid nữa.
        const projects = await fetchLessonProjects();

        allProjects = projects
            .map((p) => ({ id: p.id, title: p.title, ...(p.payload || {}), _updated: toMillis(p.updated_at) }))
            .sort((a, b) => (b._updated || 0) - (a._updated || 0));

        renderLibrary(allProjects);
    } catch (error) {
        console.error('Lỗi tải thư viện:', error);
        if (container) {
            container.innerHTML = html`
                <div class="empty-state">
                    <i class="ri-error-warning-line" style="font-size:3rem;color:#e74c3c"></i>
                    <p>Lỗi tải thư viện: ${error.message}</p>
                </div>`;
        }
    }
}

function renderLibrary(projects) {
    const container = $('historyList');
    if (!container) return;

    if (projects.length === 0) {
        container.innerHTML = `<p class="empty-state"><i class="ri-inbox-line"></i> Chưa có giáo án nào được lưu</p>`;
        return;
    }

    container.innerHTML = projects.map((p) => html`
        <div class="project-card" data-open="${p.id}">
            <div class="project-header">
                <h4>${p.title}</h4>
                <span class="project-status status-${p.status}">${statusLabel(p.status)}</span>
            </div>
            <div class="project-meta">
                <span><i class="ri-book-line"></i> ${p.subject}</span>
                <span><i class="ri-time-line"></i> ${p.duration} phút</span>
                <span><i class="ri-graduation-cap-line"></i> ${p.grade}</span>
            </div>
            <div class="project-progress">
                <div class="progress-bar"><div class="progress-fill" style="width:${statusPercent(p.status)}%"></div></div>
                <span class="progress-text">${statusLabel(p.status)}</span>
            </div>
            <div class="project-actions">
                <button data-open="${p.id}" class="btn-sm btn-primary"><i class="ri-play-line"></i> Tiếp tục</button>
                <button data-delete="${p.id}" class="btn-sm btn-danger"><i class="ri-delete-bin-line"></i></button>
            </div>
            <div class="project-footer">
                <small>Cập nhật: ${formatRelativeTime(p._updated)}</small>
            </div>
        </div>`).join('');
}

// Delegation cho các thẻ trong thư viện (thay cho onclick nhét id vào chuỗi).
$('historyList')?.addEventListener('click', (e) => {
    const del = e.target.closest('[data-delete]');
    if (del) { e.stopPropagation(); return void deleteProject(del.dataset.delete); }
    const open = e.target.closest('[data-open]');
    if (open) return void openProject(open.dataset.open);
});

async function openProject(projectId) {
    $('libraryModal')?.classList.remove('active');
    try {
        const project = await fetchLessonProject(projectId);
        const data = project.payload || {};

        currentProject = {
            ...emptyProject(),
            id: project.id,
            title: project.title || data.title || '',
            grade: data.grade || 'THCS',
            duration: data.duration || 45,
            subject: data.subject || '',
            objectives: data.objectives || '',
            materials: data.materials || '',
            status: data.status || 'draft',
            currentStep: data.currentStep || 1,
            lessonPlan: data.lessonPlan || null,
            worksheet: data.worksheet || null,
            videoScript: data.videoScript || null,
            teacherNotes: data.teacherNotes || '',
            authorId: data.authorId,
            authorName: data.authorName
        };

        restoreProjectUI();
        showToast('Đã tải dự án: ' + currentProject.title);
    } catch (error) {
        console.error('Lỗi mở dự án:', error);
        showToast('Lỗi: ' + error.message, 'error');
    }
}

/** Đổ currentProject trở lại giao diện sau khi mở từ thư viện. */
function restoreProjectUI() {
    if ($('projectName')) $('projectName').value = currentProject.title;
    $('grade').value = currentProject.grade;
    $('duration').value = currentProject.duration;
    $('subject').value = currentProject.subject;
    $('objectives').value = currentProject.objectives;
    $('materials').value = currentProject.materials;
    // Khôi phục đúng luồng của dự án: mở lại một giáo án Lập trình thì sidebar và
    // nhãn bước phải ở dạng 2 bước ngay, không đợi người dùng đổi lại ô Môn học.
    applyCodingFlow(currentProject.subject === 'Lập trình');

    if (currentProject.lessonPlan?.html) {
        currentProject.lessonPlan.html = sanitizeGeneratedHtml(currentProject.lessonPlan.html);
        $('lessonContent').innerHTML = currentProject.lessonPlan.html;
        $('lessonTitle').textContent = currentProject.title;
        $('lessonPreview').style.display = 'block';
        $('completionActions').style.display = 'block';
        if ($('saveLessonBtn')) $('saveLessonBtn').style.display = 'inline-flex';
    }

    if (currentProject.worksheet?.student) {
        renderWorksheet(currentProject.worksheet);
        $('worksheetPreview').style.display = 'block';
        if ($('wsType')) $('wsType').value = currentProject.worksheet.type || 'individual';
        if ($('wsFocus')) $('wsFocus').value = currentProject.worksheet.focus || '';
    }

    if (currentProject.videoScript?.html) {
        currentProject.videoScript.html = sanitizeGeneratedHtml(currentProject.videoScript.html);
        $('scriptContent').innerHTML = currentProject.videoScript.html;
        $('scriptPreview').style.display = 'block';
    }

    // Bước lưu có thể là 4/6; showStep đã chịu được nên không còn crash.
    showStep(Math.min(currentProject.currentStep || 1, 3));
}

async function deleteProject(projectId) {
    if (!(await dialog.danger('Bạn có chắc muốn xóa dự án này? Hành động này không thể hoàn tác.'))) return;
    try {
        await deleteLessonProject(projectId);
        showToast('Đã xóa dự án');
        if (currentProject.id === projectId) window.resetWorkflow();
        loadProjectLibrary();
    } catch (error) {
        console.error('Lỗi xóa dự án:', error);
        showToast('Lỗi: ' + error.message, 'error');
    }
}

/* ---------- Thư viện: modal & tìm kiếm ---------- */

$('openLibraryBtn')?.addEventListener('click', () => $('libraryModal').classList.add('active'));
$('closeLibraryBtn')?.addEventListener('click', () => $('libraryModal').classList.remove('active'));
$('libraryModal')?.addEventListener('click', (e) => {
    if (e.target === $('libraryModal')) $('libraryModal').classList.remove('active');
});

$('searchLessons')?.addEventListener('input', (e) => {
    const term = e.target.value.toLowerCase().trim();
    if (!term) return renderLibrary(allProjects);
    renderLibrary(allProjects.filter((p) =>
        [p.title, p.subject, p.grade].some((v) => (v || '').toLowerCase().includes(term))
    ));
});

/* ============================================================
   TIỆN ÍCH
   ============================================================ */

function showToast(message, type = 'success') {
    const toast = $('toast');
    if (!toast) return;
    $('toastMessage').textContent = message;
    toast.className = 'toast show';
    toast.style.background = type === 'error' ? '#ef4444' : '#0f172a';
    setTimeout(() => toast.classList.remove('show'), 3000);
}

// Keyframe spin cho các icon loading (dùng trong innerHTML nút).
const spinStyle = document.createElement('style');
spinStyle.textContent = '@keyframes spin{from{transform:rotate(0)}to{transform:rotate(360deg)}}';
document.head.appendChild(spinStyle);

/* ============================================================
   KHỞI TẠO
   ============================================================ */

showStep(1);
console.log('ReSTEM AI Lesson Planner (module) đã sẵn sàng');
