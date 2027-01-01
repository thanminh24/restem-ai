/* =========================================
   ReSTEM AI — Khóa học (điều phối)
   =========================================
   Bắt buộc đăng nhập. Luồng: chọn khóa -> TỔNG QUAN khóa (vòng tiến độ, thẻ
   "bài tiếp theo" giải thích được, danh sách bài). Bài kiểm tra đầu vào là TÙY
   CHỌN: em có thể làm ngay để hệ thống phân mức Bloom, hoặc học từ bài đầu rồi
   làm sau. Học/hoàn thành bài -> ghi tiến độ -> engine đề xuất lại (bổ trợ khi
   yếu, mở nâng cao khi giỏi). Bài STEM pha Khám phá mở công cụ detect.

   Mọi tính toán ở shared/course-engine + shared/recommendation (thuần); file này
   chỉ lo render + điều hướng. Điểm/tiến độ/đề bài đều do BACKEND giữ — client
   không bao giờ tự chấm và không bao giờ bịa ra một con số.
   ========================================= */

import { guardPage } from '../shared/session.js';
import { COURSE_LIST, getCourse } from '../shared/curriculum/index.js';
import {
    loadCourseState, getRecommendation, savePlacement, saveProgress, gradeNodeQuiz,
    loadNodeQuiz, loadPlacementPaper, LADDER_LABELS
} from '../shared/course-engine/index.js';
import { LEVEL_LABELS, levelRank } from '../shared/recommendation.js';
import { $, html, raw, escapeHtml } from '../shared/dom.js';
import { dialog } from '../shared/dialog.js';

const VIEWS = ['pickerView', 'placementView', 'dashboardView', 'lessonView'];
const showView = (id) => VIEWS.forEach((v) => $(v).classList.toggle('hidden', v !== id));

let uid = null;
let course = null;               // khóa đang mở
let state = { placement: null, progressList: [] };
let placementAnswers = {};       // { questionId: optionIndex | 'khong_biet' }
let placementPaper = null;       // đề placement từ backend
let placementGrade = 6;          // khối lớp (6–9) — backend bắt buộc, đề khác nhau theo khối

/* ---------- Khởi động (bắt buộc đăng nhập) ---------- */
guardPage({ loginPath: '../login.html', homePath: '../index.html' }).then(async ({ user }) => {
    uid = user.uid;
    const params = new URLSearchParams(location.search);
    const courseId = params.get('courseId');
    const resumed = params.get('resumed');   // quay lại từ detect (pha Khám phá)

    if (courseId && getCourse(courseId)) {
        await openCourse(courseId, { resumedNode: resumed });
    } else {
        await renderPicker();
    }
});

/* ---------- Chọn khóa (2 thẻ TO, bấm cả thẻ) ---------- */
async function renderPicker() {
    showView('pickerView');
    const grid = $('courseGrid');
    grid.innerHTML = html`${COURSE_LIST.map((c) => raw(`
        <button class="pick-card ${c.color === 'blue' ? 'blue' : 'green'}" data-course="${escapeHtml(c.id)}">
            <div class="pick-ic"><i class="${escapeHtml(c.icon)}"></i></div>
            <div class="pick-body">
                <h3>${escapeHtml(c.title)}</h3>
                <p>${escapeHtml(c.desc)}</p>
                <div class="pick-status" data-status="${escapeHtml(c.id)}">Đang kiểm tra...</div>
            </div>
            <div class="pick-go"><i class="ri-arrow-right-line"></i></div>
        </button>`))}`;

    grid.querySelectorAll('.pick-card').forEach((card) => {
        card.addEventListener('click', () => {
            // Mở khóa gọi backend -> có thể hỏng. Nói cho em biết thay vì đứng im.
            openCourse(card.getAttribute('data-course')).catch((e) => {
                console.error(e);
                dialog.error(e?.message || 'Chưa mở được khóa học — em thử lại nhé.');
            });
        });
    });

    // Hiển thị trạng thái đã học / chưa cho từng khóa.
    for (const c of COURSE_LIST) {
        try {
            const st = await loadCourseState(uid, getCourse(c.id));
            const el = grid.querySelector(`[data-status="${CSS.escape(c.id)}"]`);
            if (!el) continue;
            if (!st.placement) el.innerHTML = '<i class="ri-sparkling-2-line"></i> Khóa mới — bắt đầu ngay!';
            else {
                const done = st.progressList.filter((p) => p.status === 'completed').length;
                el.innerHTML = `<i class="ri-checkbox-circle-line"></i> Mức: <b>${escapeHtml(LEVEL_LABELS[st.placement.levelProfile?.overall] || '—')}</b> · đã học ${done} bài`;
            }
        } catch (err) {
            const el = grid.querySelector(`[data-status="${CSS.escape(c.id)}"]`);
            if (el) {
                el.innerHTML = `<i class="ri-error-warning-line"></i> ${escapeHtml(err?.message || 'Chưa tải được trạng thái')}`;
            }
        }
    }
}

/* ---------- Mở một khóa -> luôn vào TỔNG QUAN (không ép làm bài kiểm tra) ---------- */
async function openCourse(courseId, opts = {}) {
    course = getCourse(courseId);
    if (!course) return renderPicker();
    state = await loadCourseState(uid, course);
    renderOverview();

    if (opts.resumedNode) {
        // Detect quay về: nếu phần Khám phá KHÔNG lưu được thì phải nói rõ,
        // không được biến một lần ghi hỏng thành lời khen.
        const failed = new URLSearchParams(location.search).get('saveFailed') === '1';
        if (failed) dialog.error('Phần Khám phá chưa lưu được lên hệ thống — em thử lại giúp cô nhé.');
        else toast('Đã ghi nhận phần Khám phá của em! 🎉');
    }
}

