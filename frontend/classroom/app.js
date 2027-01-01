/* =========================================
   ReSTEM AI — Lớp học (trang riêng)
   =========================================
   Tách hẳn khỏi Cộng đồng. Bắt buộc đăng nhập.
     - Giáo viên: tạo lớp (có mã), duyệt/từ chối yêu cầu vào lớp, xoá thành viên.
     - Học sinh: xin vào lớp bằng mã, xem lớp của mình, rời lớp.

   KHÁC BẢN ĐẦU TIÊN: bản đó gọi thẳng Firestore qua shared/classes.js. Rules
   đang chạy thật DENY toàn bộ `classes`/`classCodes` (đã kiểm: teacher đăng nhập
   vẫn nhận 403), nên mọi thao tác ở đó im lặng hỏng. Ở đây mọi thứ đi qua
   `/api/v1/classes/*` — nơi backend kiểm quyền bằng chính ID token.

   CHỦ Ý: trang này CHỈ dựng những nút có endpoint thật. Bản đầu tiên còn có
   mời-theo-email, giao khóa học và giao bài tập; backend chưa có endpoint nào cho
   ba nhóm đó (xem backend/classes/router.py), nên dựng nút lên chỉ tạo ra thứ bấm
   vào là lỗi. Khi backend có endpoint thì thêm lại — phần UI tương ứng nằm ở
   classroom/app.js của bản đầu tiên (bài tập, khóa học).
   ========================================= */

import { auth, onAuthStateChanged, signOut } from '../shared/firebase.js';
import { fetchRole, ROLES, ROLE_LABELS } from '../shared/session.js';
import { dialog } from '../shared/dialog.js';
import { $, escapeHtml, avatarUrl } from '../shared/dom.js';
import {
    createClass, fetchTeacherClasses, fetchMyClasses, fetchClassMembers,
    fetchClassRequests, joinClassByCode, approveClassRequest, rejectClassRequest,
    removeClassMember,
} from '../shared/api.js';

let currentUser = null;

/* ---------- Xác thực ---------- */
onAuthStateChanged(auth, async (user) => {
    if (!user) {
        sessionStorage.setItem('redirectAfterLogin', window.location.href);
        window.location.href = '../login.html';
        return;
    }
    currentUser = user;
    const role = await fetchRole(user.uid);

    const box = $('crUser');
    if (box) box.style.display = 'flex';
    const av = $('userAvatar'); if (av) av.src = avatarUrl(user.displayName, user.photoURL);
    const nm = $('userName'); if (nm) nm.textContent = user.displayName || 'Người dùng';
    const rl = $('userRole'); if (rl) rl.textContent = ROLE_LABELS[role] || 'Học sinh';

    loadClasses();
});

$('logoutBtn')?.addEventListener('click', async () => {
    try { await signOut(auth); } catch (e) { console.error(e); }
    window.location.href = '../login.html';
});

/* ---------- Điều phối theo vai trò ---------- */
async function loadClasses() {
    const hint = $('classesRoleHint');
    const box = $('classesContent');
    if (!box || !currentUser) return;
    box.innerHTML = '<p style="text-align:center;padding:30px;color:var(--text-2)">Đang tải lớp học...</p>';

    const role = await fetchRole(currentUser.uid);
    if (role === ROLES.TEACHER) {
        if (hint) hint.textContent = 'Tạo lớp và duyệt yêu cầu vào lớp của học sinh.';
        await renderTeacherClasses(box);
    } else {
        if (hint) hint.textContent = 'Xem lớp của em hoặc xin vào lớp bằng mã giáo viên cho.';
        await renderStudentClasses(box);
    }
}

/** Lỗi từ backend đã kèm thông điệp tiếng Việt (ApiError.message) — hiện thẳng. */
const errText = (e, fallback) => e?.message || fallback;

