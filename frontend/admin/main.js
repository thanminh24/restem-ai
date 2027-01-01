/* =========================================
   ReSTEM AI — Bảng Điều Khiển Admin
   =========================================
   Quản lý users / projects / posts và tạo dự án hệ thống.

   Việc chặn quyền admin ở đây chỉ để TRẢI NGHIỆM (ẩn dashboard với người lạ).
   Ranh giới thật là isAdmin() trong firestore.rules — người không phải admin có
   thể mở được DOM này nhưng mọi thao tác ghi sẽ bị rules từ chối.
   ========================================= */

import {
    auth, db,
    GoogleAuthProvider, signInWithPopup, onAuthStateChanged, signOut,
    collection, doc, addDoc, updateDoc, deleteDoc, getDocs,
    query, orderBy, limit, serverTimestamp
} from '../shared/firebase.js';

import { STANDARD_MATERIALS } from '../shared/constants.js';
import { deactivateUser, isRealAdmin, fetchAdminUsers, setUserRole, ApiError } from '../shared/api.js';
import { uploadImage, validateImageFile } from '../shared/imgbb.js';
import { dialog } from '../shared/dialog.js';
import { $, html, raw, escapeHtml, formatDate, formatRelativeTime, setButtonLoading } from '../shared/dom.js';
import { normalizeProject, normalizePost, buildProject, toMillis, byNewest } from '../shared/schema.js';

/* ============================================================
   TRẠNG THÁI
   ============================================================ */

let currentUser = null;
let currentSelectedMaterials = [];
let thumbnailFile = null;

const GOOGLE_ICON_SVG = `
    <svg width="18" height="18" viewBox="0 0 18 18" xmlns="http://www.w3.org/2000/svg">
        <path fill="#4285F4" d="M17.64 9.2c0-.637-.057-1.251-.164-1.84H9v3.481h4.844c-.209 1.125-.843 2.078-1.796 2.717v2.258h2.908c1.702-1.567 2.684-3.874 2.684-6.615z"/>
        <path fill="#34A853" d="M9 18c2.43 0 4.467-.806 5.956-2.184l-2.908-2.258c-.806.54-1.837.86-3.048.86-2.344 0-4.328-1.584-5.036-3.711H.957v2.332C2.438 15.983 5.482 18 9 18z"/>
        <path fill="#FBBC05" d="M3.964 10.707c-.18-.54-.282-1.117-.282-1.707 0-.593.102-1.17.282-1.709V4.958H.957C.347 6.173 0 7.548 0 9c0 1.452.348 2.827.957 4.042l3.007-2.335z"/>
        <path fill="#EA4335" d="M9 3.58c1.321 0 2.508.454 3.44 1.345l2.582-2.58C13.463.891 11.426 0 9 0 5.482 0 2.438 2.017.957 4.958L3.964 7.29C4.672 5.163 6.656 3.58 9 3.58z"/>
    </svg>`;
const GOOGLE_BTN_LABEL = `${GOOGLE_ICON_SVG} Đăng nhập với Google`;

/* ============================================================
   XÁC THỰC
   ============================================================ */

// Quyền admin do SERVER xác nhận (custom claim `role`), không so email trong JS.
// Danh sách email ở client ai cũng sửa được bằng DevTools; nó chỉ ẩn nút, không
// chặn được gì. Ranh giới thật là /admin/* trả 403 cho người không phải admin.
onAuthStateChanged(auth, async (user) => {
    // Probe hỏng (mạng/máy chủ) thì coi như KHÔNG phải admin: thà chặn nhầm
    // người thật còn hơn mở nhầm cho người lạ. Báo rõ thay vì để promise vỡ
    // âm thầm khiến trang đứng im không nói gì.
    let laAdmin = false;
    if (user) {
        try {
            laAdmin = await isRealAdmin();
        } catch (e) {
            console.error(e);
            showToast('Chưa kiểm tra được quyền admin — thử lại sau nhé.', 'error');
            laAdmin = false;
        }
    }
    if (user && laAdmin) {
        currentUser = user;
        showDashboard();
        loadDashboard();
    } else if (user) {
        // Không đăng xuất (tránh làm rớt phiên ở các trang khác cùng tài khoản),
        // chỉ đưa ra trang chủ.
        currentUser = null;
        showToast('Bạn không có quyền truy cập admin!', 'error');
        setTimeout(() => { window.location.href = '../index.html'; }, 1500);
    } else {
        currentUser = null;
        showLogin();
    }
});