/* ---------- Bài kiểm tra đầu vào (đề + chấm đều từ backend) ---------- */
async function renderPlacement() {
    showView('placementView');
    $('placementTitle').textContent = `Kiểm tra đầu vào · ${course.title}`;
    placementAnswers = {};
    $('placementProgress').style.width = '0%';
    $('placementQuestions').innerHTML = html`<p class="sub">Đang tải đề...</p>`;

    try {
        placementPaper = await loadPlacementPaper(placementGrade);
    } catch (e) {
        console.error(e);
        $('placementQuestions').innerHTML = html`<p class="sub">${e?.message || 'Chưa tải được đề kiểm tra.'}</p>`;
        return;
    }

    const qs = placementPaper.questions;

    // Đề rỗng hoặc thiếu prompt_vi/options_vi thì DỪNG, không render tiếp.
    //
    // Trước đây chỗ render đọc nhầm tên field (`cau_hoi`/`lua_chon` — backend
    // không bao giờ gửi), nên mỗi câu ra một dòng "Câu N." trống kèm đúng một
    // lựa chọn "Em chưa học phần này". Bài test vẫn nộp được và backend vẫn
    // chấm (mọi câu = không biết → luôn xếp "Nhận biết"), nên hỏng mà không ai
    // thấy hỏng. Kiểm ở đây để lần sau lệch contract là báo ngay.
    const broken = qs.filter((q) => !q.prompt_vi || !(q.options_vi || []).length);
    if (!qs.length || broken.length) {
        console.error('[placement] Đề không hợp lệ:', { total: qs.length, broken });
        $('placementQuestions').innerHTML = html`<p class="sub">Đề kiểm tra đang lỗi dữ liệu — em báo thầy cô giúp nhé.</p>`;
        return;
    }

    $('placementQuestions').innerHTML = html`
        <div class="lesson-sec">
            <label>Em đang học lớp:
                <select id="placementGrade">
                    ${raw([6, 7, 8, 9].map((g) => `<option value="${g}"${g === placementGrade ? ' selected' : ''}>Lớp ${g}</option>`).join(''))}
                </select>
            </label>
            ${raw(placementPaper.introVi ? `<p class="sub">${escapeHtml(placementPaper.introVi)}</p>` : '')}
        </div>
        ${qs.map((q, i) => raw(`
        <div class="quiz-q" data-qid="${escapeHtml(q.id)}">
            <div class="q-text">Câu ${i + 1}. ${escapeHtml(q.prompt_vi || '')}</div>
            ${(q.options_vi || []).map((opt, oi) => `
                <label class="quiz-opt">
                    <input type="radio" name="pq_${escapeHtml(q.id)}" value="${oi}"> ${escapeHtml(opt)}
                </label>`).join('')}
            <label class="quiz-opt">
                <input type="radio" name="pq_${escapeHtml(q.id)}" value="khong_biet"> ${escapeHtml(placementPaper.khongBietVi)}
            </label>
        </div>`))}`;

    $('placementGrade').addEventListener('change', (e) => {
        placementGrade = Number(e.target.value);
        renderPlacement();   // đề phụ thuộc khối lớp -> tải lại
    });

    $('placementQuestions').querySelectorAll('input[type=radio]').forEach((inp) => {
        inp.addEventListener('change', (e) => {
            const qid = e.target.name.replace(/^pq_/, '');
            placementAnswers[qid] = e.target.value === 'khong_biet' ? 'khong_biet' : Number(e.target.value);
            const pct = Math.round((Object.keys(placementAnswers).length / qs.length) * 100);
            $('placementProgress').style.width = pct + '%';
        });
    });
}

$('placementSubmit').addEventListener('click', async () => {
    const total = placementPaper?.questions.length || 0;
    if (!total || Object.keys(placementAnswers).length < total) {
        return dialog.warning(`Em còn ${total - Object.keys(placementAnswers).length} câu chưa trả lời.`, 'Chưa xong');
    }
    const btn = $('placementSubmit');
    btn.disabled = true; btn.textContent = 'Đang chấm...';
    try {
        const answers = Object.entries(placementAnswers).map(([qid, val]) => (
            val === 'khong_biet'
                ? { question_id: qid, khong_biet: true }
                : { question_id: qid, answer_index: val }
        ));
        state.placement = await savePlacement(uid, course, { grade: placementGrade, answers });
        state = await loadCourseState(uid, course);
        renderOverview();
        toast('Đã tạo lộ trình riêng cho em! 🎯');
    } catch (e) {
        console.error(e);
        dialog.error(e?.message || 'Không lưu được kết quả. Vui lòng thử lại.');
    } finally {
        btn.disabled = false; btn.textContent = 'Nộp bài & xem lộ trình';
    }
});

$('placementBack').addEventListener('click', () => (course ? renderOverview() : renderPicker()));
$('dashboardBack').addEventListener('click', renderPicker);

/* ---------- Lộ trình / bảng điều khiển ---------- */
function progressMap() {
    const m = {};
    for (const p of state.progressList) m[p.nodeId] = p;
    return m;
}

