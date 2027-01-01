/* =========================================
   ReSTEM AI — Danh mục khóa học
   =========================================
   Một chỗ duy nhất khai báo các khóa học của sản phẩm THCS. Trang courses/ đọc
   từ đây để render danh sách và tra cứu khóa theo id.
   ========================================= */

import PYTHON_THCS_COURSE from './python-thcs.js';
import STEM_THCS_COURSE from './stem-thcs.js';

export const COURSES = {
    'python-thcs': PYTHON_THCS_COURSE,
    'stem-thcs': STEM_THCS_COURSE
};

/** Thẻ hiển thị ở trang chọn khóa. */
export const COURSE_LIST = [
    {
        id: 'python-thcs',
        title: 'Lập trình Python',
        desc: 'Từ nhận biết đến vận dụng cao, lộ trình cá nhân hóa từng bài.',
        icon: 'ri-code-s-slash-line',
        color: 'blue',
        kind: 'linear-bloom'
    },
    {
        id: 'stem-thcs',
        title: 'STEM 5E',
        desc: 'Học qua dự án theo chu trình 5E, làm sản phẩm thật từ vật liệu tái chế.',
        icon: 'ri-flask-line',
        color: 'green',
        kind: '5e'
    }
];

export const getCourse = (id) => COURSES[id] || null;