$('googleSignInBtn').addEventListener('click', async () => {
    const btn = $('googleSignInBtn');
    const restore = setButtonLoading(btn, '<i class="ri-loader-4-line"></i> Đang đăng nhập...');
    try {
        await signInWithPopup(auth, new GoogleAuthProvider());
        const laAdmin = await isRealAdmin().catch(() => false);
        if (!laAdmin) {
            await signOut(auth);
            showToast('Tài khoản này không có quyền admin!', 'error');
            restore();
        }
        // Nếu là admin, onAuthStateChanged sẽ chuyển sang dashboard.
    } catch (error) {
        console.error('Lỗi đăng nhập:', error);
        showToast('Lỗi đăng nhập: ' + error.message, 'error');
        restore();
    }
    btn.innerHTML = GOOGLE_BTN_LABEL;
});

$('logoutBtn').addEventListener('click', async () => {
    try {
        await signOut(auth);
        showToast('Đã đăng xuất', 'success');
    } catch (error) {
        console.error('Lỗi đăng xuất:', error);
        showToast('Lỗi đăng xuất', 'error');
    }
});

function showLogin() {
    $('loginScreen').classList.remove('hidden');
    $('adminDashboard').classList.add('hidden');
}

function showDashboard() {
    $('loginScreen').classList.add('hidden');
    $('adminDashboard').classList.remove('hidden');
    $('menuToggle')?.classList.remove('hidden');
    if (currentUser) {
        $('adminName').textContent = currentUser.displayName || currentUser.email;
        $('adminEmail').textContent = currentUser.email;
    }
}

/* ============================================================
   ĐIỀU HƯỚNG
   ============================================================ */

const SECTION_TITLES = {
    overview: 'Tổng quan',
    users: 'Quản lý người dùng',
    projects: 'Quản lý dự án',
    posts: 'Quản lý bài viết',
    'add-project': 'Thêm dự án hệ thống'
};

const SECTION_LOADERS = { users: loadUsers, projects: loadProjects, posts: loadPosts };

document.querySelectorAll('.nav-item').forEach((item) => {
    item.addEventListener('click', (e) => {
        e.preventDefault();
        const sectionId = item.dataset.section;

        document.querySelectorAll('.nav-item').forEach((n) => n.classList.remove('active'));
        item.classList.add('active');

        document.querySelectorAll('.content-section').forEach((s) => s.classList.remove('active'));
        $(`section-${sectionId}`).classList.add('active');

        $('sectionTitle').textContent = SECTION_TITLES[sectionId];
        SECTION_LOADERS[sectionId]?.();
    });
});

$('refreshBtn').addEventListener('click', () => {
    const active = document.querySelector('.nav-item.active').dataset.section;
    if (active === 'overview') loadDashboard();
    else SECTION_LOADERS[active]?.();
    showToast('Đã làm mới dữ liệu', 'success');
});

/* ============================================================
   TỔNG QUAN
   ============================================================ */

async function loadDashboard() {
    try {
        await Promise.all([loadStats(), loadRecentActivity()]);
    } catch (error) {
        console.error('Lỗi tải tổng quan:', error);
        showToast('Lỗi khi tải dữ liệu', 'error');
    }
}

async function loadStats() {
    try {
        const [adminUsers, projects, posts] = await Promise.all([
            fetchAdminUsers(1000).catch(() => ({ users: [] })),
            getDocs(collection(db, 'projects')),
            getDocs(collection(db, 'posts'))
        ]);

        $('totalUsers').textContent = (adminUsers.users || []).length;
        $('totalProjects').textContent = projects.size;
        $('totalPosts').textContent = posts.size;

        const isPending = (d) => (d.data().status || 'approved') === 'pending';
        $('totalPending').textContent =
            projects.docs.filter(isPending).length + posts.docs.filter(isPending).length;
    } catch (error) {
        console.error('Lỗi tải thống kê:', error);
    }
}

