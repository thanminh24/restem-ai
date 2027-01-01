/* =========================================
   ReSTEM AI — Cộng Đồng
   =========================================
   Feed bài chia sẻ + dự án tái chế, hồ sơ, bảng xếp hạng.

   Toàn bộ Firebase / hằng số / schema đến từ ../shared/ — không khai báo lại
   ở đây. Mọi dữ liệu người dùng render qua html`` để được escape tự động.
   ========================================= */

import {
    auth, db,
    onAuthStateChanged, signOut as firebaseSignOut,
    collection, doc, addDoc, setDoc, getDoc, getDocs, updateDoc,
    query, where, orderBy, limit,
    arrayUnion, arrayRemove, increment
} from '../shared/firebase.js';

import { STANDARD_MATERIALS } from '../shared/constants.js';
import { uploadImage, validateImageFile } from '../shared/imgbb.js';
import { dialog } from '../shared/dialog.js';
import {
    $, html, raw, escapeHtml, avatarUrl, formatDate, setButtonLoading
} from '../shared/dom.js';
import {
    normalizePost, normalizeProject, buildPost, buildProject, buildMaterials,
    byNewest, byPopular
} from '../shared/schema.js';
import { fetchRole, fetchDeclaredRole, ROLES, ROLE_LABELS } from '../shared/session.js';
import * as Classes from '../shared/classes.js';
import {
    isRealAdmin, awardXp, updateMyProfile, registerProfile, postLoginPing,
    fetchLeaderboard,
} from '../shared/api.js';

/* ============================================================
   TRẠNG THÁI
   ============================================================ */

// Temporary competition-demo cap. The full backend migration remains tracked in
// docs/project-roadmap.md; keep reads and rendering bounded until that work lands.
const FEED_LIMIT = 2;

let currentUser = null;
let currentSelectedMaterials = [];
let feedItems = [];              // các item đã chuẩn hoá đang hiển thị ở feed
let quickPostImageFile = null;
let quickPostSelectedTags = [];

const views = {
    feed: $('feedView'),
    profile: $('profileView'),
    create: $('createProjectView'),
    quickPost: $('quickPostView'),
    classes: $('classesView'),
    explore: $('exploreView'),
    notifications: $('notificationsView'),
    settings: $('settingsView')
};

const stepsContainer = $('projectStepsContainer');
const feedList = $('feedList');
const feedSpinner = $('feedLoadingSpinner');

/* ============================================================
   XÁC THỰC
   ============================================================ */

window.redirectToLogin = () => {
    sessionStorage.setItem('redirectAfterLogin', window.location.href);
    window.location.href = '../login.html';
};

/** Trả về true nếu đã đăng nhập; nếu chưa thì hỏi và điều hướng sang trang login. */
async function requireAuth() {
    if (currentUser) return true;
    const ok = await dialog.confirm(
        'Bạn cần đăng nhập để sử dụng tính năng này. Đăng nhập ngay?',
        'Cần đăng nhập'
    );
    if (ok) window.redirectToLogin();
    return false;
}
window.requireAuth = requireAuth;

window.signOut = async () => {
    await firebaseSignOut(auth);
    window.location.reload();
};

let handoffDone = false;

onAuthStateChanged(auth, async (user) => {
    // Bắt buộc đăng nhập mới xem được cộng đồng.
    if (!user) { window.redirectToLogin(); return; }

    currentUser = user;

    try {
        await ensureUserDocument(user);
    } catch (error) {
        console.error('Không tạo/cập nhật được hồ sơ:', error);
        dialog.error('Lỗi khi tải dữ liệu người dùng: ' + error.message);
    }
    initMaterialSelector();
    if (stepsContainer && stepsContainer.children.length === 0) addStep();

    updateAuthUI(true);
    loadFeed();
    loadLeaderboard();

    // Mở đúng tab nếu được yêu cầu qua URL (vd trang chủ -> ?tab=profile).
    const wantTab = new URLSearchParams(location.search).get('tab');
    if (wantTab && views[wantTab]) window.switchTab(wantTab);

    // Bàn giao từ detect chỉ chạy một lần, sau khi đã biết trạng thái đăng nhập.
    if (!handoffDone) {
        handoffDone = true;
        handleShareHandoff();
    }
});

/**
 * Tạo doc users/{uid} nếu chưa có, và cộng XP đăng nhập hằng ngày.
 *
 * Email KHÔNG nằm trong doc công khai (bảng xếp hạng cho khách đọc được doc này)
 * mà nằm ở users/{uid}/private/contact — firestore.rules chặn cả hai chiều.
 */
async function ensureUserDocument(user) {
    // Hồ sơ do BACKEND dựng: client không còn quyền ghi `users` (rules DENY).
    // Gọi lại ở mọi lần đăng nhập là an toàn — server trả hồ sơ cũ chứ không
    // ghi đè, nên XP và vai của người đã dùng lâu không bị đạp mất.
    //
    // Điểm danh hằng ngày cũng chuyển sang server: trước đây client tự so
    // `lastLoginDate` rồi tự +1 XP, tức là sửa đồng hồ máy là cộng điểm vô hạn.
    const profile = await registerProfile({
        displayName: user.displayName || 'Người dùng',
        photoURL: user.photoURL || '',
    });

    // Điểm danh CHỈ dành cho học sinh: /learn/login-ping gắn `_student_only`
    // (backend/learn/router.py:209), nên gọi bằng tài khoản giáo viên luôn nhận
    // 403. Trước đây gọi vô điều kiện rồi nuốt lỗi vào console.warn — không hỏng
    // gì nhưng mỗi lần giáo viên mở trang lại đẻ ra một lỗi 403 giả trong log,
    // làm lỗi thật khó thấy. Hỏi vai trước rồi mới gọi.
    if (profile?.role === 'student') {
        await postLoginPing().catch((e) => console.warn('Chưa điểm danh được:', e));
    }
}

function updateAuthUI(loggedIn) {
    const authContainer = $('authContainer');
    const memberOnly = [
        'leftUserCard', 'navQuickPost', 'navCreateProject', 'navProfile', 'navClasses',
        'mobileQuickPostBtn', 'mobileProfileBtn',
        'mobileNavQuickPost', 'mobileNavProfile', 'mobileNavCreate', 'mobileNavClasses'
    ];

    if (loggedIn) {
        authContainer.innerHTML = html`
            <div style="display:flex;gap:10px;align-items:center">
                <img src="${avatarUrl(currentUser.displayName, currentUser.photoURL)}"
                     alt="" style="width:35px;height:35px;border-radius:50%;object-fit:cover">
                <button id="logoutBtn" class="btn-action">Đăng xuất</button>
            </div>`;
        $('logoutBtn').addEventListener('click', window.signOut);
        memberOnly.forEach((id) => $(id)?.classList.remove('hidden'));
        loadProfile();
    } else {
        authContainer.innerHTML = html`
            <button class="auth-btn" id="loginBtn">
                <i class="ri-login-box-line"></i> Đăng nhập
            </button>`;
        $('loginBtn').addEventListener('click', window.redirectToLogin);
        memberOnly.forEach((id) => $(id)?.classList.add('hidden'));
    }
}

/* ============================================================
   ĐỌC DỮ LIỆU FEED
   ============================================================ */

/**
 * Nạp feed. Khách cũng đọc được cả hai collection (firestore.rules cho phép
 * đọc công khai) — bản trước chặn dự án với khách một cách không cần thiết,
 * khiến người chưa đăng nhập chỉ thấy bài chia sẻ nhanh.
 */