function renderOverview() {
    showView('dashboardView');
    $('dashboardTitle').textContent = course.title;
    $('dashboardSubtitle').textContent = course.subtitle || '';

    const lp = state.placement?.levelProfile;
    const overall = lp?.overall || 'chua_dat';

    // Đề xuất bài tiếp theo (đã cá nhân hóa).
    // Backend tự ghi log đề xuất khi phục vụ /reco — client không ghi nữa.
    const { rec: localRec, view } = getRecommendation(course, state);
    const serverNext = state.today?.next;
    const serverNode = serverNext?.lesson_id
        ? view.nodes.find((node) => node.id === serverNext.lesson_id)
        : null;
    const rec = serverNode ? {
        type: localRec.type === 'completed' ? 'advance' : localRec.type,
        node: serverNode,
        confidence: 1,
        reasons: [serverNext.reason_vi].filter(Boolean),
        serverDriven: true,
    } : localRec;

    const pm = progressMap();
    const currentId = rec.node?.id;

    // Danh sách bài hiển thị (bỏ bài bổ trợ, trừ khi nó đang được đề xuất).
    const nodes = view.nodes
        .filter((n) => n.kind !== 'remedial' || n.id === currentId)
        .sort((a, b) => a.order - b.order);

    const mainNodes = nodes.filter((n) => n.kind !== 'remedial');
    const doneNodes = mainNodes.filter((n) => pm[n.id]?.status === 'completed');
    const total = mainNodes.length || 1;
    const doneCount = doneNodes.length;
    const pct = Math.round((doneCount / total) * 100);
    // Chỉ cộng sao cho bài CÓ điểm thật từ backend. Bài không quiz thì lastScore
    // là null — không quy ra sao, vì đó sẽ là bịa điểm.
    const starTotal = doneNodes.reduce((s, n) => s + (starsFor(pm[n.id]?.lastScore) || 0), 0);

    renderLearnerStatus();
    renderJourneyHero({ overall, lp, pct, doneCount, total, starTotal });
    renderPlacementBanner();
    renderNextStep(rec);
    renderSyllabus(nodes, pm, currentId);
}

const BADGE_META = {
    ve_doi_hinh: { icon: '🛡️', name: 'Về đội hình' },
    khong_bo_cuoc: { icon: '💪', name: 'Không bỏ cuộc' },
    chuoi_7_ngay: { icon: '🔥', name: 'Chuỗi 7 ngày' },
};

/** Hiện dữ liệu gamification và đề xuất hiện tại do /learn/today trả về. */
function renderLearnerStatus() {
    const today = state.today;
    if (!today) {
        $('learnerStatus').innerHTML = html`<div class="learner-status unavailable">
            <i class="ri-cloud-off-line"></i>
            <span>Chưa tải được XP và gợi ý cá nhân hóa. Lộ trình cơ bản vẫn dùng được.</span>
        </div>`;
        return;
    }

    const next = today.next || {};
    const badges = Array.isArray(today.badges) ? today.badges : [];
    const badgeMarkup = badges.length
        ? badges.map((id) => {
            const meta = BADGE_META[id] || { icon: '🏅', name: id };
            return `<span class="earned-badge" title="${escapeHtml(meta.name)}">${meta.icon} ${escapeHtml(meta.name)}</span>`;
        }).join('')
        : '<span class="no-badge">Chưa có huy hiệu — hoàn thành bài và giữ chuỗi để mở khóa.</span>';
    const recommendationTitle = next.title_vi || next.content_id || 'Hệ thống đang chờ thêm dữ liệu';
    // Show only learner-facing labels (e.g. "chuẩn"). Never surface internal
    // rule ids like R11_du_lieu_thieu_fallback — those confuse students and look
    // like the page is broken.
    const friendlyVariant = ({
        chuan: 'Chuẩn',
        cung_co: 'Củng cố',
        thu_thach: 'Thử thách',
        nhan_biet: 'Nhận biết',
        thong_hieu: 'Thông hiểu',
        van_dung: 'Vận dụng',
        van_dung_cao: 'Vận dụng cao',
    })[next.variant] || null;

    $('learnerStatus').innerHTML = html`
        <div class="learner-stats" aria-label="Thành tích học tập">
            <div class="learner-stat"><i class="ri-flashlight-fill"></i><span><b>${raw(String(today.xp_total || 0))}</b> XP</span></div>
            <div class="learner-stat"><i class="ri-bar-chart-grouped-fill"></i><span>Cấp <b>${raw(String(today.level || 1))}</b></span></div>
            <div class="learner-stat"><i class="ri-fire-fill"></i><span>Chuỗi <b>${raw(String(today.streak_days || 0))}</b> ngày</span></div>
            <div class="learner-stat"><i class="ri-checkbox-circle-fill"></i><span>Hôm nay <b>${raw(String(today.progress_today?.units || 0))}</b> bài</span></div>
        </div>
        <section class="server-recommendation" aria-labelledby="currentRecommendationTitle">
            <div class="server-reco-icon"><i class="ri-sparkling-2-fill"></i></div>
            <div class="server-reco-body">
                <span class="server-reco-kicker">Gợi ý hiện tại từ máy cá nhân hóa</span>
                <h2 id="currentRecommendationTitle">${recommendationTitle}</h2>
                ${raw(friendlyVariant ? `<div class="server-reco-meta">${escapeHtml(friendlyVariant)}</div>` : '')}
                ${raw(next.reason_vi ? `<p>${escapeHtml(next.reason_vi)}</p>` : '')}
                ${raw(next.content_gap ? '<div class="content-gap-note"><i class="ri-information-line"></i> Chưa có đúng biến thể cần thiết; hệ thống đang dùng nội dung gần nhất.</div>' : '')}
            </div>
        </section>
        <div class="learner-badges"><span class="badge-heading">Huy hiệu</span>${raw(badgeMarkup)}</div>`;
}

