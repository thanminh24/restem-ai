/* =========================================
   ReSTEM AI — Lớp học (class)
   =========================================
   Giáo viên tạo/quản lý lớp; học sinh vào lớp bằng MÃ LỚP rồi chờ duyệt.

   Toàn bộ thao tác đi qua BACKEND (`/api/v1/classes`), không còn đọc/ghi
   Firestore trực tiếp. Hai lý do:

     - Mã lớp phải DUY NHẤT. Sinh mã rồi tự kiểm ở client thì hai giáo viên bấm
       cùng lúc có thể nhận cùng một mã, và học sinh gõ mã đó vào nhầm lớp. Chỉ
       transaction phía server chốt được.
     - Luồng xin-vào → duyệt → thành viên là logic có thể sai. Viết bằng
       firestore.rules thì không diễn đạt nổi và không test được; viết ở server
       thì có test chạy được.

   File này giờ chỉ là lớp mỏng đổi tên field (snake_case của API → camelCase mà
   giao diện đang dùng), để `community/scripts.js` không phải sửa theo.
   ========================================= */

import {
    createClass as apiCreateClass,
    fetchTeacherClasses,
    fetchMyClasses,
    fetchClassMembers,
    fetchClassRequests,
    joinClassByCode,
    approveClassRequest,
    rejectClassRequest,
    removeClassMember,
} from './api.js';

/* ---------- Giáo viên ---------- */

export async function createClass(owner, name) {
    const c = await apiCreateClass(String(name).trim());
    return { id: c.id, code: c.code, name: c.name };
}

export async function listTeacherClasses() {
    const list = await fetchTeacherClasses();
    return list.map((c) => ({ id: c.id, name: c.name, code: c.code, ownerId: c.owner_id }));
}

/**
 * Mời học sinh theo email — ĐÃ NGỪNG HỖ TRỢ.
 *
 * Cách cũ tra bảng `emailIndex` (email -> uid) ngay từ client. Giữ một bảng tra
 * email mà client đọc được là giữ sẵn một danh bạ để quét, nên bảng đó đã bỏ.
 * Học sinh vào lớp bằng MÃ LỚP.
 */
export async function inviteByEmail() {
    return {
        ok: false,
        message: 'Mời theo email đã ngừng hỗ trợ. Thầy/cô hãy chia sẻ MÃ LỚP để học sinh tự vào nhé.',
    };
}

export async function listMembers(classId) {
    const list = await fetchClassMembers(classId);
    return list.map((m) => ({
        id: m.uid, uid: m.uid, displayName: m.display_name,
        classId: m.class_id, className: m.class_name, joinedAt: m.joined_at,
    }));
}

export async function listRequests(classId) {
    const list = await fetchClassRequests(classId);
    return list.map((r) => ({
        id: r.student_uid, studentUid: r.student_uid, studentName: r.student_name,
        classId: r.class_id, status: r.status, createdAt: r.created_at,
    }));
}

export async function approveRequest(cls, req) {
    await approveClassRequest(cls.id, req.studentUid);
}

export async function rejectRequest(classId, studentUid) {
    await rejectClassRequest(classId, studentUid);
}

export async function removeMember(classId, uid) {
    await removeClassMember(classId, uid);
}

/* ---------- Học sinh ---------- */

export async function listStudentClasses() {
    const list = await fetchMyClasses();
    return list.map((m) => ({
        classId: m.class_id, className: m.class_name,
        uid: m.uid, displayName: m.display_name, joinedAt: m.joined_at,
    }));
}

/**
 * Lời mời đang chờ — luôn rỗng.
 * Mời theo email đã bỏ (xem inviteByEmail), nên không còn nguồn nào tạo lời mời.
 * Giữ hàm để giao diện cũ không phải sửa; nó chỉ render danh sách rỗng.
 */
export async function listMyInvites() {
    return [];
}

export async function acceptInvite() {
    throw new Error('Lời mời vào lớp đã ngừng hỗ trợ — em dùng MÃ LỚP nhé.');
}

export async function declineInvite() {
    /* Không còn lời mời nào để từ chối. */
}

/** HS xin vào lớp bằng mã. Trả về {ok, message}. */
export async function requestJoinByCode(student, code) {
    const key = String(code || '').trim().toUpperCase();
    if (key.length < 4) return { ok: false, message: 'Mã lớp không hợp lệ.' };
    return joinClassByCode(key);
}

/** HS tự rời lớp — server phân biệt "tự rời" với "bị GV xoá" theo người gọi. */
export async function leaveClass(classId, uid) {
    await removeClassMember(classId, uid);
}