async function fetchFeedItems() {
    // `limit` runs BEFORE any client-side sort, so it must follow an
    // `orderBy` here — otherwise Firestore hands back an arbitrary
    // `FEED_LIMIT`-sized slice of "approved" docs (often old ones) and the
    // later `.sort(byNewest)` only reorders that already-wrong slice.
    const [postsSnap, projectsSnap] = await Promise.all([
        getDocs(query(collection(db, 'posts'), where('status', '==', 'approved'), orderBy('created_at', 'desc'), limit(FEED_LIMIT))),
        getDocs(query(collection(db, 'projects'), where('status', '==', 'approved'), orderBy('created_at', 'desc'), limit(FEED_LIMIT)))
    ]);

    return [
        ...postsSnap.docs.map((d) => normalizePost(d.id, d.data())),
        ...projectsSnap.docs.map((d) => normalizeProject(d.id, d.data()))
    ];
}

async function loadFeed() {
    try {
        // Each collection is queried newest-first, then the merged UI feed is
        // capped as well so guests never see more than the two demo posts.
        feedItems = (await fetchFeedItems()).sort(byNewest).slice(0, FEED_LIMIT);
        renderFeed(feedItems);
    } catch (error) {
        console.error('Lỗi tải feed:', error);
        if (feedSpinner) feedSpinner.style.display = 'none';
        if (feedList) {
            feedList.innerHTML = html`
                <div style="text-align:center;padding:40px;color:#ef4444">
                    Lỗi tải dữ liệu: ${error.message}
                </div>`;
        }
    }
}

/* ============================================================
   RENDER FEED
   ============================================================ */

/**
 * Card của một item.
 * Mọi giá trị đều đi qua html`` nên nội dung người dùng không thể chèn HTML.
 * Nút bấm chỉ mang data-* — hành động do event delegation xử lý bên dưới, nên
 * không còn nhồi id vào chuỗi onclick nữa.
 */
function renderPostCard(item) {
    const isLiked = currentUser && item.likes.includes(currentUser.uid);
    const isProject = item.kind === 'project';

    const sourceLabel = item.type === 'system' ? 'Hệ thống'
        : item.kind === 'quick_post' ? 'Chia sẻ'
            : 'Cộng đồng';

    const verifiedBadge = item.is_verified
        ? html`<i class="ri-verified-badge-fill"
                  style="color:#27ae60;font-size:1rem;margin-left:4px;vertical-align:middle"
                  title="Đã xác minh"></i>`
        : '';

    return html`
        <div class="post-card" data-id="${item.id}" data-kind="${item.kind}">
            <div class="post-header" style="display:flex;align-items:center;gap:10px;margin-bottom:15px">
                <img src="${avatarUrl(item.author_name, item.author_avatar)}" alt=""
                     style="width:45px;height:45px;border-radius:50%;object-fit:cover">
                <div>
                    <div style="font-weight:700;font-size:1.1rem;display:flex;align-items:center">
                        ${item.author_name} ${raw(verifiedBadge)}
                    </div>
                    <small style="color:#999">${formatDate(item.created_at)} • ${sourceLabel}</small>
                </div>
            </div>

            <div style="margin-bottom:10px">
                <h3 style="margin:0;font-size:1.2rem">${item.title}</h3>
                <p style="margin-top:5px;line-height:1.5;color:#555">${item.summary}</p>
            </div>

            ${raw(item.image_url ? html`
                <img src="${item.image_url}" alt=""
                     style="width:100%;border-radius:12px;margin-bottom:15px;object-fit:cover;max-height:500px"
                     onerror="this.style.display='none'">` : '')}

            <div class="action-bar">
                <button class="btn-action ${isLiked ? 'liked' : ''}" data-action="like">
                    <i class="${isLiked ? 'ri-heart-3-fill' : 'ri-heart-3-line'}" style="font-size:1.2rem"></i>
                    ${item.like_count}
                </button>
                ${raw(isProject ? html`
                    <button class="btn-action" data-action="view">
                        <i class="ri-book-open-line" style="font-size:1.2rem"></i> Xem
                    </button>
                    <button class="btn-action" data-action="execute">
                        <i class="ri-checkbox-circle-line" style="font-size:1.2rem"></i> ${item.executions}
                    </button>` : '')}
            </div>
        </div>`;
}

/** Chỉ hiện bài đã duyệt. Bài bị từ chối vẫn nằm trong DB nhưng không lên feed. */
const isPubliclyVisible = (item) => item.status !== 'rejected';

function renderInto(container, items, emptyMessage) {
    if (!container) return;
    const visible = items.filter(isPubliclyVisible);

    if (visible.length === 0) {
        container.innerHTML = html`
            <div style="text-align:center;padding:40px;color:#777">${emptyMessage}</div>`;
        return;
    }
    container.innerHTML = visible.map(renderPostCard).join('');
}

function renderFeed(items) {
    if (feedSpinner) feedSpinner.style.display = 'none';
    renderInto(feedList, items, 'Chưa có bài viết nào. Hãy là người đầu tiên!');
}

/**
 * Một listener duy nhất cho mọi nút trên card, ở cả feed lẫn explore.
 * Thay cho onclick="..." nhét id vào chuỗi trên từng card.
 */
document.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-action]');
    if (!btn) return;
    const card = btn.closest('[data-id]');
    if (!card) return;

    const { id, kind } = card.dataset;
    const actions = {
        like: () => toggleLike(id, kind),
        view: () => viewGuideDetails(id),
        execute: () => executeProject(id)
    };
    actions[btn.dataset.action]?.();
});

/* ============================================================
   HÀNH ĐỘNG XÃ HỘI
   ============================================================ */

/** Cập nhật item ở state cục bộ rồi vẽ lại — không phải tải lại cả feed. */
function patchLocalItem(id, patch) {
    const item = feedItems.find((i) => i.id === id);
    if (!item) return;
    Object.assign(item, patch);
    renderFeed(feedItems);

    const exploreList = $('exploreList');
    if (exploreList && !views.explore.classList.contains('hidden')) {
        renderInto(exploreList, feedItems, 'Không có bài viết nào.');
    }
}

async function toggleLike(id, kind) {
    if (!(await requireAuth())) return;

    const item = feedItems.find((i) => i.id === id);
    if (!item) return;

    const wasLiked = item.likes.includes(currentUser.uid);
    const ref = doc(db, kind === 'quick_post' ? 'posts' : 'projects', id);

    // Cập nhật lạc quan: đổi giao diện ngay, lỗi thì trả lại như cũ.
    const nextLikes = wasLiked
        ? item.likes.filter((uid) => uid !== currentUser.uid)
        : [...item.likes, currentUser.uid];
    patchLocalItem(id, { likes: nextLikes, like_count: nextLikes.length });

    try {
        await updateDoc(ref, {
            likes: wasLiked ? arrayRemove(currentUser.uid) : arrayUnion(currentUser.uid)
        });
    } catch (error) {
        console.error('Lỗi khi like:', error);
        patchLocalItem(id, { likes: item.likes, like_count: item.likes.length });
        dialog.error('Không thể thích bài viết. Vui lòng thử lại.');
    }
}