/* ----- Bảng "hành trình": vòng tiến độ + mức + sao ----- */
function renderJourneyHero({ overall, lp, pct, doneCount, total, starTotal }) {
    const msg = pct >= 100 ? 'Em đã chinh phục toàn bộ lộ trình! 🎉'
        : pct >= 60 ? 'Sắp tới đích rồi, cố lên nhé! 🔥'
            : pct >= 20 ? 'Khởi đầu tốt lắm, tiếp tục nào! 💪'
                : 'Cùng bắt đầu hành trình của em nhé! 🚀';

    // Backend chấm placement theo bộ kỹ năng RIÊNG của nó, không trùng id kỹ năng
    // của giáo trình frontend, nên perSkillLevel thường rỗng. Khi rỗng thì hiện
    // lời nhận xét messageVi của server thay vì ghép nhãn bừa cho từng kỹ năng.
    const skillChips = (course.skills || []).map((s) => {
        const lvl = lp?.perSkillLevel?.[s.id];
        if (!lvl) return '';
        return `<span class="jh-skill"><span class="dot" style="background:${levelColor(lvl)}"></span>${escapeHtml(s.name)}: <b>${escapeHtml(LEVEL_LABELS[lvl] || 'Chưa đạt')}</b></span>`;
    }).join('');
    const note = !skillChips && state.placement?.messageVi
        ? `<span class="jh-skill"><i class="ri-chat-quote-line"></i> ${escapeHtml(state.placement.messageVi)}</span>`
        : '';

    $('journeyHero').innerHTML = html`
        <div class="journey-hero">
            <div class="jh-ring" style="${raw(`--pct:${pct}`)}">
                <div class="jh-ring-inner"><span class="jh-pct">${pct}%</span><span class="jh-sub">hoàn thành</span></div>
            </div>
            <div class="jh-body">
                <div class="jh-top">
                    <span class="level-badge lv-${raw(overall)}"><i class="ri-medal-line"></i> ${LEVEL_LABELS[overall]}</span>
                    <span class="jh-chip"><i class="ri-book-open-line"></i> ${raw(String(doneCount))}/${raw(String(total))} bài</span>
                    ${raw(starTotal ? `<span class="jh-chip star"><i class="ri-star-fill"></i> ${starTotal} sao</span>` : '')}
                </div>
                <p class="jh-msg">${msg}</p>
                <div class="jh-skills">${raw(skillChips || note)}</div>
            </div>
        </div>`;
}

/* ----- Thẻ "bài tiếp theo" — thân thiện, giải thích được ----- */
function renderNextStep(rec) {
    const adaptiveReason = rec.serverDriven
        ? (state.today?.next?.reason_vi || state.today?.assistant_line?.text_vi || '')
        : '';
    if (rec.type === 'completed' || !rec.node) {
        $('nextCard').innerHTML = html`<div class="next-card completed">
            <div class="next-head"><span class="next-tag completed">🎉 Hoàn thành</span></div>
            <div class="next-emoji">🏆</div>
            <h3>Chúc mừng! Em đã hoàn thành khóa học</h3>
            <ul class="reasons">${raw((rec.reasons || []).map((r) => `<li><i class="ri-check-line"></i>${escapeHtml(r)}</li>`).join(''))}</ul>
        </div>`;
        return;
    }
    const n = rec.node;
    const m = nextMeta(rec.type);
    $('nextCard').innerHTML = html`<div class="next-card ${raw(m.cls)}">
        <div class="next-head">
            <span class="next-tag ${raw(m.cls)}">${m.emoji} ${rec.serverDriven ? 'Bài nên học ngay' : m.tag}</span>
            <span class="next-hint">${m.hint}</span>
        </div>
        <h3>${n.title}</h3>
        <ul class="reasons">${raw([
            ...(adaptiveReason ? [adaptiveReason] : []),
            ...(rec.reasons || []),
        ].map((r) => `<li><i class="ri-lightbulb-flash-line"></i>${escapeHtml(r)}</li>`).join(''))}</ul>
        <div class="next-foot">
            <span class="confidence"><i class="ri-shield-check-line"></i> Độ phù hợp: ${Math.round((rec.confidence || 0) * 100)}%</span>
            <button class="btn btn-primary" id="startNextBtn"><i class="ri-play-circle-fill"></i> Học bài này</button>
        </div>
    </div>`;
    $('startNextBtn').addEventListener('click', () => openLesson(n));
}

function nextMeta(type) {
    switch (type) {
        case 'remedial': return { cls: 'remedial', emoji: '🌱', tag: 'Bài bổ trợ', hint: 'Cùng ôn lại cho thật vững — không sao đâu!' };
        case 'project': return { cls: 'project', emoji: '🚀', tag: 'Dự án', hint: 'Vận dụng những gì đã học vào sản phẩm thật!' };
        case 'continue': return { cls: '', emoji: '📘', tag: 'Tiếp tục', hint: 'Học tiếp bài đang dở của em.' };
        default: return { cls: 'advance', emoji: '✨', tag: 'Bài tiếp theo', hint: 'Em đã sẵn sàng cho bài mới!' };
    }
}