async function loadRecentActivity() {
    const container = $('recentActivity');
    container.innerHTML = '<p style="color:#6b7280;text-align:center;padding:2rem">Đang tải...</p>';

    try {
        const [projectsSnap, postsSnap] = await Promise.all([
            getDocs(query(collection(db, 'projects'), orderBy('created_at', 'desc'), limit(5))),
            getDocs(query(collection(db, 'posts'), orderBy('created_at', 'desc'), limit(5)))
        ]);

        const activities = [
            ...projectsSnap.docs.map((d) => ({
                type: 'project', text: `Dự án mới: ${d.data().title || ''}`, time: toMillis(d.data().created_at)
            })),
            ...postsSnap.docs.map((d) => ({
                type: 'post', text: `Bài viết mới: ${d.data().title || ''}`, time: toMillis(d.data().created_at)
            }))
        ].sort((a, b) => (b.time || 0) - (a.time || 0)).slice(0, 10);

        if (activities.length === 0) {
            container.innerHTML = '<p style="color:#6b7280;text-align:center;padding:2rem">Chưa có hoạt động nào</p>';
            return;
        }

        container.innerHTML = activities.map((a) => html`
            <div class="activity-item">
                <div class="activity-icon">
                    <i class="${a.type === 'project' ? 'ri-recycle-line' : 'ri-article-line'}"></i>
                </div>
                <div class="activity-content">
                    <div class="activity-title">${a.text}</div>
                    <div class="activity-time">${formatRelativeTime(a.time)}</div>
                </div>
            </div>`).join('');
    } catch (error) {
        console.error('Lỗi tải hoạt động:', error);
        container.innerHTML = '<p style="color:#ef4444;text-align:center;padding:2rem">Lỗi khi tải hoạt động</p>';
    }
}

/* ============================================================
   NGƯỜI DÙNG
   ============================================================ */

async function loadUsers() {
    const tbody = $('usersTableBody');
    tbody.innerHTML = rowMessage(6, 'Đang tải...');

    try {
        // Roles live in Firebase Auth custom claims — only GET /admin/users
        // returns them. Direct Firestore `users` reads miss claim role and can
        // drift from the Auth user directory.
        const envelope = await fetchAdminUsers(500);
        const users = envelope?.users || [];
        if (!users.length) return void (tbody.innerHTML = rowMessage(6, 'Chưa có người dùng nào'));

        tbody.innerHTML = users.map((u) => {
            const deactivated = Boolean(u.disabled);
            const role = u.role || 'student';
            return html`
                <tr>
                    <td><strong>${u.display_name || 'Chưa đặt tên'}</strong></td>
                    <td>${u.email || '—'}</td>
                    <td>
                        <select class="filter-select role-select" data-uid="${u.uid}" ${raw(deactivated ? 'disabled' : '')}>
                            ${['student', 'teacher', 'content', 'reviewer', 'admin'].map((r) => raw(
                                `<option value="${r}" ${r === role ? 'selected' : ''}>${r}</option>`,
                            )).join('')}
                        </select>
                    </td>
                    <td>—</td>
                    <td><span class="status-badge ${deactivated ? 'inactive' : 'active'}">
                        <i class="${deactivated ? 'ri-forbid-2-fill' : 'ri-checkbox-circle-fill'}"></i>
                        ${deactivated ? 'Đã vô hiệu hóa' : 'Hoạt động'}
                    </span></td>
                    <td>
                        <div class="table-actions">
                            <button class="btn-icon delete" data-action="delete-user" data-id="${u.uid}"
                                title="${deactivated ? 'Tài khoản đã vô hiệu hóa' : 'Vô hiệu hóa'}"
                                ${raw(deactivated ? 'disabled' : '')}>
                                <i class="ri-delete-bin-line"></i>
                            </button>
                        </div>
                    </td>
                </tr>`;
        }).join('');

        tbody.querySelectorAll('.role-select').forEach((sel) => {
            sel.addEventListener('change', async () => {
                const uid = sel.getAttribute('data-uid');
                const next = sel.value;
                sel.disabled = true;
                try {
                    await setUserRole(uid, next);
                    showToast(`Đã gán vai ${next}.`, 'success');
                } catch (error) {
                    console.error(error);
                    showToast(
                        error instanceof ApiError
                            ? (error.detail || error.message)
                            : 'Không đổi được vai trò',
                        'error',
                    );
                    await loadUsers();
                } finally {
                    sel.disabled = false;
                }
            });
        });
    } catch (error) {
        console.error('Lỗi tải người dùng:', error);
        tbody.innerHTML = rowMessage(6, 'Lỗi khi tải dữ liệu', '#ef4444');
    }
}