async function executeProject(id) {
    if (!(await requireAuth())) return;

    const userRef = doc(db, 'users', currentUser.uid);
    const userSnap = await getDoc(userRef);
    const completed = userSnap.data()?.completedProjects || [];
    const alreadyDone = completed.includes(id);

    const confirmed = await dialog.confirm(
        alreadyDone ? 'Xác nhận đã làm xong?' : 'Xác nhận đã làm xong? (+3 XP)',
        'Hoàn thành dự án'
    );
    if (!confirmed) return;

    try {
        await updateDoc(doc(db, 'projects', id), { executions: increment(1) });

        // XP chỉ cộng cho lần hoàn thành đầu tiên của mỗi dự án.
        if (!alreadyDone) {
            await awardXp('project_completed', id).catch((e) => console.warn('Chưa cộng được XP:', e));
        }

        const item = feedItems.find((i) => i.id === id);
        if (item) patchLocalItem(id, { executions: item.executions + 1 });

        dialog.success(alreadyDone ? 'Tuyệt vời! (Bạn đã hoàn thành dự án này rồi)' : 'Tuyệt vời! +3 XP');
    } catch (error) {
        console.error('Lỗi khi ghi nhận hoàn thành:', error);
        dialog.error('Không ghi nhận được. Vui lòng thử lại.');
    }
}

/* ============================================================
   XEM HƯỚNG DẪN
   ============================================================ */

async function viewGuideDetails(id) {
    try {
        const snap = await getDoc(doc(db, 'projects', id));
        if (!snap.exists()) return dialog.error('Bài viết không tồn tại!');

        const project = normalizeProject(snap.id, snap.data());

        $('g_heroImage').src = project.image_url;
        $('g_title').textContent = project.title;
        $('g_desc').textContent = project.summary;
        $('g_time').textContent = `${project.time_minutes} phút`;
        $('g_field').textContent = project.field;
        $('g_difficulty').textContent = project.difficulty;

        $('g_materialList').innerHTML = project.materials_display
            .map((m) => html`<li>${m}</li>`).join('');

        const steps = $('g_stepsContainer');
        steps.innerHTML = project.steps.map((step) => html`
            <div class="step-item">
                <div class="step-number">${step.order}</div>
                <div class="step-content">
                    <p>${step.text}</p>
                    ${raw(step.image ? html`<img src="${step.image}" class="step-img" loading="lazy" alt="">` : '')}
                </div>
            </div>`).join('');

        $('g_actionBtn').onclick = () => { window.closeGuide(); executeProject(id); };
        $('guideOverlay').classList.remove('hidden');
        document.body.style.overflow = 'hidden';
    } catch (error) {
        console.error('Lỗi tải hướng dẫn:', error);
        dialog.error('Không tải được hướng dẫn: ' + error.message);
    }
}

window.closeGuide = () => {
    $('guideOverlay').classList.add('hidden');
    document.body.style.overflow = 'auto';
};

/* ============================================================
   ĐIỀU HƯỚNG TAB
   ============================================================ */

window.switchTab = async (tab) => {
    const protectedTabs = ['profile', 'create', 'quickPost', 'settings', 'classes'];
    if (protectedTabs.includes(tab) && !(await requireAuth())) return;

    document.querySelectorAll('.nav-item').forEach((i) => i.classList.remove('active'));
    document.querySelector(`.nav-item[data-tab="${tab}"]`)?.classList.add('active');

    document.querySelectorAll('.mnav-btn').forEach((i) => i.classList.remove('active'));
    document.querySelector(`.mnav-btn[data-tab="${tab}"]`)?.classList.add('active');

    Object.values(views).forEach((v) => v?.classList.add('hidden'));
    views[tab]?.classList.remove('hidden');

    if (tab === 'profile') loadProfile();
    if (tab === 'explore') loadExploreFeed('all');
    if (tab === 'settings') initSettings();
    if (tab === 'classes') loadClasses();
};

/* ============================================================
   KHÁM PHÁ (EXPLORE)
   ============================================================ */

const TAG_FILTERS = {
    tag_recycle: 'Tái chế',
    tag_diy: 'DIY',
    tag_creative: 'Sáng tạo',
    tag_green: 'Xanh'
};
const DIFFICULTY_FILTERS = { easy: 'Dễ', medium: 'Trung bình', hard: 'Khó' };

// Bộ lọc dùng event delegation — bản trước dựa vào biến toàn cục `event`
// (chỉ có trên Chromium) nên hỏng ở Firefox/Safari.
$('exploreFilters')?.addEventListener('click', (e) => {
    const btn = e.target.closest('.filter-tag');
    if (!btn) return;
    document.querySelectorAll('.filter-tag').forEach((t) => t.classList.remove('active'));
    btn.classList.add('active');
    loadExploreFeed(btn.dataset.filter);
});

async function loadExploreFeed(filter = 'all') {
    const exploreList = $('exploreList');
    if (!exploreList) return;

    try {
        // Feed đã nạp sẵn trong bộ nhớ; lọc tại chỗ thay vì bắn thêm query.
        if (feedItems.length === 0) feedItems = (await fetchFeedItems()).sort(byNewest);

        let items = [...feedItems];

        if (filter in DIFFICULTY_FILTERS) {
            items = items.filter((i) => i.kind === 'project' && i.difficulty === DIFFICULTY_FILTERS[filter]);
        } else if (filter in TAG_FILTERS) {
            items = items.filter((i) => (i.tags || []).includes(TAG_FILTERS[filter]));
        }

        items.sort(filter === 'trending' ? byPopular : byNewest);
        renderInto(exploreList, items.slice(0, 20), 'Không có bài viết nào.');
    } catch (error) {
        console.error('Lỗi tải khám phá:', error);
        exploreList.innerHTML = html`
            <p style="text-align:center;color:#e74c3c;padding:40px">Lỗi khi tải dữ liệu.</p>`;
    }
}

/* ============================================================
   CÀI ĐẶT
   ============================================================ */

async function initSettings() {
    // Email lấy từ phiên đăng nhập, không phải từ Firestore.
    const emailEl = $('settingsEmail');
    if (emailEl) emailEl.textContent = currentUser?.email || 'Chưa cập nhật';

    // Công tắc đổi vai trò (học sinh <-> giáo viên).
    const roleSel = $('settingsRoleSelect');
    const roleTxt = $('settingsRoleText');
    // Ô vai trò chỉ để XEM, không đổi được từ đây.
    //
    // `setRole()` trong shared/session.js luôn ném lỗi theo đúng thiết kế: vai
    // thật nằm ở custom claim của token và chỉ đổi được qua
    // POST /admin/users/{uid}/role. Để cái <select> bấm được chỉ tạo ra một nút
    // mà mọi lần chọn đều báo "Không đổi được vai trò" — tệ hơn là nói thẳng.
    //
    // Cũng hiện luôn khoảng cách giữa vai ĐÃ DUYỆT và vai TỰ KHAI lúc đăng ký:
    // đó chính là chỗ khiến người dùng tưởng mình là giáo viên rồi ăn 403 ở
    // trang soạn giáo án.
    if (roleSel && currentUser) {
        const role = await fetchRole(currentUser.uid);              // vai thật (claim)
        const declared = await fetchDeclaredRole(currentUser.uid);  // vai tự khai (doc)
        roleSel.value = role;
        roleSel.disabled = true;
        roleSel.title = 'Vai trò do quản trị viên cấp — không tự đổi được.';
        if (roleTxt) {
            roleTxt.textContent = (declared === ROLES.TEACHER && role !== ROLES.TEACHER)
                ? `${ROLE_LABELS[role]} · đã đăng ký làm giáo viên, chờ quản trị viên duyệt`
                : ROLE_LABELS[role];
        }
    }
}

/* ============================================================
   LỚP HỌC (CLASS)
   ============================================================ */