/* ----- Bài kiểm tra đầu vào là TÙY CHỌN: mời làm, hoặc cho làm lại ----- */
function renderPlacementBanner() {
    const el = $('placementBanner');
    if (!el) return;
    if (state.placement) {
        el.innerHTML = `<button class="btn btn-ghost btn-sm" id="retakeBtn"><i class="ri-refresh-line"></i> Làm lại bài kiểm tra đầu vào</button>`;
        $('retakeBtn').addEventListener('click', async () => {
            if (await dialog.confirm('Làm lại bài kiểm tra sẽ tạo lại lộ trình cho em. Tiếp tục?', 'Làm lại')) renderPlacement();
        });
    } else {
        el.innerHTML = `
            <div class="place-banner">
                <div class="pb-ic">🎯</div>
                <div class="pb-body">
                    <h4>Làm bài kiểm tra nhanh để học đúng sức</h4>
                    <p>Trả lời vài câu, hệ thống sẽ biết em đang ở mức nào và gợi ý bài phù hợp. Không bắt buộc — em vẫn có thể học từ bài đầu.</p>
                </div>
                <button class="btn btn-primary" id="startPlacementBtn"><i class="ri-play-circle-fill"></i> Làm ngay</button>
            </div>`;
        $('startPlacementBtn').addEventListener('click', renderPlacement);
    }
}

/* ----- Danh sách bài học (đẹp, to, dễ nhìn cho học sinh nhỏ) ----- */
const PHASE_LABEL = { engage: 'Gắn kết', explore: 'Khám phá', explain: 'Giải thích', elaborate: 'Vận dụng', evaluate: 'Đánh giá' };
const PHASE_ICON = { engage: 'ri-lightbulb-flash-line', explore: 'ri-search-eye-line', explain: 'ri-book-open-line', elaborate: 'ri-tools-line', evaluate: 'ri-award-line' };
const PHASE_ORDER = ['engage', 'explore', 'explain', 'elaborate', 'evaluate'];
const LEVEL_ORDER = ['nhan_biet', 'thong_hieu', 'van_dung', 'van_dung_cao'];

const nodeOpen = (n, pm, currentId) => pm[n.id]?.status === 'completed' || n.id === currentId || prereqsDone(n, pm);

function renderSyllabus(nodes, pm, currentId) {
    const box = $('syllabus');
    box.innerHTML = course.kind === '5e'
        ? syllabusStem(nodes, pm, currentId)
        : syllabusPython(nodes, pm, currentId);

    box.querySelectorAll('[data-node]').forEach((el) => {
        el.addEventListener('click', () => {
            if (el.getAttribute('data-open') !== '1') return toast('Hãy hoàn thành các bước trước đã nhé! 🔒');
            const node = nodes.find((n) => n.id === el.getAttribute('data-node'));
            if (node) openLesson(node);
        });
    });
}

/* Thẻ một bài học (dùng cho khóa tuyến tính theo Bloom). */
function sylCard(n, pm, currentId) {
    const st = pm[n.id];
    const done = st?.status === 'completed';
    const isCurrent = n.id === currentId;
    const open = nodeOpen(n, pm, currentId);
    const stateCls = done ? 'done' : isCurrent ? 'current' : open ? 'open' : 'locked';
    const icon = done ? 'ri-check-line'
        : n.widget === 'detect' ? 'ri-camera-lens-line'
            : n.kind === 'project' ? 'ri-rocket-2-line'
                : 'ri-book-2-line';
    const end = done ? '<i class="ri-checkbox-circle-fill c-done"></i>'
        : open ? '<i class="ri-arrow-right-s-line c-go"></i>'
            : '<i class="ri-lock-2-line c-lock"></i>';
    const badges = [
        n.kind === 'project' ? '<span class="b-proj">Dự án</span>' : '',
        n.widget === 'detect' ? '<span class="b-make"><i class="ri-camera-line"></i> Làm sản phẩm</span>' : ''
    ].join('');
    return `<button class="syl-card ${stateCls} ${escapeHtml(n.kind)}" data-node="${escapeHtml(n.id)}" data-open="${open ? '1' : '0'}">
        <span class="syl-ic"><i class="${icon}"></i></span>
        <span class="syl-info">
            <span class="syl-title">${escapeHtml(n.title)} ${isCurrent ? '<span class="here-mini">đang học</span>' : ''}</span>
            <span class="syl-meta"><i class="ri-time-line"></i> ${n.estMinutes || 20}' ${badges}</span>
            ${done ? starRow(st?.lastScore) : ''}
        </span>
        <span class="syl-end">${end}</span>
    </button>`;
}

function syllabusPython(nodes, pm, currentId) {
    const mains = nodes.filter((n) => n.kind !== 'remedial');
    let out = `<div class="syl-head"><h2><i class="ri-book-mark-line"></i> Các bài học</h2>
        <p class="sub">Chạm vào một bài để học. Bài có 🔒 sẽ mở khi em hoàn thành bài trước.</p></div>`;
    for (const lvl of LEVEL_ORDER) {
        const group = mains.filter((n) => n.bloom === lvl);
        if (!group.length) continue;
        out += `<div class="syl-level"><span class="lvl-tag" style="background:${levelColor(lvl)}">${escapeHtml(LEVEL_LABELS[lvl] || '')}</span></div>`;
        out += `<div class="syl-grid">${group.map((n) => sylCard(n, pm, currentId)).join('')}</div>`;
    }
    // Bài bổ trợ đang được đề xuất nằm ngoài các nhóm bloom ở trên -> vẫn phải hiện.
    const extra = nodes.filter((n) => n.kind === 'remedial');
    if (extra.length) {
        out += `<div class="syl-level"><span class="lvl-tag" style="background:${levelColor('nhan_biet')}">Bổ trợ cho em</span></div>`;
        out += `<div class="syl-grid">${extra.map((n) => sylCard(n, pm, currentId)).join('')}</div>`;
    }
    return out;
}