async function deleteUser(userId) {
    const ok = await dialog.danger('Tài khoản sẽ bị vô hiệu hóa và có thể khôi phục sau. Tiếp tục?', 'Vô hiệu hóa người dùng');
    if (!ok) return;
    try {
        await deactivateUser(userId);
        showToast('Đã vô hiệu hóa tài khoản.');
        await loadUsers();
    } catch (error) {
        console.error('Lỗi xóa người dùng:', error);
        showToast(error?.message || 'Không thể vô hiệu hóa người dùng', 'error');
    }
}

/* ============================================================
   DỰ ÁN
   ============================================================ */

async function loadProjects() {
    const tbody = $('projectsTableBody');
    tbody.innerHTML = rowMessage(6, 'Đang tải...');

    try {
        const snap = await getDocs(collection(db, 'projects'));
        if (snap.empty) return void (tbody.innerHTML = rowMessage(6, 'Chưa có dự án nào'));

        const projects = snap.docs.map((d) => normalizeProject(d.id, d.data())).sort(byNewest);
        tbody.innerHTML = projects.map((p) => contentRow(p, p.type === 'system' ? 'Hệ thống' : 'Cộng đồng')).join('');
    } catch (error) {
        console.error('Lỗi tải dự án:', error);
        tbody.innerHTML = rowMessage(6, 'Lỗi khi tải dữ liệu', '#ef4444');
    }
}

/* ============================================================
   BÀI VIẾT
   ============================================================ */

async function loadPosts() {
    const tbody = $('postsTableBody');
    tbody.innerHTML = rowMessage(6, 'Đang tải...');

    try {
        const snap = await getDocs(collection(db, 'posts'));
        if (snap.empty) return void (tbody.innerHTML = rowMessage(6, 'Chưa có bài viết nào'));

        const posts = snap.docs.map((d) => normalizePost(d.id, d.data())).sort(byNewest);
        tbody.innerHTML = posts.map((p) => contentRow(p, 'Chia sẻ')).join('');
    } catch (error) {
        console.error('Lỗi tải bài viết:', error);
        tbody.innerHTML = rowMessage(6, 'Lỗi khi tải dữ liệu', '#ef4444');
    }
}

/* ============================================================
   HÀNG BẢNG DÙNG CHUNG (projects + posts)
   ============================================================ */

const STATUS_TEXT = { approved: 'Đã duyệt', pending: 'Chờ duyệt', rejected: 'Từ chối' };
const STATUS_ICON = { approved: 'checkbox-circle', pending: 'time', rejected: 'close-circle' };

/** Một hàng cho bài/dự án, đã chuẩn hoá nên hiển thị đúng bất kể dữ liệu cũ hay mới. */
function contentRow(item, sourceLabel) {
    const status = item.status || 'approved';
    return html`
        <tr data-id="${item.id}" data-kind="${item.kind}">
            <td><strong>${item.title}</strong></td>
            <td>${item.author_name}</td>
            <td><span class="status-badge ${item.type === 'system' ? 'approved' : 'pending'}">${sourceLabel}</span></td>
            <td>${formatDate(item.created_at)}</td>
            <td>
                <span class="status-badge ${status}">
                    <i class="ri-${STATUS_ICON[status] || 'time'}-fill"></i> ${STATUS_TEXT[status] || 'Chờ duyệt'}
                </span>
            </td>
            <td>
                <div class="table-actions">
                    ${status !== 'approved'
                        ? `<button class="btn-icon approve" data-action="approve" title="Duyệt"><i class="ri-check-line"></i></button>`
                        : ''}
                    ${status !== 'rejected'
                        ? `<button class="btn-icon reject" data-action="reject" title="Từ chối"><i class="ri-close-line"></i></button>`
                        : ''}
                    <button class="btn-icon delete" data-action="delete" title="Xóa"><i class="ri-delete-bin-line"></i></button>
                </div>
            </td>
        </tr>`;
}