/* ---------- Giáo viên ---------- */
async function renderTeacherClasses(box) {
    let classes;
    try {
        classes = await fetchTeacherClasses();
    } catch (e) {
        console.error(e);
        box.innerHTML = `<p style="text-align:center;color:#e74c3c;padding:20px">${escapeHtml(errText(e, 'Không tải được lớp học.'))}</p>`;
        return;
    }

    box.innerHTML = `
      <div class="widget-card" style="margin-bottom:16px">
        <div class="widget-title"><i class="ri-add-circle-line"></i> Tạo lớp mới</div>
        <div style="display:flex;gap:8px;margin-top:10px">
          <input id="newClassName" class="form-input" placeholder="Tên lớp (VD: Lập trình 8A)" style="flex:1">
          <button class="btn-action" id="createClassBtn"><i class="ri-add-line"></i> Tạo</button>
        </div>
      </div>
      <div id="teacherClassList"></div>`;

    $('createClassBtn').addEventListener('click', async () => {
        const name = $('newClassName').value.trim();
        if (!name) return dialog.warning('Hãy nhập tên lớp.', 'Thiếu tên');
        try {
            await createClass(name);
            dialog.success('Đã tạo lớp!');
            await renderTeacherClasses(box);
        } catch (e) {
            console.error(e);
            dialog.error(errText(e, 'Không tạo được lớp.'));
        }
    });

    const listEl = $('teacherClassList');
    if (!classes.length) {
        listEl.innerHTML = '<p style="text-align:center;color:var(--text-2);padding:20px">Chưa có lớp nào. Tạo lớp đầu tiên của bạn!</p>';
        return;
    }

    for (const cls of classes) {
        // Một lớp hỏng không được làm chết cả danh sách.
        const [members, requests] = await Promise.all([
            fetchClassMembers(cls.id).catch(() => []),
            fetchClassRequests(cls.id).catch(() => []),
        ]);

        const card = document.createElement('div');
        card.className = 'widget-card';
        card.style.marginBottom = '16px';
        card.innerHTML = `
          <div class="widget-title"><i class="ri-group-line"></i> ${escapeHtml(cls.name)}</div>
          <p style="color:var(--text-2);font-size:.85rem;margin:4px 0 0">Mã lớp: <b style="letter-spacing:2px;color:var(--c-primary-dark)">${escapeHtml(cls.code || '—')}</b> · ${members.length} học sinh</p>
          ${requests.length ? `<div style="margin-top:10px"><strong>Yêu cầu vào lớp (${requests.length})</strong>${requests.map((r) => `
            <div class="settings-item"><div class="settings-item-info"><strong>${escapeHtml(r.student_name || r.studentName || 'Học sinh')}</strong></div>
              <div style="display:flex;gap:6px">
                <button class="btn-action approveReq" data-uid="${escapeHtml(r.student_uid || r.studentUid)}"><i class="ri-check-line"></i></button>
                <button class="btn-action rejectReq" data-uid="${escapeHtml(r.student_uid || r.studentUid)}" style="background:#fee2e2;color:#b91c1c;box-shadow:none"><i class="ri-close-line"></i></button>
              </div></div>`).join('')}</div>` : ''}
          ${members.length ? `<div style="margin-top:10px"><strong>Thành viên</strong>${members.map((m) => `
            <div class="settings-item"><div class="settings-item-info"><strong>${escapeHtml(m.display_name || m.displayName || 'Học sinh')}</strong></div>
              <button class="btn-action removeMem" data-uid="${escapeHtml(m.uid)}" style="background:#fee2e2;color:#b91c1c;box-shadow:none"><i class="ri-user-unfollow-line"></i></button></div>`).join('')}</div>` : ''}
          ${!requests.length && !members.length ? '<p style="color:var(--text-2);font-size:.85rem;margin-top:10px">Chưa có học sinh nào. Đưa mã lớp cho các em để xin vào.</p>' : ''}`;

        card.querySelectorAll('.approveReq').forEach((b) => b.addEventListener('click', async () => {
            try { await approveClassRequest(cls.id, b.dataset.uid); await renderTeacherClasses(box); }
            catch (e) { console.error(e); dialog.error(errText(e, 'Không duyệt được.')); }
        }));
        card.querySelectorAll('.rejectReq').forEach((b) => b.addEventListener('click', async () => {
            try { await rejectClassRequest(cls.id, b.dataset.uid); await renderTeacherClasses(box); }
            catch (e) { console.error(e); dialog.error(errText(e, 'Không từ chối được.')); }
        }));
        card.querySelectorAll('.removeMem').forEach((b) => b.addEventListener('click', async () => {
            if (await dialog.confirm('Xóa học sinh này khỏi lớp?')) {
                try { await removeClassMember(cls.id, b.dataset.uid); await renderTeacherClasses(box); }
                catch (e) { console.error(e); dialog.error(errText(e, 'Không xóa được.')); }
            }
        }));
        listEl.appendChild(card);
    }
}