function syllabusStem(nodes, pm, currentId) {
    const mains = nodes.filter((n) => n.kind !== 'remedial');
    const byUnit = {}; const units = [];
    for (const n of mains) {
        const u = n.unitId || 'u';
        // Giáo trình có thể không kèm unitTitle -> đánh số chủ đề thay vì bỏ trống.
        if (!byUnit[u]) { byUnit[u] = { id: u, title: n.unitTitle || '', order: n.order, nodes: [] }; units.push(byUnit[u]); }
        byUnit[u].nodes.push(n);
        byUnit[u].order = Math.min(byUnit[u].order, n.order);
    }
    units.sort((a, b) => a.order - b.order);

    let out = `<div class="syl-head"><h2><i class="ri-flask-line"></i> Các chủ đề STEM (mô hình 5E)</h2>
        <p class="sub">Mỗi chủ đề đi qua 5 bước 5E. Bước <b>Khám phá</b> 📷 dùng công cụ nhận diện để em làm sản phẩm thật.</p></div>`;

    units.forEach((u, ui) => {
        const doneCount = u.nodes.filter((n) => pm[n.id]?.status === 'completed').length;
        let chips = '';
        PHASE_ORDER.forEach((phase, pi) => {
            const n = u.nodes.find((x) => x.phase === phase);
            if (!n) return;
            const st = pm[n.id];
            const done = st?.status === 'completed';
            const isCurrent = n.id === currentId;
            const open = nodeOpen(n, pm, currentId);
            const cls = done ? 'done' : isCurrent ? 'current' : open ? 'open' : 'locked';
            const pic = done ? 'ri-check-line' : (n.widget === 'detect' ? 'ri-camera-lens-line' : PHASE_ICON[phase]);
            chips += (pi > 0 ? '<span class="step-line"></span>' : '')
                + `<button class="phase-chip ${cls}" data-node="${escapeHtml(n.id)}" data-open="${open ? '1' : '0'}" title="${escapeHtml(n.title)}">
                        <span class="phase-ic"><i class="${pic}"></i></span>
                        <span class="phase-lb">${PHASE_LABEL[phase]}${n.widget === 'detect' ? ' 📷' : ''}</span>
                   </button>`;
        });
        out += `<div class="unit-card">
            <div class="unit-head">
                <span class="unit-no">${ui + 1}</span>
                <div><h3>${escapeHtml(u.title || `Chủ đề ${ui + 1}`)}</h3><span class="unit-prog">${doneCount}/${u.nodes.length} bước 5E</span></div>
            </div>
            <div class="stepper">${chips}</div>
        </div>`;
    });

    // Bài bổ trợ đang được đề xuất: hiện riêng để em bấm được.
    const extra = nodes.filter((n) => n.kind === 'remedial');
    if (extra.length) out += `<div class="syl-grid">${extra.map((n) => sylCard(n, pm, currentId)).join('')}</div>`;
    return out;
}

/**
 * Số sao theo điểm THẬT của bài (0..1, do backend chấm).
 * Bài không có quiz -> lastScore null -> KHÔNG có sao. Trước đây chỗ này coi
 * "không điểm" là 1 sao, tức là tự khai một mức thành tích chưa từng được chấm.
 */
function starsFor(score) {
    if (typeof score !== 'number') return 0;
    if (score >= 0.9) return 3;
    if (score >= 0.7) return 2;
    return 1;
}
function starRow(score) {
    const n = starsFor(score);
    if (!n) return '';
    let s = '';
    for (let i = 1; i <= 3; i++) s += `<i class="ri-star-${i <= n ? 'fill' : 'line'}"></i>`;
    return `<div class="road-stars">${s}</div>`;
}

function prereqsDone(node, pm) {
    return (node.prerequisites || []).every((pid) => pm[pid]?.status === 'completed');
}

/* ---------- Chi tiết bài học ---------- */
let currentNode = null;
let currentQuiz = null;   // đề quiz đang mở, lấy từ backend