function rowMessage(cols, text, color = '#6b7280') {
    return html`<tr><td colspan="${cols}" style="text-align:center;padding:2rem;color:${color}">${text}</td></tr>`;
}

/** Một listener xử lý mọi nút duyệt/từ chối/xoá ở cả bảng dự án lẫn bài viết. */
document.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-action]');
    if (!btn) return;

    if (btn.dataset.action === 'delete-user') return void deleteUser(btn.dataset.id);

    const row = btn.closest('tr[data-id]');
    if (!row) return;

    const { id, kind } = row.dataset;
    const collectionName = kind === 'quick_post' ? 'posts' : 'projects';

    if (btn.dataset.action === 'approve') return void moderate(collectionName, id, 'approved');
    if (btn.dataset.action === 'reject') return void rejectContent(collectionName, id);
    if (btn.dataset.action === 'delete') return void deleteContent(collectionName, id);
});

async function moderate(collectionName, id, status, extra = {}) {
    try {
        await updateDoc(doc(db, collectionName, id), {
            status,
            moderated_at: serverTimestamp(),
            moderated_by: currentUser?.email || 'admin',
            ...extra
        });
        showToast(status === 'approved' ? 'Đã duyệt' : 'Đã từ chối', 'success');
        refreshCurrentContentTable(collectionName);
        loadStats();
    } catch (error) {
        console.error('Lỗi kiểm duyệt:', error);
        showToast('Thao tác thất bại', 'error');
    }
}

async function rejectContent(collectionName, id) {
    const reason = await promptText('Lý do từ chối (tùy chọn):');
    if (reason === null) return;
    moderate(collectionName, id, 'rejected', { reject_reason: reason });
}

async function deleteContent(collectionName, id) {
    const ok = await dialog.danger(
        collectionName === 'posts' ? 'Bạn có chắc muốn xóa bài viết này?' : 'Bạn có chắc muốn xóa dự án này?',
        'Xoá nội dung'
    );
    if (!ok) return;
    try {
        await deleteDoc(doc(db, collectionName, id));
        showToast('Đã xóa', 'success');
        refreshCurrentContentTable(collectionName);
        loadStats();
    } catch (error) {
        console.error('Lỗi xóa:', error);
        showToast('Lỗi khi xóa', 'error');
    }
}

const refreshCurrentContentTable = (collectionName) => (collectionName === 'posts' ? loadPosts() : loadProjects());

/* ============================================================
   TÌM KIẾM & LỌC BẢNG
   ============================================================ */

function wireTableSearch(inputId, tbodyId) {
    $(inputId).addEventListener('input', (e) => {
        const term = e.target.value.toLowerCase();
        document.querySelectorAll(`#${tbodyId} tr`).forEach((row) => {
            row.style.display = row.textContent.toLowerCase().includes(term) ? '' : 'none';
        });
    });
}

function wireStatusFilter(selectId, tbodyId) {
    $(selectId).addEventListener('change', (e) => {
        const status = e.target.value;
        document.querySelectorAll(`#${tbodyId} tr`).forEach((row) => {
            if (status === 'all') { row.style.display = ''; return; }
            const badge = row.querySelector('.status-badge:last-of-type');
            const text = badge?.textContent.trim().toLowerCase() || '';
            row.style.display = text.includes((STATUS_TEXT[status] || '').toLowerCase()) ? '' : 'none';
        });
    });
}

wireTableSearch('searchUsers', 'usersTableBody');
wireTableSearch('searchProjects', 'projectsTableBody');
wireTableSearch('searchPosts', 'postsTableBody');
wireStatusFilter('filterProjectStatus', 'projectsTableBody');
wireStatusFilter('filterPostStatus', 'postsTableBody');

/* ============================================================
   THÊM DỰ ÁN HỆ THỐNG
   ============================================================ */

function initMaterialSelector() {
    $('materialSelect').innerHTML = STANDARD_MATERIALS
        .map((m) => html`<option value="${m.key}">${m.label}</option>`).join('');
}