/* ---------- Học sinh ---------- */
async function renderStudentClasses(box) {
    let myClasses = [];
    try {
        myClasses = await fetchMyClasses();
    } catch (e) {
        console.error(e);
        box.innerHTML = `<p style="text-align:center;color:#e74c3c;padding:20px">${escapeHtml(errText(e, 'Không tải được lớp học.'))}</p>`;
        return;
    }

    box.innerHTML = `
      <div class="widget-card" style="margin-bottom:16px">
        <div class="widget-title"><i class="ri-login-box-line"></i> Vào lớp bằng mã</div>
        <div style="display:flex;gap:8px;margin-top:10px">
          <input id="joinCodeInput" class="form-input" placeholder="Nhập mã lớp" style="flex:1;text-transform:uppercase">
          <button class="btn-action" id="joinCodeBtn"><i class="ri-arrow-right-line"></i> Xin vào</button>
        </div>
      </div>
      <div class="widget-card"><div class="widget-title"><i class="ri-group-line"></i> Lớp của em (${myClasses.length})</div>
      ${!myClasses.length
        ? '<p style="color:var(--text-2);padding:10px 0">Em chưa vào lớp nào. Nhập mã lớp giáo viên cho để xin vào nhé!</p>'
        // /classes/mine trả về MemberOut (backend/classes/schemas.py:36) — khoá là
        // `class_id`/`class_name`, KHÔNG phải `id`/`name` như ClassOut của giáo viên.
        : myClasses.map((c) => `
          <div style="border:1px solid #eef2f1;border-radius:12px;padding:10px;margin-bottom:10px">
            <div class="settings-item" style="border:none;padding:0">
              <div class="settings-item-info"><strong>${escapeHtml(c.class_name || 'Lớp học')}</strong></div>
              <button class="btn-action leaveCls" data-cid="${escapeHtml(c.class_id)}" style="background:#fee2e2;color:#b91c1c;box-shadow:none"><i class="ri-logout-box-line"></i> Rời</button>
            </div>
          </div>`).join('')}
      </div>`;

    $('joinCodeBtn').addEventListener('click', async () => {
        const code = $('joinCodeInput').value.trim();
        if (!code) return dialog.warning('Hãy nhập mã lớp.', 'Thiếu mã');
        try {
            const res = await joinClassByCode(code);
            if (!res?.ok) {
                dialog.error(res?.message || 'Không tìm thấy lớp với mã này.');
                return;
            }
            dialog.success(res.message || 'Đã gửi yêu cầu vào lớp — chờ giáo viên duyệt nhé!');
            $('joinCodeInput').value = '';
        } catch (e) {
            console.error(e);
            dialog.error(errText(e, 'Không gửi được yêu cầu vào lớp.'));
        }
    });

    // "Rời lớp" = tự xoá mình khỏi lớp; backend cho phép học sinh tự rời
    // (backend/classes/router.py:117 — "hoặc học sinh tự rời lớp").
    box.querySelectorAll('.leaveCls').forEach((b) => b.addEventListener('click', async () => {
        if (await dialog.confirm('Rời khỏi lớp này?')) {
            try { await removeClassMember(b.dataset.cid, currentUser.uid); await renderStudentClasses(box); }
            catch (e) { console.error(e); dialog.error(errText(e, 'Không rời được lớp.')); }
        }
    }));
}