function openLesson(node) {
    currentNode = node;
    showView('lessonView');
    window.scrollTo({ top: 0, behavior: 'smooth' });

    // Bài STEM pha Khám phá -> mở công cụ detect làm sản phẩm thật.
    if (node.widget === 'detect') {
        $('lessonBody').innerHTML = html`
            <div class="panel">
                <span class="level-badge lv-${raw(node.bloom)}">${LEVEL_LABELS[node.bloom] || ''}</span>
                <h2 style="margin-top:10px">${node.title}</h2>
                <p class="sub">${node.objective}</p>
                ${raw(node.theory ? `<div class="lesson-sec"><p>${escapeHtml(node.theory)}</p></div>` : '')}
                <div class="explore-box">
                    <i class="ri-camera-lens-line"></i>
                    <p>${escapeHtml(node.activity || 'Mở công cụ Khám phá để nhận diện vật liệu và làm sản phẩm.')}</p>
                    <button class="btn btn-primary" id="launchDetectBtn"><i class="ri-external-link-line"></i> Mở công cụ Khám phá</button>
                </div>
            </div>`;
        $('launchDetectBtn').addEventListener('click', () => launchDetect(node));
        return;
    }

    const ex = node.example;
    $('lessonBody').innerHTML = html`
        <div class="panel">
            <span class="level-badge lv-${raw(node.bloom)}">${LEVEL_LABELS[node.bloom] || ''}</span>
            <h2 style="margin-top:10px">${node.title}</h2>
            <div class="lesson-meta">
                <span class="skill-chip"><i class="ri-flag-line"></i> ${node.objective || ''}</span>
                <span class="skill-chip"><i class="ri-time-line"></i> ${node.estMinutes || 20} phút</span>
            </div>

            ${raw(node.concepts?.length ? `<div class="lesson-sec"><h4>Kiến thức chính</h4><ul>${node.concepts.map((c) => `<li>${escapeHtml(c)}</li>`).join('')}</ul></div>` : '')}
            ${raw(node.theory ? `<div class="lesson-sec"><h4>Nội dung</h4><p>${escapeHtml(node.theory)}</p></div>` : '')}
            ${raw(ex ? `<div class="lesson-sec"><h4>Ví dụ</h4><div class="code-block">${escapeHtml(ex.code)}</div><div class="code-explain">${escapeHtml(ex.explain || '')}</div></div>` : '')}
            ${raw(node.activity ? `<div class="lesson-sec"><h4>Hoạt động</h4><p>${escapeHtml(node.activity)}</p></div>` : '')}
            ${raw(node.practice ? `<div class="lesson-sec"><h4>Luyện tập</h4><p>${escapeHtml(node.practice)}</p></div>` : '')}

            <div id="quizArea"></div>
            <button class="btn btn-primary btn-block" id="completeBtn" style="margin-top:14px">
                <i class="ri-check-double-line"></i> Đánh dấu đã hoàn thành
            </button>
        </div>`;

    // Đề quiz lấy từ backend (giáo trình client không còn giữ đáp án).
    currentQuiz = null;
    $('completeBtn').addEventListener('click', () => completeLesson(node));
    loadNodeQuiz(node).then(({ quiz, ladder }) => {
        renderLadderBadge(ladder);
        if (!quiz) {
            // Không có quiz có thể vì bài chưa mở bậc — nói rõ thay vì để trống.
            if (ladder && !ladderAllows(node, ladder)) renderLadderLocked(ladder);
            return;
        }
        currentQuiz = quiz;
        renderQuiz(quiz.questions);
        $('completeBtn').innerHTML = '<i class="ri-check-double-line"></i> Nộp & hoàn thành bài';
    }).catch((e) => {
        console.error(e);
        $('quizArea').innerHTML = html`<div class="lesson-sec"><p>Chưa tải được phần kiểm tra nhanh — em thử tải lại trang nhé.</p></div>`;
    });
}

const LADDER_ORDER = ['nhan_biet', 'thong_hieu', 'van_dung', 'van_dung_cao'];

/** Bài này có nằm trong bậc em đã mở không? */
function ladderAllows(node, ladder) {
    const bacBai = LADDER_ORDER.indexOf(node.bloom);
    const bacMo = LADDER_ORDER.indexOf(ladder.bac_dang_mo);
    return bacBai < 0 || bacMo < 0 || bacBai <= bacMo;
}

/** Chip nhỏ cho biết em đang ở bậc nào của thang nhận thức. */
function renderLadderBadge(ladder) {
    if (!ladder) return;
    const el = $('quizArea');
    if (!el) return;
    const daQua = ladder.bac_da_qua.length;
    el.insertAdjacentHTML('beforebegin', html`
        <div class="lesson-sec">
            <span class="level-badge lv-${raw(ladder.bac_dang_mo)}">
                <i class="ri-stairs-line"></i> Bậc hiện tại: ${LADDER_LABELS[ladder.bac_dang_mo] || ladder.bac_dang_mo}
            </span>
            <span class="skill-chip">Đã qua ${daQua}/4 bậc</span>
        </div>`);
}

/** Bài thuộc bậc chưa mở — giải thích, đừng để màn hình trống. */
function renderLadderLocked(ladder) {
    $('quizArea').innerHTML = html`
        <div class="lesson-sec">
            <h4>🔒 Bài này mở sau nhé</h4>
            <p>Em đang ở bậc <b>${LADDER_LABELS[ladder.bac_dang_mo] || ladder.bac_dang_mo}</b>.
            Hoàn thành các bài ở bậc này rồi bậc
            <b>${LADDER_LABELS[ladder.bac_ke_tiep] || 'kế tiếp'}</b> sẽ mở ra.</p>
        </div>`;
    $('completeBtn')?.classList.add('hidden');
}

/** Render đề từ payload backend: { cau_hoi, lua_chon[] } — không có đáp án. */
function renderQuiz(questions) {
    $('quizArea').innerHTML = html`
        <div class="lesson-sec"><h4>Kiểm tra nhanh</h4></div>
        ${questions.map((q, i) => raw(`
            <div class="quiz-q" data-qi="${i}">
                <div class="q-text">${escapeHtml(q.cau_hoi)}</div>
                ${q.lua_chon.map((opt, oi) => `<label class="quiz-opt"><input type="radio" name="lq_${i}" value="${oi}"> ${escapeHtml(opt)}</label>`).join('')}
                <div class="quiz-explain hidden" data-explain="${i}"></div>
            </div>`))}`;
}

