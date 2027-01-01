/* =========================================
   ReSTEM AI — Phiên đăng nhập & phân quyền (role)
   =========================================
   Hai vai trò: 'student' (học sinh) và 'teacher' (giáo viên).
   Role thật nằm trong Firebase custom claim; users/{uid}.role là bản ghi hồ
   sơ được chọn lúc đăng ký và backend dùng để cấp claim ban đầu.

   LƯU Ý: demo hiện cho phép tự chọn giáo viên khi đăng ký. Rules và backend vẫn
   là ranh giới bảo mật; production cần luồng duyệt giáo viên trước khi cấp claim.
   ========================================= */

import { auth, db, doc, getDoc, updateDoc, onAuthStateChanged } from './firebase.js';

export const ROLES = { STUDENT: 'student', TEACHER: 'teacher' };
export const ROLE_LABELS = { student: 'Học sinh', teacher: 'Giáo viên' };

/** Chuẩn hoá về đúng 1 trong 2 role; mặc định là học sinh. */
export const normalizeRole = (r) => (r === ROLES.TEACHER ? ROLES.TEACHER : ROLES.STUDENT);

/**
 * Đổi vai trò — KHÔNG còn làm được từ client.
 *
 * `users` bị rules DENY mọi write từ client, và vai thật nằm ở custom claim của
 * token chứ không phải field trong doc. Vai ban đầu được backend cấp lúc đăng
 * ký; đổi vai sau đó là việc của admin qua `POST /api/v1/admin/users/{uid}/role`.
 * Để hàm này ghi thẳng Firestore chỉ tạo ảo giác đổi được rồi lặng lẽ thất bại.
 *
 * Giữ lại hàm (thay vì xoá) để nơi gọi cũ nhận được lỗi nói rõ nguyên nhân.
 */
export async function setRole() {
    throw new Error(
        'Đổi vai trò phải do quản trị viên thực hiện (POST /admin/users/{uid}/role).'
    );
}

/**
 * Vai THẬT của người đang đăng nhập — đọc từ custom claim trong ID token.
 *
 * Đây phải là cùng một nguồn mà backend dùng: `backend/shared/auth.py` lấy
 * `decoded["role"]` từ claim, thiếu thì coi là 'student'. Trước đây hàm này đọc
 * `users/{uid}.role` trong Firestore — một field mà người dùng TỰ CHỌN lúc đăng
 * ký. Hai nguồn lệch nhau từng làm giáo viên tự đăng ký thấy giao diện học
 * sinh, vì token chưa mang claim tương ứng.
 *
 * Giờ hỏi đúng chỗ: claim trong token. Doc `users` chỉ còn là dự phòng để hiện
 * nhãn khi token chưa có claim. Trong demo, teacher tự đăng ký sẽ được backend
 * cấp claim; lần làm mới token dưới đây che khoảng trễ phát hành token đó.
 *
 * @param {string} uid giữ lại cho tương thích chỗ gọi cũ (không còn bắt buộc)
 */
export async function fetchRole(uid) {
    const user = auth.currentUser;
    if (!user) return ROLES.STUDENT;

    try {
        // getIdTokenResult() đọc claim đã ký — client không sửa được.
        let res = await user.getIdTokenResult();
        if (res?.claims?.role) return normalizeRole(res.claims.role);

        // Chưa thấy claim: token có thể được cấp trước lúc backend hoàn tất
        // teacher self-registration (hoặc lúc admin vừa đổi vai). Làm mới đúng
        // một lần khi hồ sơ khai teacher để giao diện không phải chờ đăng nhập
        // lại; học sinh thường không chịu thêm một lần gọi mạng.
        if (await fetchDeclaredRole(uid) === ROLES.TEACHER) {
            await user.getIdToken(true);
            res = await user.getIdTokenResult();
            if (res?.claims?.role) return normalizeRole(res.claims.role);
        }
    } catch { /* coi như chưa có quyền */ }

    // Chưa có claim -> vai thật là 'student'. KHÔNG trả về vai tự khai ở doc,
    // vì trả về sẽ mở lại đúng cái giao diện mà backend sẽ từ chối.
    return ROLES.STUDENT;
}

/**
 * Vai người dùng TỰ KHAI ở `users/{uid}` (chỉ để hiển thị / gợi ý).
 * Khác `fetchRole()`: cái này KHÔNG phải quyền, đừng dùng để mở tính năng.
 */
export async function fetchDeclaredRole(uid) {
    try {
        const snap = await getDoc(doc(db, 'users', uid));
        return normalizeRole(snap.data()?.role);
    } catch {
        return ROLES.STUDENT;
    }
}

/** Lưu trang hiện tại rồi điều hướng sang trang đăng nhập. */
export function goLogin(loginPath) {
    sessionStorage.setItem('redirectAfterLogin', window.location.href);
    window.location.href = loginPath;
}

/**
 * Cổng bảo vệ 1 trang: chờ trạng thái đăng nhập.
 *   - Chưa đăng nhập -> sang loginPath (nhớ đường quay lại).
 *   - Cần giáo viên mà lại là học sinh -> đá về homePath kèm thông báo.
 *   - Hợp lệ -> Promise resolve { user, role } (chỉ resolve một lần).
 *
 * Dùng cho trang CHƯA có onAuthStateChanged riêng (vd: detect).
 */
export function guardPage({ loginPath = '../login.html', requireTeacher = false, homePath = '../index.html' } = {}) {
    return new Promise((resolve) => {
        let settled = false;
        onAuthStateChanged(auth, async (user) => {
            if (!user) return goLogin(loginPath);
            const role = await fetchRole(user.uid);
            if (requireTeacher && role !== ROLES.TEACHER) {
                sessionStorage.setItem('roleBlockMsg', 'Chức năng soạn giáo án chỉ dành cho giáo viên.');
                window.location.href = homePath;
                return;
            }
            if (!settled) { settled = true; resolve({ user, role }); }
        });
    });
}