async function loadClasses() {
    const hint = $('classesRoleHint');
    const box = $('classesContent');
    if (!box || !currentUser) return;
    box.innerHTML = '<p style="text-align:center;padding:30px;color:var(--text-2)">Đang tải lớp học...</p>';

    const role = await fetchRole(currentUser.uid);
    if (role === ROLES.TEACHER) {
        if (hint) hint.textContent = 'Tạo lớp, mời học sinh theo email và duyệt yêu cầu vào lớp.';
        await renderTeacherClasses(box);
    } else {
        if (hint) hint.textContent = 'Xem lớp của em, chấp nhận lời mời hoặc xin vào lớp bằng mã.';
        await renderStudentClasses(box);
    }
}

async function renderTeacherClasses(box) {
    let classes;
    try { classes = await Classes.listTeacherClasses(currentUser.uid); }
    catch (e) { console.error(e); box.innerHTML = '<p style="text-align:center;color:#e74c3c;padding:20px">Không tải được lớp học.</p>'; return; }

    let h = `
      <div class="widget-card" style="margin-bottom:16px">
        <div class="widget-title"><i class="ri-add-circle-line"></i> Tạo lớp mới</div>
        <div style="display:flex;gap:8px;margin-top:10px">
          <input id="newClassName" class="form-input" placeholder="Tên lớp (VD: Lập trình 8A)" style="flex:1">
          <button class="btn-action" id="createClassBtn"><i class="ri-add-line"></i> Tạo</button>
        </div>
      </div>
      <div id="teacherClassList"></div>`;
    box.innerHTML = h;

    $('createClassBtn').addEventListener('click', async () => {
        const name = $('newClassName').value.trim();
        if (!name) return dialog.warning('Hãy nhập tên lớp.', 'Thiếu tên');
        try { await Classes.createClass(currentUser, name); await renderTeacherClasses(box); dialog.success('Đã tạo lớp!'); }
        catch (e) { console.error(e); dialog.error('Không tạo được lớp.'); }
    });

    const listEl = $('teacherClassList');
    if (!classes.length) {
        listEl.innerHTML = '<p style="text-align:center;color:var(--text-2);padding:20px">Chưa có lớp nào. Tạo lớp đầu tiên của bạn!</p>';
        return;
    }

    for (const cls of classes) {
        const [members, requests] = await Promise.all([Classes.listMembers(cls.id), Classes.listRequests(cls.id)]);
        const card = document.createElement('div');
        card.className = 'widget-card';
        card.style.marginBottom = '16px';
        card.innerHTML = `
          <div class="widget-title"><i class="ri-group-line"></i> ${escapeHtml(cls.name)}</div>
          <p style="color:var(--text-2);font-size:.85rem">Mã lớp: <b style="letter-spacing:2px">${escapeHtml(cls.code)}</b> · ${members.length} học sinh</p>
          <div style="display:flex;gap:8px;margin:10px 0">
            <input class="form-input inviteEmail" placeholder="Email học sinh để mời" style="flex:1">
            <button class="btn-action inviteBtn"><i class="ri-mail-add-line"></i> Mời</button>
          </div>
          ${requests.length ? `<div style="margin-top:6px"><strong>Yêu cầu vào lớp (${requests.length})</strong>${requests.map((r) => `
            <div class="settings-item"><div class="settings-item-info"><strong>${escapeHtml(r.studentName || 'Học sinh')}</strong></div>
              <div style="display:flex;gap:6px">
                <button class="btn-action approveReq" data-uid="${escapeHtml(r.studentUid)}"><i class="ri-check-line"></i></button>
                <button class="btn-action rejectReq" data-uid="${escapeHtml(r.studentUid)}" style="color:#e74c3c"><i class="ri-close-line"></i></button>
              </div></div>`).join('')}</div>` : ''}
          ${members.length ? `<div style="margin-top:6px"><strong>Thành viên</strong>${members.map((m) => `
            <div class="settings-item"><div class="settings-item-info"><strong>${escapeHtml(m.displayName || 'Học sinh')}</strong></div>
              <button class="btn-action removeMem" data-uid="${escapeHtml(m.uid)}" style="color:#e74c3c"><i class="ri-user-unfollow-line"></i></button></div>`).join('')}</div>` : ''}`;

        card.querySelector('.inviteBtn').addEventListener('click', async () => {
            const email = card.querySelector('.inviteEmail').value.trim();
            const res = await Classes.inviteByEmail(cls, currentUser, email);
            if (res.ok) { dialog.success(res.message); card.querySelector('.inviteEmail').value = ''; }
            else dialog.error(res.message);
        });
        card.querySelectorAll('.approveReq').forEach((b) => b.addEventListener('click', async () => {
            const req = requests.find((r) => r.studentUid === b.dataset.uid);
            try { await Classes.approveRequest(cls, req); await renderTeacherClasses(box); }
            catch (e) { console.error(e); dialog.error('Không duyệt được.'); }
        }));
        card.querySelectorAll('.rejectReq').forEach((b) => b.addEventListener('click', async () => {
            try { await Classes.rejectRequest(cls.id, b.dataset.uid); await renderTeacherClasses(box); }
            catch (e) { console.error(e); dialog.error('Không từ chối được.'); }
        }));
        card.querySelectorAll('.removeMem').forEach((b) => b.addEventListener('click', async () => {
            if (await dialog.confirm('Xóa học sinh này khỏi lớp?')) {
                try { await Classes.removeMember(cls.id, b.dataset.uid); await renderTeacherClasses(box); }
                catch (e) { console.error(e); dialog.error('Không xóa được.'); }
            }
        }));
        listEl.appendChild(card);
    }
}