$('btnAddMaterial').addEventListener('click', () => {
    const select = $('materialSelect');
    const key = select.value;
    const label = select.options[select.selectedIndex].text;
    const qty = parseInt($('materialQty').value, 10);

    if (!Number.isFinite(qty) || qty <= 0) return showToast('Số lượng phải lớn hơn 0', 'error');

    const existing = currentSelectedMaterials.find((m) => m.key === key);
    if (existing) existing.qty += qty;
    else currentSelectedMaterials.push({ key, label, qty });

    $('materialQty').value = 1;
    renderSelectedMaterials();
});

function renderSelectedMaterials() {
    const container = $('selectedMaterialsList');
    if (currentSelectedMaterials.length === 0) {
        container.innerHTML = '<p class="empty-note">Chưa có vật liệu nào</p>';
        return;
    }
    container.innerHTML = currentSelectedMaterials.map((item, index) => html`
        <div class="material-item">
            <div><strong>${item.label}</strong> <span style="color:#0ea5e9">x${item.qty}</span></div>
            <button data-remove-material="${index}"><i class="ri-delete-bin-line"></i></button>
        </div>`).join('');

    container.querySelectorAll('[data-remove-material]').forEach((btn) => {
        btn.addEventListener('click', () => {
            currentSelectedMaterials.splice(Number(btn.dataset.removeMaterial), 1);
            renderSelectedMaterials();
        });
    });
}

/* ---------- Ảnh bìa ---------- */

function initThumbnailUpload() {
    const dropZone = $('thumbnailDropZone');
    const fileInput = $('projectThumbnailFile');
    const removeBtn = $('removeThumbnailBtn');

    dropZone.addEventListener('click', (e) => {
        if (removeBtn.contains(e.target)) return;
        fileInput.click();
    });
    fileInput.addEventListener('change', (e) => { if (e.target.files[0]) setThumbnail(e.target.files[0]); });

    dropZone.addEventListener('dragover', (e) => { e.preventDefault(); dropZone.style.borderColor = '#0ea5e9'; });
    dropZone.addEventListener('dragleave', () => { dropZone.style.borderColor = ''; });
    dropZone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropZone.style.borderColor = '';
        if (e.dataTransfer.files[0]) setThumbnail(e.dataTransfer.files[0]);
    });

    removeBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        thumbnailFile = null;
        $('thumbnailPreview').classList.add('hidden');
        removeBtn.classList.add('hidden');
        dropZone.querySelector('.upload-content').style.display = 'block';
        fileInput.value = '';
    });
}

function setThumbnail(file) {
    const invalid = validateImageFile(file);
    if (invalid) return showToast(invalid, 'error');

    thumbnailFile = file;
    const reader = new FileReader();
    reader.onload = (e) => {
        $('thumbnailPreview').src = e.target.result;
        $('thumbnailPreview').classList.remove('hidden');
        $('removeThumbnailBtn').classList.remove('hidden');
        $('thumbnailDropZone').querySelector('.upload-content').style.display = 'none';
    };
    reader.readAsDataURL(file);
}

/* ---------- Dán ảnh ---------- */

// Một handler duy nhất: dán vào textarea của bước -> ảnh bước đó, còn lại -> ảnh bìa.
document.addEventListener('paste', (e) => {
    if ($('section-add-project')?.classList.contains('active') !== true) return;

    const imageItem = Array.from(e.clipboardData.items).find((i) => i.type.startsWith('image/'));
    if (!imageItem) return;

    const file = imageItem.getAsFile();
    const stepDiv = document.activeElement?.closest?.('.form-section[data-step]');

    e.preventDefault();
    if (stepDiv) setStepImage(stepDiv, file);
    else setThumbnail(file);
});

/* ---------- Các bước ---------- */

$('addStepBtn').addEventListener('click', addStep);