/**
 * Nộp bài: BACKEND chấm rồi mới ghi tiến độ.
 * Trước đây hàm này tự so `sel.value === q.answer` ngay trong trình duyệt —
 * nghĩa là đáp án phải nằm sẵn ở client và điểm do client tự khai. Giờ client
 * chỉ gửi các lựa chọn; điểm và lời giải thích đều lấy từ server trả về.
 */
async function completeLesson(node) {
    const btn = $('completeBtn');
    // Bài KHÔNG có quiz thì không có điểm — gửi null chứ không bịa một con số.
    // Bịa điểm ở client đúng là thứ cả đợt rewire này đi xóa bỏ.
    let lastScore = null;
    let perQuestion = [];

    // Thu lựa chọn của học sinh (chưa chấm gì ở đây).
    let answers = [];
    if (currentQuiz) {
        for (let i = 0; i < currentQuiz.questions.length; i++) {
            const sel = document.querySelector(`input[name="lq_${i}"]:checked`);
            if (!sel) return dialog.warning('Em hãy trả lời hết các câu hỏi kiểm tra nhanh.', 'Còn thiếu');
            answers.push(Number(sel.value));
        }
    }

    btn.disabled = true;
    const restoreLabel = btn.innerHTML;
    try {
        if (currentQuiz) {
            btn.innerHTML = '<i class="ri-loader-4-line"></i> Đang chấm...';
            const graded = await gradeNodeQuiz(currentQuiz.itemId, answers);
            lastScore = graded.score / 100;
            perQuestion = graded.perQuestion;
            markQuizResult(answers, perQuestion);
        }

        await saveProgress(uid, course, node.id, {
            quizScore: lastScore === null ? null : Math.round(lastScore * 100),
        });
        state = await loadCourseState(uid, course);

        if (lastScore === null) {
            await dialog.success('Đã đánh dấu hoàn thành bài này. 👏', 'Hoàn thành');
        } else if (lastScore >= 0.5) {
            await dialog.success(`Em đạt ${Math.round(lastScore * 100)}% ở bài này. Làm tốt lắm! 🌟`, 'Hoàn thành');
        } else {
            await dialog.warning(`Em mới đạt ${Math.round(lastScore * 100)}%. Hệ thống sẽ gợi ý bài bổ trợ để em vững hơn. 🌱`, 'Cần củng cố');
        }
        renderOverview();
    } catch (e) {
        console.error(e);
        dialog.error(e?.message || 'Không lưu được tiến độ. Vui lòng thử lại.');
        btn.disabled = false;
        btn.innerHTML = restoreLabel;
    }
}

/** Tô đúng/sai + hiện giải thích theo kết quả SERVER trả về. */
function markQuizResult(answers, perQuestion) {
    perQuestion.forEach((res) => {
        const i = res.idx;
        const chosen = answers[i];
        const optLabels = document.querySelectorAll(`.quiz-q[data-qi="${i}"] .quiz-opt`);
        optLabels.forEach((lb, oi) => {
            // Server chỉ nói câu này đúng hay sai, KHÔNG trả về đáp án đúng —
            // nên chỉ đánh dấu được lựa chọn của em, không tô đáp án chuẩn.
            if (oi === chosen) lb.classList.add(res.dung ? 'correct' : 'wrong');
        });
        const ex = document.querySelector(`[data-explain="${i}"]`);
        if (ex && res.explain_vi) { ex.textContent = res.explain_vi; ex.classList.remove('hidden'); }
    });
}

/* ---------- Mở công cụ detect cho pha Khám phá (STEM) ---------- */
function launchDetect(node) {
    const returnTo = `${location.pathname}?courseId=${encodeURIComponent(course.id)}&resumed=${encodeURIComponent(node.id)}`;
    sessionStorage.setItem('stemExploreContext', JSON.stringify({
        courseId: course.id, nodeId: node.id, unitId: node.unitId || '', studentId: uid,
        returnTo, startedAt: Date.now()
    }));
    const url = `../detect/index.html?mode=stem&courseId=${encodeURIComponent(course.id)}`
        + `&nodeId=${encodeURIComponent(node.id)}&unitId=${encodeURIComponent(node.unitId || '')}`
        + `&returnTo=${encodeURIComponent(returnTo)}`;
    location.href = url;
}

$('lessonBack').addEventListener('click', () => renderOverview());

/* ---------- Tiện ích ---------- */
function levelColor(lvl) {
    return ({ nhan_biet: '#94a3b8', thong_hieu: '#38bdf8', van_dung: '#10b981', van_dung_cao: '#f59e0b' })[lvl] || '#cbd5e1';
}
function toast(msg) {
    // Toast nhẹ, tái dùng dialog nếu cần thông báo mạnh hơn.
    const t = document.createElement('div');
    t.textContent = msg;
    t.style.cssText = 'position:fixed;bottom:24px;left:50%;transform:translateX(-50%);background:#0f2e28;color:#fff;'
        + 'padding:12px 20px;border-radius:14px;font-weight:600;z-index:2000;box-shadow:0 8px 24px rgba(0,0,0,.2);opacity:0;transition:opacity .2s';
    document.body.appendChild(t);
    requestAnimationFrame(() => { t.style.opacity = '1'; });
    setTimeout(() => { t.style.opacity = '0'; setTimeout(() => t.remove(), 300); }, 2600);
}