async function renderStudentClasses(box) {
    let invites = [], myClasses = [];
    try {
        [invites, myClasses] = await Promise.all([
            Classes.listMyInvites(currentUser.uid),
            Classes.listStudentClasses(currentUser.uid)
        ]);
    } catch (e) { console.error(e); box.innerHTML = '<p style="text-align:center;color:#e74c3c;padding:20px">Không tải được lớp học.</p>'; return; }

    let h = `
      <div class="widget-card" style="margin-bottom:16px">
        <div class="widget-title"><i class="ri-login-box-line"></i> Vào lớp bằng mã</div>
        <div style="display:flex;gap:8px;margin-top:10px">
          <input id="joinCodeInput" class="form-input" placeholder="Nhập mã lớp" style="flex:1;text-transform:uppercase">
          <button class="btn-action" id="joinCodeBtn"><i class="ri-arrow-right-line"></i> Xin vào</button>
        </div>
      </div>`;

    if (invites.length) {
        h += `<div class="widget-card" style="margin-bottom:16px"><div class="widget-title"><i class="ri-mail-line"></i> Lời mời (${invites.length})</div>`;
        for (const inv of invites) {
            h += `<div class="settings-item"><div class="settings-item-info"><strong>${escapeHtml(inv.className || 'Lớp học')}</strong><p>Mời bởi ${escapeHtml(inv.invitedByName || 'Giáo viên')}</p></div>
              <div style="display:flex;gap:6px">
                <button class="btn-action acceptInv" data-cid="${escapeHtml(inv.classId)}"><i class="ri-check-line"></i> Vào</button>
                <button class="btn-action declineInv" data-cid="${escapeHtml(inv.classId)}" style="color:#e74c3c"><i class="ri-close-line"></i></button>
              </div></div>`;
        }
        h += `</div>`;
    }

    h += `<div class="widget-card"><div class="widget-title"><i class="ri-group-line"></i> Lớp của em (${myClasses.length})</div>`;
    if (!myClasses.length) h += '<p style="color:var(--text-2);padding:10px">Em chưa vào lớp nào.</p>';
    else for (const c of myClasses) {
        // Mỗi lớp là một thẻ có viền riêng thay vì một dòng phẳng — dễ phân biệt
        // khi học sinh vào nhiều lớp, và chừa chỗ cho nội dung lớp sau này.
        h += `<div style="border:1px solid #eef2f1;border-radius:12px;padding:10px;margin-bottom:10px">
          <div class="settings-item" style="border:none;padding:0">
            <div class="settings-item-info"><strong>${escapeHtml(c.className || 'Lớp học')}</strong></div>
            <button class="btn-action leaveCls" data-cid="${escapeHtml(c.classId)}" style="color:#e74c3c"><i class="ri-logout-box-line"></i> Rời</button>
          </div>
        </div>`;
    }
    h += `</div>`;
    box.innerHTML = h;

    $('joinCodeBtn').addEventListener('click', async () => {
        // Có try/catch: `classes`/`classCodes` đang bị rules DENY (chờ router
        // backend), nên lời gọi này ném thật. Không bắt thì nút bấm xong im
        // lặng, học sinh không biết chuyện gì xảy ra.
        try {
            const res = await Classes.requestJoinByCode(currentUser, $('joinCodeInput').value);
            if (res.ok) dialog.success(res.message); else dialog.error(res.message);
        } catch (e) {
            console.error(e);
            dialog.error('Chức năng lớp học đang tạm ngưng — thầy/cô sẽ thông báo khi mở lại nhé.');
        }
    });
    box.querySelectorAll('.acceptInv').forEach((b) => b.addEventListener('click', async () => {
        const inv = invites.find((i) => i.classId === b.dataset.cid);
        try { await Classes.acceptInvite(inv, currentUser); dialog.success('Đã vào lớp!'); renderStudentClasses(box); }
        catch (e) { console.error(e); dialog.error('Không vào được lớp.'); }
    }));
    box.querySelectorAll('.declineInv').forEach((b) => b.addEventListener('click', async () => {
        const inv = invites.find((i) => i.classId === b.dataset.cid);
        try { await Classes.declineInvite(inv, currentUser.uid); renderStudentClasses(box); }
        catch (e) { console.error(e); dialog.error('Lỗi.'); }
    }));
    box.querySelectorAll('.leaveCls').forEach((b) => b.addEventListener('click', async () => {
        if (await dialog.confirm('Rời khỏi lớp này?')) {
            try { await Classes.leaveClass(b.dataset.cid, currentUser.uid); renderStudentClasses(box); }
            catch (e) { console.error(e); dialog.error('Không rời được lớp.'); }
        }
    }));
}

/* ============================================================
   ĐĂNG BÀI NHANH
   ============================================================ */

window.previewQuickPostImage = (event) => {
    const file = event.target.files[0];
    if (!file) return;

    const invalid = validateImageFile(file);
    if (invalid) return dialog.error(invalid);

    quickPostImageFile = file;

    const reader = new FileReader();
    reader.onload = (e) => {
        const preview = $('quickPostImagePreview');
        preview.src = e.target.result;
        preview.classList.remove('hidden');
        $('quickPostImageArea').style.display = 'none';
    };
    reader.readAsDataURL(file);
};

window.toggleQuickTag = (button, tag) => {
    button.classList.toggle('active');
    const index = quickPostSelectedTags.indexOf(tag);
    if (index > -1) quickPostSelectedTags.splice(index, 1);
    else quickPostSelectedTags.push(tag);
};

window.submitQuickPost = async () => {
    if (!(await requireAuth())) return;

    const caption = $('quickPostCaption').value.trim();
    if (!quickPostImageFile) return dialog.error('Vui lòng chọn ảnh!');
    if (!caption) return dialog.error('Vui lòng nhập mô tả!');

    const btn = $('submitQuickPostBtn');
    const restore = setButtonLoading(btn, '<i class="ri-loader-4-line spin-icon"></i> Đang đăng...');

    try {
        const imageUrl = await uploadImage(quickPostImageFile);

        const postRef = await addDoc(collection(db, 'posts'), buildPost({
            caption,
            imageUrl,
            tags: quickPostSelectedTags,
            authorId: currentUser.uid,
            authorName: currentUser.displayName,
            authorAvatar: currentUser.photoURL
        }));

        // Gửi kèm id bài vừa tạo: server đối chiếu bài có thật và đúng tác giả
        // rồi mới cộng — không có nó thì gọi lặp là in XP.
        await awardXp('post_created', postRef.id)
            .catch((e) => console.warn('Chưa cộng được XP:', e));

        resetQuickPostForm();
        await loadFeed();
        window.switchTab('feed');
        dialog.success('Đăng bài thành công! +5 XP 🎉');
    } catch (error) {
        console.error('Lỗi đăng bài:', error);
        dialog.error(error.message);
    } finally {
        restore();
    }
};

function resetQuickPostForm() {
    $('quickPostCaption').value = '';
    $('quickPostImageInput').value = '';
    $('quickPostImagePreview').classList.add('hidden');
    $('quickPostImageArea').style.display = 'flex';
    quickPostImageFile = null;
    quickPostSelectedTags = [];
    document.querySelectorAll('.tag-btn').forEach((b) => b.classList.remove('active'));
}

/* ============================================================
   CHỌN VẬT LIỆU
   ============================================================ */

function initMaterialSelector() {
    const select = $('materialSelect');
    const btnAdd = $('btnAddMaterial');
    if (!select || !btnAdd || select.options.length) return;

    select.innerHTML = STANDARD_MATERIALS
        .map((m) => html`<option value="${m.key}">${m.label}</option>`).join('');

    btnAdd.addEventListener('click', () => {
        const key = select.value;
        const label = select.options[select.selectedIndex].text;
        const qtyInput = $('materialQty');
        const qty = parseInt(qtyInput.value, 10);

        if (!Number.isFinite(qty) || qty <= 0) return dialog.error('Số lượng phải lớn hơn 0');

        const existing = currentSelectedMaterials.find((m) => m.key === key);
        if (existing) existing.qty += qty;
        else currentSelectedMaterials.push({ key, label, qty });

        qtyInput.value = 1;
        renderSelectedMaterials();
    });
}

function renderSelectedMaterials() {
    const container = $('selectedMaterialsList');
    if (!container) return;

    if (currentSelectedMaterials.length === 0) {
        container.innerHTML = '<p class="empty-note">Chưa có vật liệu nào được chọn.</p>';
        return;
    }

    container.innerHTML = currentSelectedMaterials.map((item, index) => html`
        <div class="mat-selected-item">
            <div class="mat-item-info">
                <span>${item.label}</span> <span class="mat-item-qty">x${item.qty}</span>
            </div>
            <button class="btn-remove-mat" data-remove-material="${index}">
                <i class="ri-delete-bin-line"></i>
            </button>
        </div>`).join('');

    container.querySelectorAll('[data-remove-material]').forEach((btn) => {
        btn.addEventListener('click', () => {
            currentSelectedMaterials.splice(Number(btn.dataset.removeMaterial), 1);
            renderSelectedMaterials();
        });
    });
}

/* ============================================================
   TẠO DỰ ÁN — CÁC BƯỚC
   ============================================================ */