function addStep() {
    const container = $('projectStepsContainer');
    const stepDiv = document.createElement('div');
    stepDiv.className = 'form-section';
    stepDiv.dataset.step = 'pending';               // số thứ tự thật do renumberSteps() gán
    stepDiv.innerHTML = html`
        <h3></h3>
        <div class="form-group">
            <label>Ảnh minh họa (tùy chọn)</label>
            <div class="upload-zone step-upload">
                <div class="upload-content">
                    <i class="ri-image-add-line"></i>
                    <p>Kéo thả ảnh hoặc click</p>
                    <small>Hoặc Ctrl+V</small>
                </div>
                <img class="preview hidden" alt="">
                <button type="button" class="btn-remove step-remove hidden"><i class="ri-close-circle-fill"></i></button>
            </div>
            <input type="file" class="hidden step-file" accept="image/*">
        </div>
        <div class="form-group">
            <label>Mô tả *</label>
            <textarea class="step-desc" rows="3" placeholder="Mô tả chi tiết..."></textarea>
        </div>
        <button type="button" class="btn-remove step-delete" style="position:absolute;top:1.5rem;right:1.5rem">
            <i class="ri-close-circle-fill"></i>
        </button>`;

    container.appendChild(stepDiv);
    setupStepUpload(stepDiv);
    renumberSteps();
}

/**
 * Đánh số lại các bước theo thứ tự DOM. Nút xoá bước 1 bị ẩn khi chỉ còn 1 bước.
 * Ảnh được giữ TRÊN CHÍNH stepDiv (stepDiv._imageFile), không phải trong một map
 * đánh theo số đếm — nhờ vậy xoá/chèn bước không bao giờ gán nhầm ảnh.
 */
function renumberSteps() {
    const steps = $('projectStepsContainer').querySelectorAll('.form-section');
    steps.forEach((step, i) => {
        step.dataset.step = i + 1;
        step.querySelector('h3').textContent = `Bước ${i + 1}`;
        const del = step.querySelector('.step-delete');
        del.style.display = steps.length > 1 ? 'block' : 'none';
    });
}

function setupStepUpload(stepDiv) {
    const uploadZone = stepDiv.querySelector('.step-upload');
    const fileInput = stepDiv.querySelector('.step-file');
    const removeBtn = stepDiv.querySelector('.step-remove');

    uploadZone.addEventListener('click', (e) => {
        if (removeBtn.contains(e.target)) return;
        fileInput.click();
    });
    fileInput.addEventListener('change', (e) => { if (e.target.files[0]) setStepImage(stepDiv, e.target.files[0]); });

    uploadZone.addEventListener('dragover', (e) => { e.preventDefault(); uploadZone.style.borderColor = '#0ea5e9'; });
    uploadZone.addEventListener('dragleave', () => { uploadZone.style.borderColor = ''; });
    uploadZone.addEventListener('drop', (e) => {
        e.preventDefault();
        uploadZone.style.borderColor = '';
        if (e.dataTransfer.files[0]) setStepImage(stepDiv, e.dataTransfer.files[0]);
    });

    removeBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        stepDiv._imageFile = null;
        stepDiv.querySelector('.preview').classList.add('hidden');
        removeBtn.classList.add('hidden');
        uploadZone.querySelector('.upload-content').style.display = 'block';
        fileInput.value = '';
    });

    // Xoá đúng bước này (bản trước lấy nhầm parentElement nên xoá sạch mọi bước).
    stepDiv.querySelector('.step-delete').addEventListener('click', () => {
        stepDiv.remove();
        renumberSteps();
    });
}

function setStepImage(stepDiv, file) {
    const invalid = validateImageFile(file);
    if (invalid) return showToast(invalid, 'error');

    stepDiv._imageFile = file;
    const preview = stepDiv.querySelector('.preview');
    const reader = new FileReader();
    reader.onload = (e) => {
        preview.src = e.target.result;
        preview.classList.remove('hidden');
        stepDiv.querySelector('.step-remove').classList.remove('hidden');
        stepDiv.querySelector('.upload-content').style.display = 'none';
    };
    reader.readAsDataURL(file);
}

/* ---------- Gửi ---------- */

