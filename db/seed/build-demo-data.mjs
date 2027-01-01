/* =========================================================================
   Dựng frontend/demo/demo-data.json cho DEMO_MODE
   =========================================================================
   Chạy: node db/seed/build-demo-data.mjs

   DEMO_MODE dùng kho in-memory (backend/shared/demo_firestore.py) thay cho
   Firestore. Không có file này thì kho rỗng và trang khoá học trắng trơn —
   bật demo lên chẳng xem được gì.

   Ghi vào `db/seed/` chứ không phải `frontend/demo/`: image backend chỉ copy
   `backend/` và `db/` (backend/Dockerfile), nên file đặt bên frontend thì
   container backend không đọc được.

   Nguồn là chính giáo trình ĐÃ DI TRÚ (`curriculum_from_frontend.json`), nên
   bản demo hiển thị đúng nội dung thật, kể cả bậc thang nhận thức. Đáp án vẫn
   nằm riêng ở `answer_keys` như trên Firestore thật — demo không phải là lý do
   để nới bất biến đó.
   ========================================================================= */

import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const HERE = dirname(fileURLToPath(import.meta.url));
const SEED = resolve(HERE, 'curriculum_from_frontend.json');
const OUT_DIR = HERE;   // db/seed/ — thư mục image backend có copy vào
const OUT = resolve(OUT_DIR, 'demo-data.json');

const curriculum = JSON.parse(readFileSync(SEED, 'utf8'));

const byId = (rows, key = 'id') => Object.fromEntries(
    rows.map((r) => { const { [key]: id, ...rest } = r; return [id, rest]; }),
);

const out = {
    _meta: {
        nguon: 'db/seed/build-demo-data.mjs — sinh từ curriculum_from_frontend.json',
        ghi_chu: 'Chỉ dùng cho DEMO_MODE (kho in-memory). Không phải dữ liệu thật.',
    },
    // Người dùng demo — vai đặt sẵn để xem được cả phía học sinh lẫn giáo viên.
    users: [
        { uid: 'demo-student', email: 'hocsinh@demo.dev', display_name: 'Học sinh Demo', role: 'student', xp: 0 },
        { uid: 'demo-teacher', email: 'giaovien@demo.dev', display_name: 'Giáo viên Demo', role: 'teacher', xp: 0 },
    ],
    collections: {
        courses: byId(curriculum.courses),
        lessons: byId(curriculum.lessons),
        content_items: byId(curriculum.content_items),
        // Đáp án tách riêng y như trên Firestore thật.
        answer_keys: curriculum.answer_keys,
    },
};

mkdirSync(OUT_DIR, { recursive: true });
writeFileSync(OUT, `${JSON.stringify(out, null, 2)}\n`, 'utf8');

console.log(`✓ ${OUT}`);
console.log(`  courses=${curriculum.courses.length} lessons=${curriculum.lessons.length} ` +
    `content_items=${curriculum.content_items.length} answer_keys=${Object.keys(curriculum.answer_keys).length}`);