function addStep() {
    if (!stepsContainer) return;
    const index = stepsContainer.children.length + 1;

    const stepDiv = document.createElement('div');
    stepDiv.className = 'project-step';
    stepDiv.innerHTML = html`
        <h4 style="margin-bottom:10px;display:inline-block;background:#333;color:white;padding:5px 10px;border-radius:20px;font-size:0.9rem">Bước ${index}</h4>
        <label style="display:block;font-size:0.9rem;margin-bottom:5px;color:#666">Ảnh minh họa (nếu có):</label>
        <div class="step-image-upload-zone" data-step="${index}">
            <div class="step-upload-content">
                <i class="ri-image-add-line"></i>
                <p>Kéo thả ảnh vào đây hoặc click để chọn</p>
                <small>Hoặc Ctrl+V để dán ảnh</small>
            </div>
            <img class="step-image-preview hidden" alt="Preview">
            <button type="button" class="remove-step-image-btn hidden">
                <i class="ri-close-circle-fill"></i>
            </button>
        </div>
        <input type="file" class="hidden step-imageFile" accept="image/*">
        <textarea class="post-input step-description" placeholder="Mô tả chi tiết..."></textarea>
        ${raw(index > 1 ? '<button class="remove-step-btn" type="button"><i class="ri-close-line"></i></button>' : '')}`;

    stepsContainer.appendChild(stepDiv);
    setupStepImageUpload(stepDiv);

    stepDiv.querySelector('.remove-step-btn')?.addEventListener('click', () => {
        stepDiv.remove();
        renumberSteps();
    });
}

function renumberSteps() {
    stepsContainer.querySelectorAll('.project-step').forEach((step, i) => {
        step.querySelector('h4').textContent = `Bước ${i + 1}`;
        step.querySelector('.step-image-upload-zone').dataset.step = i + 1;
    });
}

function setupStepImageUpload(stepDiv) {
    const uploadZone = stepDiv.querySelector('.step-image-upload-zone');
    const fileInput = stepDiv.querySelector('.step-imageFile');
    const preview = stepDiv.querySelector('.step-image-preview');
    const removeBtn = stepDiv.querySelector('.remove-step-image-btn');
    const uploadContent = stepDiv.querySelector('.step-upload-content');
    const textarea = stepDiv.querySelector('.step-description');

    uploadZone.addEventListener('click', (e) => {
        if (removeBtn.contains(e.target)) return;
        fileInput.click();
    });

    fileInput.addEventListener('change', (e) => {
        if (e.target.files[0]) handleStepImageFile(e.target.files[0], stepDiv);
    });

    uploadZone.addEventListener('dragover', (e) => {
        e.preventDefault();
        uploadZone.classList.add('drag-over');
    });
    uploadZone.addEventListener('dragleave', () => uploadZone.classList.remove('drag-over'));
    uploadZone.addEventListener('drop', (e) => {
        e.preventDefault();
        uploadZone.classList.remove('drag-over');
        handleStepImageFile(e.dataTransfer.files[0], stepDiv);
    });

    // Đánh dấu bước đang được soạn để handler dán ảnh biết nhắm vào bước nào.
    textarea.addEventListener('focus', () => { stepDiv.dataset.activeStep = 'true'; });
    textarea.addEventListener('blur', () => { delete stepDiv.dataset.activeStep; });

    removeBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        fileInput.value = '';
        preview.classList.add('hidden');
        removeBtn.classList.add('hidden');
        uploadContent.style.display = 'block';
    });
}

function handleStepImageFile(file, stepDiv) {
    const invalid = validateImageFile(file);
    if (invalid) return dialog.error(invalid);

    const fileInput = stepDiv.querySelector('.step-imageFile');
    const preview = stepDiv.querySelector('.step-image-preview');
    const removeBtn = stepDiv.querySelector('.remove-step-image-btn');
    const uploadContent = stepDiv.querySelector('.step-upload-content');

    // Gán file vào input để lúc submit đọc lại được từ một chỗ duy nhất.
    const dataTransfer = new DataTransfer();
    dataTransfer.items.add(file);
    fileInput.files = dataTransfer.files;

    const reader = new FileReader();
    reader.onload = (e) => {
        preview.src = e.target.result;
        preview.classList.remove('hidden');
        removeBtn.classList.remove('hidden');
        uploadContent.style.display = 'none';
    };
    reader.readAsDataURL(file);
}

/* ============================================================
   TẠO DỰ ÁN — DÁN ẢNH & ẢNH BÌA
   ============================================================ */

/**
 * Một handler dán ảnh duy nhất cho cả trang.
 * Bản trước có hai listener `paste` riêng biệt tranh nhau, nên dán vào một bước
 * lại đè luôn lên ảnh bìa. Giờ chỉ còn một nơi quyết định đích đến.
 */
document.addEventListener('paste', (e) => {
    const createView = $('createProjectView');
    if (!createView || createView.classList.contains('hidden')) return;

    const imageItem = Array.from(e.clipboardData.items).find((i) => i.type.startsWith('image/'));
    if (!imageItem) return;

    const file = imageItem.getAsFile();
    const activeStep = document.querySelector('.project-step[data-active-step="true"]');

    e.preventDefault();
    if (activeStep) handleStepImageFile(file, activeStep);
    else setThumbnail(file);
});

const thumbnailDropZone = $('thumbnailDropZone');
const thumbnailFileInput = $('projectThumbnailFile');
const thumbnailPreview = $('thumbnailPreview');
const removeThumbnailBtn = $('removeThumbnailBtn');

function setThumbnail(file) {
    const invalid = validateImageFile(file);
    if (invalid) return dialog.error(invalid);

    const dataTransfer = new DataTransfer();
    dataTransfer.items.add(file);
    thumbnailFileInput.files = dataTransfer.files;

    const reader = new FileReader();
    reader.onload = (e) => {
        thumbnailPreview.src = e.target.result;
        thumbnailPreview.classList.remove('hidden');
        removeThumbnailBtn.classList.remove('hidden');
        const dropContent = thumbnailDropZone.querySelector('.thumbnail-drop-content');
        if (dropContent) dropContent.style.display = 'none';
    };
    reader.readAsDataURL(file);
}

function clearThumbnail() {
    thumbnailPreview.src = '';
    thumbnailPreview.classList.add('hidden');
    removeThumbnailBtn.classList.add('hidden');
    thumbnailFileInput.value = '';
    const dropContent = thumbnailDropZone.querySelector('.thumbnail-drop-content');
    if (dropContent) dropContent.style.display = 'block';
}

if (thumbnailDropZone && thumbnailFileInput) {
    thumbnailDropZone.addEventListener('click', (e) => {
        if (e.target.closest('.remove-thumbnail-btn')) return;
        thumbnailFileInput.click();
    });

    thumbnailFileInput.addEventListener('change', (e) => {
        if (e.target.files[0]) setThumbnail(e.target.files[0]);
    });

    thumbnailDropZone.addEventListener('dragover', (e) => {
        e.preventDefault();
        thumbnailDropZone.classList.add('drag-over');
    });
    thumbnailDropZone.addEventListener('dragleave', () => thumbnailDropZone.classList.remove('drag-over'));
    thumbnailDropZone.addEventListener('drop', (e) => {
        e.preventDefault();
        thumbnailDropZone.classList.remove('drag-over');
        setThumbnail(e.dataTransfer.files[0]);
    });

    removeThumbnailBtn?.addEventListener('click', (e) => {
        e.stopPropagation();
        clearThumbnail();
    });
}

$('addStepBtn')?.addEventListener('click', addStep);

/* ============================================================
   TẠO DỰ ÁN — GỬI
   ============================================================ */