$('submitProjectBtn').addEventListener('click', async () => {
    const name = $('projectName').value.trim();
    const description = $('projectDescription').value.trim();
    if (!name || !description) return showToast('Vui lòng điền đầy đủ thông tin!', 'error');
    if (!thumbnailFile) return showToast('Vui lòng chọn ảnh bìa!', 'error');

    const stepDivs = Array.from($('projectStepsContainer').querySelectorAll('.form-section'));
    if (stepDivs.length === 0) return showToast('Vui lòng thêm ít nhất 1 bước!', 'error');
    for (const [i, el] of stepDivs.entries()) {
        if (!el.querySelector('.step-desc').value.trim()) {
            return showToast(`Vui lòng nhập mô tả cho bước ${i + 1}!`, 'error');
        }
    }

    const btn = $('submitProjectBtn');
    const restore = setButtonLoading(btn, '<i class="ri-loader-4-line"></i> Đang tải ảnh lên...');

    try {
        const imageUrl = await uploadImage(thumbnailFile);

        btn.innerHTML = '<i class="ri-loader-4-line"></i> Đang tải ảnh các bước...';
        const steps = [];
        for (const [i, el] of stepDivs.entries()) {
            steps.push({
                order: i + 1,
                image: el._imageFile ? await uploadImage(el._imageFile) : '',
                text: el.querySelector('.step-desc').value.trim()
            });
        }

        // Vật liệu nhập tay đưa vào materials_display; vật liệu chuẩn có cả key lẫn nhãn.
        const materialsDisplay = currentSelectedMaterials.map((m) => `${m.qty} ${m.label}`);
        const otherLines = $('projectMaterialsOther').value.split('\n').map((l) => l.trim()).filter(Boolean);
        materialsDisplay.push(...otherLines);

        btn.innerHTML = '<i class="ri-loader-4-line"></i> Đang lưu dự án...';

        // buildProject sinh CÙNG schema với community, nên dự án admin không còn
        // hiển thị vỡ (mất ảnh, "undefined phút", "Invalid Date") ở feed nữa.
        await addDoc(collection(db, 'projects'), buildProject({
            title: name,
            summary: description,
            imageUrl,
            difficulty: $('projectDifficulty').value,
            timeMinutes: parseInt($('projectTime').value, 10) || 30,
            field: $('projectField').value,
            materials: currentSelectedMaterials.map((m) => m.key),
            materialsDisplay,
            steps,
            authorId: currentUser.uid,
            authorName: 'ReSTEM AI',
            authorAvatar: '',
            isAdmin: true
        }));

        showToast('Đã đăng dự án thành công!', 'success');
        resetProjectForm();
        loadStats();
    } catch (error) {
        console.error('Lỗi đăng dự án:', error);
        showToast('Lỗi khi đăng dự án: ' + error.message, 'error');
    } finally {
        restore();
    }
});

function resetProjectForm() {
    $('projectName').value = '';
    $('projectDescription').value = '';
    $('projectTime').value = 30;
    $('projectMaterialsOther').value = '';
    currentSelectedMaterials = [];
    renderSelectedMaterials();
    thumbnailFile = null;
    $('thumbnailPreview').classList.add('hidden');
    $('removeThumbnailBtn').classList.add('hidden');
    $('thumbnailDropZone').querySelector('.upload-content').style.display = 'block';
    $('projectStepsContainer').innerHTML = '';
    addStep();
}

/* ============================================================
   TIỆN ÍCH
   ============================================================ */

/** Hộp nhập văn bản dựa trên dialog, trả về chuỗi đã nhập hoặc null nếu huỷ. */
async function promptText(message) {
    // dialog hiện chỉ hỗ trợ xác nhận; lý do từ chối là tuỳ chọn nên hỏi có/không.
    const ok = await dialog.confirm(message + '\n(Bấm OK để tiếp tục)', 'Từ chối nội dung');
    return ok ? '' : null;
}

let toastContainer;
function showToast(message, type = 'info') {
    toastContainer ||= $('toastContainer');
    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    const icon = type === 'success' ? 'check-line' : type === 'error' ? 'error-warning-line' : 'information-line';
    // message có thể chứa lỗi từ server -> escape trước khi nhét vào innerHTML.
    toast.innerHTML = html`<i class="ri-${icon}"></i><span>${message}</span>`;
    toastContainer.appendChild(toast);

    setTimeout(() => toast.classList.add('show'), 50);
    setTimeout(() => {
        toast.classList.remove('show');
        setTimeout(() => toast.remove(), 300);
    }, 3000);
}

/* ============================================================
   KHỞI TẠO
   ============================================================ */

initMaterialSelector();
initThumbnailUpload();
addStep();

console.log('🚀 Admin Dashboard đã sẵn sàng');