$('submitProjectBtn')?.addEventListener('click', async () => {
    if (!(await requireAuth())) return;

    const btn = $('submitProjectBtn');
    const restore = setButtonLoading(btn, '<i class="ri-loader-4-line spin-icon"></i> Đang tải ảnh lên...');

    try {
        const name = $('projectName').value.trim();
        const thumbFile = $('projectThumbnailFile').files[0];

        if (!name) throw new Error('Thiếu tên dự án!');
        if (!thumbFile) throw new Error('Thiếu ảnh bìa!');
        if (currentSelectedMaterials.length === 0) throw new Error('Vui lòng thêm ít nhất 1 loại vật liệu chính!');

        const { materials, materials_display } = buildMaterials(
            currentSelectedMaterials,
            $('projectMaterialsOther').value
        );

        const imageUrl = await uploadImage(thumbFile);

        btn.innerHTML = '<i class="ri-loader-4-line spin-icon"></i> Đang tải ảnh các bước...';
        const steps = await collectSteps();

        btn.innerHTML = '<i class="ri-upload-cloud-line"></i> Đang lưu bài viết...';
        // Hỏi server chứ không so email: rules chỉ cho gắn tích xanh / dựng bài
        // hệ thống khi custom claim là admin. So email ở client sẽ lệch với thứ
        // rules thật sự cho phép — bài bị từ chối mà không hiểu vì sao.
        const isAdmin = await isRealAdmin();

        const projectRef = await addDoc(collection(db, 'projects'), buildProject({
            title: name,
            summary: $('projectDescription').value.trim(),
            imageUrl,
            difficulty: $('projectDifficulty').value,
            timeMinutes: parseInt($('projectTime').value, 10) || 15,
            field: $('projectField').value,
            materials,
            materialsDisplay: materials_display,
            steps,
            authorId: currentUser.uid,
            authorName: currentUser.displayName,
            authorAvatar: currentUser.photoURL,
            isAdmin
        }));

        await awardXp('project_created', projectRef.id)
            .catch((e) => console.warn('Chưa cộng được XP:', e));

        resetProjectForm();
        await loadFeed();
        window.switchTab('feed');
        dialog.success(isAdmin
            ? 'Đã đăng bài với quyền Admin (Tích xanh)! +5 XP'
            : 'Đăng bài thành công! +5 XP');
    } catch (error) {
        console.error('Lỗi đăng dự án:', error);
        dialog.error(error.message);
    } finally {
        restore();
    }
});

async function collectSteps() {
    const stepElements = stepsContainer.querySelectorAll('.project-step');
    const steps = [];

    for (const [i, el] of stepElements.entries()) {
        const fileInput = el.querySelector('.step-imageFile');
        steps.push({
            order: i + 1,
            image: fileInput.files.length ? await uploadImage(fileInput.files[0]) : '',
            text: el.querySelector('.step-description').value
        });
    }
    return steps;
}

function resetProjectForm() {
    $('projectName').value = '';
    $('projectDescription').value = '';
    $('projectMaterialsOther').value = '';
    clearThumbnail();
    currentSelectedMaterials = [];
    renderSelectedMaterials();
    stepsContainer.innerHTML = '';
    addStep();
}

/* ============================================================
   HỒ SƠ
   ============================================================ */

async function loadProfile() {
    if (!currentUser) return;

    try {
        const snap = await getDoc(doc(db, 'users', currentUser.uid));
        const data = snap.data() || {};
        const xp = data.xp || 0;

        const avatar = avatarUrl(data.displayName, data.photoURL);
        $('myAvatar').src = avatar;
        $('profileAvatar').src = avatar;
        $('myName').textContent = data.displayName || 'Người dùng';
        $('profileName').textContent = data.displayName || 'Người dùng';
        $('myLevel').textContent = Math.floor(xp / 100) + 1;
        $('myPoints').textContent = `${xp} XP`;
        $('xpBar').style.width = `${xp % 100}%`;

        if (data.coverPhotoURL) {
            $('profileCoverBg').style.backgroundImage = `url('${encodeURI(data.coverPhotoURL)}')`;
        }
        if (data.tagline) $('profileTagline').textContent = data.tagline;

        await loadMyPosts();
    } catch (error) {
        console.error('Lỗi tải hồ sơ:', error);
    }
}

async function loadMyPosts() {
    const list = $('myPostList');

    try {
        const [projectsSnap, postsSnap] = await Promise.all([
            getDocs(query(collection(db, 'projects'), where('status', '==', 'approved'))),
            getDocs(query(collection(db, 'posts'), where('status', '==', 'approved')))
        ]);

        const myItems = [
            ...projectsSnap.docs.map((d) => normalizeProject(d.id, d.data())),
            ...postsSnap.docs.map((d) => normalizePost(d.id, d.data()))
        ].filter((item) => item.author_id === currentUser.uid).sort(byNewest);

        $('statPosts').textContent = myItems.length;
        $('statLikes').textContent = myItems.reduce((sum, i) => sum + i.like_count, 0);
        $('statExecutions').textContent = myItems.reduce((sum, i) => sum + i.executions, 0);

        if (!list) return;

        if (myItems.length === 0) {
            list.innerHTML = `
                <div class="empty-projects-state">
                    <i class="ri-folder-open-line"></i>
                    <p>Bạn chưa có dự án nào</p>
                    <button class="auth-btn" id="createFirstProjectBtn" style="margin-top:var(--s4)">
                        <i class="ri-add-circle-line"></i> Tạo dự án đầu tiên
                    </button>
                </div>`;
            $('createFirstProjectBtn').addEventListener('click', () => window.switchTab('create'));
            return;
        }

        list.innerHTML = myItems.map(renderMyPostCard).join('');
    } catch (error) {
        console.error('Lỗi tải bài viết cá nhân:', error);
        if (list) {
            list.innerHTML = html`
                <div style="text-align:center;padding:40px;color:#e74c3c">
                    <i class="ri-error-warning-line" style="font-size:3rem;margin-bottom:10px"></i>
                    <p>Lỗi khi tải bài viết: ${error.message}</p>
                </div>`;
        }
    }
}

const DIFFICULTY_CLASS = {
    'Dễ': 'difficulty-easy',
    'Trung bình': 'difficulty-medium',
    'Khó': 'difficulty-hard'
};

const PLACEHOLDER_IMAGE = 'https://placehold.co/400x250/e2e8f0/94a3b8?text=Chưa+có+ảnh';

function renderMyPostCard(item) {
    const isQuickPost = item.kind === 'quick_post';
    const image = item.image_url || PLACEHOLDER_IMAGE;

    const badge = isQuickPost
        ? html`<div class="project-badge" style="background:var(--primary)">Chia sẻ</div>`
        : html`<div class="project-badge ${DIFFICULTY_CLASS[item.difficulty] || 'difficulty-medium'}">${item.difficulty}</div>`;

    const meta = isQuickPost
        ? html`<span><i class="ri-calendar-line"></i> ${formatDate(item.created_at)}</span>`
        : html`<span><i class="ri-time-line"></i> ${item.time_minutes} phút</span>
               <span><i class="ri-calendar-line"></i> ${formatDate(item.created_at)}</span>`;

    return html`
        <div class="my-project-card" data-id="${item.id}" data-kind="${item.kind}">
            <div class="my-project-thumbnail" style="background-image:url('${encodeURI(image)}')">
                ${raw(badge)}
            </div>
            <div class="my-project-content">
                <h4 class="my-project-title">${item.title}</h4>
                <p class="my-project-desc">${item.summary || 'Không có mô tả'}</p>

                <div class="my-project-meta">${raw(meta)}</div>

                <div class="my-project-stats">
                    <div class="project-stat-item">
                        <i class="ri-heart-3-fill"></i><span>${item.like_count}</span>
                    </div>
                    ${raw(isQuickPost ? '' : html`
                        <div class="project-stat-item">
                            <i class="ri-checkbox-circle-fill"></i><span>${item.executions}</span>
                        </div>`)}
                </div>

                ${raw(isQuickPost ? '' : html`
                    <div class="my-project-actions">
                        <button class="btn-action" data-action="view">
                            <i class="ri-eye-line"></i> Xem
                        </button>
                    </div>`)}
            </div>
        </div>`;
}

/* ============================================================
   CHỈNH SỬA HỒ SƠ
   ============================================================ */

window.openEditProfile = async () => {
    if (!currentUser) return;
    const snap = await getDoc(doc(db, 'users', currentUser.uid));
    const data = snap.data() || {};
    $('editName').value = data.displayName || '';
    $('editTagline').value = data.tagline || '';
    $('editProfileModal').classList.remove('hidden');
};

window.closeEditModal = () => $('editProfileModal').classList.add('hidden');

window.saveProfile = async () => {
    const newName = $('editName').value.trim();
    if (!newName) return dialog.error('Vui lòng nhập tên hiển thị!');

    try {
        await updateMyProfile({ displayName: newName });
        window.closeEditModal();
        await loadProfile();
        dialog.success('Đã cập nhật hồ sơ thành công! ✨');
    } catch (error) {
        console.error('Lỗi cập nhật hồ sơ:', error);
        dialog.error(error.message);
    }
};

window.uploadCoverPhoto = async (event) => {
    const file = event.target.files[0];
    if (!file) return;

    const invalid = validateImageFile(file);
    if (invalid) {
        event.target.value = '';
        return dialog.error(invalid);
    }

    const coverDiv = $('profileCoverBg');
    const originalBg = coverDiv.style.backgroundImage;

    const overlay = document.createElement('div');
    overlay.style.cssText = 'position:absolute;inset:0;display:flex;align-items:center;justify-content:center;background:rgba(0,0,0,0.5);color:white;font-size:1.2rem;font-weight:600;z-index:10';
    overlay.innerHTML = '<i class="ri-loader-4-line spin-icon" style="margin-right:10px"></i> Đang tải ảnh lên...';
    coverDiv.appendChild(overlay);
    coverDiv.style.pointerEvents = 'none';

    try {
        const imageUrl = await uploadImage(file);
        await updateMyProfile({ coverPhotoURL: imageUrl });

        coverDiv.style.backgroundImage = `url('${encodeURI(imageUrl)}')`;
        coverDiv.style.backgroundSize = 'cover';
        coverDiv.style.backgroundPosition = 'center';
        dialog.success('Đã cập nhật ảnh bìa thành công! ✨');
    } catch (error) {
        console.error('Lỗi tải ảnh bìa:', error);
        coverDiv.style.backgroundImage = originalBg;
        dialog.error(error.message);
    } finally {
        overlay.remove();
        coverDiv.style.pointerEvents = 'auto';
        event.target.value = '';
    }
};

/* ============================================================
   BẢNG XẾP HẠNG
   ============================================================ */

async function loadLeaderboard() {
    const lb = $('leaderboardList');
    if (!lb) return;
    try {
        const result = await fetchLeaderboard();
        const users = (result.top || []).slice(0, 5);
        if (!users.length) return;
        lb.innerHTML = users.map((u, index) => html`
            <div class="leaderboard-item">
                <div class="rank-badge rank-${index + 1}">${index + 1}</div>
                <img src="${avatarUrl(u.ten_hien_thi, '')}" class="user-avatar-lb" alt="">
                <span class="leaderboard-name">${u.ten_hien_thi || 'Người dùng'}</span>
                <span class="leaderboard-xp">${u.xp_total || 0} XP</span>
            </div>`).join('');
    } catch (error) {
        console.error('Lỗi tải bảng xếp hạng:', error);
        lb.innerHTML = '<p class="sub">Chưa tải được bảng xếp hạng.</p>';
    }
}

/* ============================================================
   SIDEBAR DI ĐỘNG
   ============================================================ */

window.toggleMobileSidebar = (side) => {
    const leftSidebar = $('mobileLeftSidebar');
    const rightSidebar = $('mobileRightSidebar');

    $('mobileSidebarOverlay').classList.remove('hidden');

    if (side === 'left') {
        leftSidebar.classList.remove('hidden');
        rightSidebar.classList.add('hidden');
        // Nhân bản thẻ người dùng ở desktop sang bản di động.
        const desktopCard = $('leftUserCard');
        const mobileCard = $('mobileUserCard');
        if (currentUser && desktopCard && mobileCard) mobileCard.innerHTML = desktopCard.innerHTML;
    } else {
        rightSidebar.classList.remove('hidden');
        leftSidebar.classList.add('hidden');
        const desktopLb = $('leaderboardList');
        const mobileLb = $('mobileLeaderboardList');
        if (desktopLb && mobileLb) mobileLb.innerHTML = desktopLb.innerHTML;
    }

    document.body.style.overflow = 'hidden';
};

window.closeMobileSidebars = () => {
    $('mobileSidebarOverlay').classList.add('hidden');
    $('mobileLeftSidebar').classList.add('hidden');
    $('mobileRightSidebar').classList.add('hidden');
    document.body.style.overflow = 'auto';
};

/* ============================================================
   TỰ ẨN THANH ĐIỀU HƯỚNG KHI CUỘN (DI ĐỘNG)
   ============================================================ */

const mobileNav = document.querySelector('.mobile-bottom-nav');
let lastScrollTop = 0;
let scrollTimeout;

window.addEventListener('scroll', () => {
    if (window.innerWidth > 768 || !mobileNav) return;

    const scrollTop = window.pageYOffset || document.documentElement.scrollTop;
    clearTimeout(scrollTimeout);

    // Cuộn xuống thì ẩn, cuộn lên thì hiện lại.
    if (scrollTop > lastScrollTop && scrollTop > 100) mobileNav.classList.add('nav-hidden');
    else mobileNav.classList.remove('nav-hidden');

    lastScrollTop = Math.max(scrollTop, 0);

    // Ngừng cuộn 1 giây thì luôn hiện lại thanh nav.
    scrollTimeout = setTimeout(() => mobileNav.classList.remove('nav-hidden'), 1000);
}, { passive: true });

/* ============================================================
   NHẬN DỮ LIỆU TỪ MODULE DETECT
   ============================================================ */

/**
 * Khi người dùng bấm "Em đã làm xong!" ở detect/, họ được đưa sang đây kèm
 * ?action=share và tên dự án nằm trong sessionStorage.
 */
function handleShareHandoff() {
    if (new URLSearchParams(window.location.search).get('action') !== 'share') return;

    const stored = sessionStorage.getItem('completedProject');
    if (!stored) return;

    sessionStorage.removeItem('completedProject');
    window.history.replaceState({}, document.title, window.location.pathname);

    if (!currentUser) return;

    try {
        const { projectName } = JSON.parse(stored);
        window.switchTab('quickPost');
        $('quickPostCaption').value =
            `🎉 Tôi vừa hoàn thành dự án "${projectName}"! Cảm ơn Restem đã giúp tôi học và sáng tạo! 🌱`;

        // Tự chọn sẵn các thẻ phù hợp.
        for (const tag of ['Tái chế', 'Sáng tạo']) {
            const btn = Array.from(document.querySelectorAll('.tag-btn'))
                .find((b) => b.textContent.includes(tag));
            if (btn && !quickPostSelectedTags.includes(tag)) {
                btn.classList.add('active');
                quickPostSelectedTags.push(tag);
            }
        }
    } catch (error) {
        console.error('Không đọc được dữ liệu bàn giao từ detect:', error);
    }
}
