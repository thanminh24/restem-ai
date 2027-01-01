/* =========================================
   ReSTEM AI — Lộ trình Scratch (Tiểu học)
   =========================================
   Đây là DỮ LIỆU THẬT của khóa pilot, không phải minh họa. Cấu trúc dưới đây là
   một "skill graph" (đồ thị kỹ năng): mỗi bài học là một node, có điều kiện tiên
   quyết (prerequisites) và dạy một/nhiều kỹ năng (teaches).

   Bộ máy đề xuất (../recommendation.js) đọc chính đồ thị này để quyết định bài
   tiếp theo cho từng học sinh — nên mọi thứ ở đây phải chính xác:
     - prerequisites chỉ trỏ tới node có thật và KHÔNG tạo vòng lặp (DAG).
     - remediates (bài bổ trợ) trỏ tới node gốc mà nó củng cố.
     - placement.questions gắn nhãn theo skill để dựng mô hình năng lực đầu vào.

   Thiết kế bám ví dụ trong đề bài: "học sinh lớp 6 chậm hơn ở phần vòng lặp
   (loop) -> tự động đề xuất bài bổ trợ" — xem node `loops-repeat` + bản bổ trợ
   `loops-repeat-practice`.
   ========================================= */

/** Các nhóm kỹ năng (skill area). Mô hình năng lực học sinh tính mastery theo từng nhóm này. */
export const SCRATCH_PRIMARY_SKILLS = [
    { id: 'foundations', name: 'Tư duy lập trình & giao diện' },
    { id: 'basics', name: 'Nhân vật, sự kiện, chuyển động' },
    { id: 'looks', name: 'Hình ảnh & âm thanh' },
    { id: 'loops', name: 'Vòng lặp' },
    { id: 'logic', name: 'Điều kiện' },
    { id: 'data', name: 'Biến & danh sách' },
    { id: 'interaction', name: 'Tương tác & va chạm' },
    { id: 'project', name: 'Dự án tổng hợp' }
];

/**
 * Các bài học (node).
 * difficulty: 1 (dễ) .. 3 (khó). estMinutes: thời lượng ước tính.
 * kind: 'lesson' | 'remedial' (bài bổ trợ) | 'project'.
 */
export const SCRATCH_PRIMARY_NODES = [
    {
        id: 'intro-thinking', order: 10, area: 'foundations', difficulty: 1, estMinutes: 20,
        kind: 'lesson', prerequisites: [], teaches: ['foundations'],
        title: 'Tư duy lập trình là gì?',
        concepts: ['Ra lệnh theo thứ tự', 'Chia nhỏ công việc', 'Thử — sai — sửa'],
        objective: 'Hiểu lập trình là ra lệnh cho máy theo từng bước rõ ràng.',
        practice: 'Xếp các bước "pha một cốc nước cam" theo đúng thứ tự.'
    },
    {
        id: 'scratch-interface', order: 20, area: 'foundations', difficulty: 1, estMinutes: 20,
        kind: 'lesson', prerequisites: ['intro-thinking'], teaches: ['foundations'],
        title: 'Làm quen giao diện Scratch',
        concepts: ['Khối lệnh', 'Vùng ghép lệnh', 'Sân khấu'],
        objective: 'Nhận biết các khu vực chính và kéo — thả được một khối lệnh.',
        practice: 'Kéo khối "nói Xin chào" và cho nhân vật chào.'
    },
    {
        id: 'sprites-stage', order: 30, area: 'basics', difficulty: 1, estMinutes: 25,
        kind: 'lesson', prerequisites: ['scratch-interface'], teaches: ['basics'],
        title: 'Nhân vật và sân khấu',
        concepts: ['Sprite', 'Trang phục (costume)', 'Phông nền'],
        objective: 'Thêm/đổi nhân vật và đổi phông nền cho sân khấu.',
        practice: 'Thêm một nhân vật mèo và một phông nền lớp học.'
    },
    {
        id: 'events', order: 40, area: 'basics', difficulty: 1, estMinutes: 25,
        kind: 'lesson', prerequisites: ['sprites-stage'], teaches: ['basics'],
        title: 'Sự kiện: khi bấm cờ xanh',
        concepts: ['Khối sự kiện', 'Khi bấm cờ xanh', 'Khi bấm phím'],
        objective: 'Bắt đầu chương trình bằng một sự kiện.',
        practice: 'Cho nhân vật nói "Bắt đầu!" khi bấm cờ xanh.'
    },
    {
        id: 'motion', order: 50, area: 'basics', difficulty: 1, estMinutes: 30,
        kind: 'lesson', prerequisites: ['events'], teaches: ['basics'],
        title: 'Chuyển động',
        concepts: ['Di chuyển N bước', 'Xoay', 'Đi tới toạ độ'],
        objective: 'Điều khiển nhân vật di chuyển trên sân khấu.',
        practice: 'Cho nhân vật đi qua lại giữa hai mép màn hình.'
    },
    {
        id: 'looks-sound', order: 60, area: 'looks', difficulty: 2, estMinutes: 30,
        kind: 'lesson', prerequisites: ['motion'], teaches: ['looks'],
        title: 'Hình ảnh và âm thanh',
        concepts: ['Đổi trang phục', 'Hiệu ứng', 'Phát âm thanh'],
        objective: 'Làm nhân vật sinh động bằng hình ảnh và âm thanh.',
        practice: 'Cho nhân vật đổi màu và phát tiếng "meo" khi di chuyển.'
    },
    {
        id: 'loops-repeat', order: 70, area: 'loops', difficulty: 2, estMinutes: 35,
        kind: 'lesson', prerequisites: ['motion'], teaches: ['loops'],
        title: 'Vòng lặp: lặp lại N lần',
        concepts: ['Khối lặp lại', 'Vì sao cần lặp', 'Số lần lặp'],
        objective: 'Dùng vòng lặp để không phải chép đi chép lại một lệnh.',
        practice: 'Vẽ một hình vuông bằng cách lặp 4 lần "đi 100 bước, xoay 90 độ".'
    },
    {
        // BÀI BỔ TRỢ cho vòng lặp — engine đề xuất bài này khi học sinh yếu ở `loops`.
        id: 'loops-repeat-practice', order: 71, area: 'loops', difficulty: 1, estMinutes: 20,
        kind: 'remedial', prerequisites: ['motion'], teaches: ['loops'], remediates: 'loops-repeat',
        title: 'Luyện thêm: hiểu vòng lặp qua ví dụ nhỏ',
        concepts: ['Đếm số lần lặp', 'So sánh có lặp vs không lặp'],
        objective: 'Củng cố khái niệm lặp bằng các ví dụ ngắn, trực quan.',
        practice: 'Cho nhân vật nhảy đúng 3 lần bằng vòng lặp, rồi thử đổi thành 5 lần.'
    },
    {
        id: 'loops-forever', order: 80, area: 'loops', difficulty: 2, estMinutes: 30,
        kind: 'lesson', prerequisites: ['loops-repeat'], teaches: ['loops'],
        title: 'Vòng lặp mãi mãi',
        concepts: ['Khối lặp mãi mãi', 'Khi nào dùng', 'Dừng chương trình'],
        objective: 'Dùng vòng lặp vô hạn cho hành động lặp liên tục.',
        practice: 'Cho nhân vật liên tục đi theo con trỏ chuột.'
    },
    {
        id: 'conditionals', order: 90, area: 'logic', difficulty: 2, estMinutes: 35,
        kind: 'lesson', prerequisites: ['loops-repeat'], teaches: ['logic'],
        title: 'Điều kiện: nếu — thì',
        concepts: ['Khối nếu-thì', 'Điều kiện đúng/sai', 'Cảm biến chạm'],
        objective: 'Cho chương trình ra quyết định dựa trên điều kiện.',
        practice: 'Nếu chạm mép màn hình thì quay lại.'
    },
    {
        id: 'conditionals-practice', order: 91, area: 'logic', difficulty: 1, estMinutes: 20,
        kind: 'remedial', prerequisites: ['loops-repeat'], teaches: ['logic'], remediates: 'conditionals',
        title: 'Luyện thêm: nếu — thì trong đời sống',
        concepts: ['Nhận biết điều kiện đúng/sai', 'Ví dụ nếu-thì quen thuộc'],
        objective: 'Củng cố tư duy điều kiện bằng ví dụ gần gũi trước khi lập trình.',
        practice: 'Phân loại câu "nếu trời mưa thì mang ô" thành điều kiện và hành động.'
    },
    {
        id: 'variables', order: 100, area: 'data', difficulty: 2, estMinutes: 35,
        kind: 'lesson', prerequisites: ['conditionals'], teaches: ['data'],
        title: 'Biến: lưu điểm số',
        concepts: ['Tạo biến', 'Gán giá trị', 'Tăng/giảm biến'],
        objective: 'Dùng biến để lưu và cập nhật điểm trong trò chơi.',
        practice: 'Mỗi lần bắt được vật phẩm thì cộng 1 điểm.'
    },
    {
        id: 'collision', order: 110, area: 'interaction', difficulty: 3, estMinutes: 35,
        kind: 'lesson', prerequisites: ['conditionals', 'motion'], teaches: ['interaction'],
        title: 'Phát hiện va chạm',
        concepts: ['Cảm biến chạm nhân vật', 'Chạm màu', 'Phản ứng khi va chạm'],
        objective: 'Cho các nhân vật tương tác khi chạm nhau.',
        practice: 'Khi mèo chạm quả bóng thì quả bóng biến mất.'
    },
    {
        id: 'lists', order: 120, area: 'data', difficulty: 3, estMinutes: 35,
        kind: 'lesson', prerequisites: ['variables'], teaches: ['data'],
        title: 'Danh sách',
        concepts: ['Tạo danh sách', 'Thêm phần tử', 'Duyệt danh sách'],
        objective: 'Lưu nhiều giá trị bằng danh sách.',
        practice: 'Lưu danh sách câu hỏi cho một trò đố vui.'
    },
    {
        id: 'animation-project', order: 130, area: 'project', difficulty: 2, estMinutes: 45,
        kind: 'project', prerequisites: ['looks-sound', 'loops-forever'], teaches: ['project', 'looks'],
        title: 'Dự án: Phim hoạt hình ngắn',
        concepts: ['Kịch bản', 'Chuyển cảnh', 'Đồng bộ âm thanh'],
        objective: 'Tạo một hoạt hình 15–20 giây có nhân vật và âm thanh.',
        practice: 'Dựng cảnh mèo đi dạo trong công viên có tiếng chim.'
    },
    {
        id: 'game-project', order: 140, area: 'project', difficulty: 3, estMinutes: 50,
        kind: 'project', prerequisites: ['variables', 'collision', 'loops-forever'], teaches: ['project', 'interaction', 'data'],
        title: 'Dự án cuối: Trò chơi bắt vật phẩm',
        concepts: ['Tính điểm', 'Va chạm', 'Vòng lặp trò chơi', 'Kết thúc game'],
        objective: 'Hoàn thiện một trò chơi nhỏ có tính điểm và điều kiện thắng.',
        practice: 'Điều khiển nhân vật hứng vật phẩm rơi, đủ 10 điểm thì thắng.'
    }
];

/**
 * Bài kiểm tra đầu vào (placement). Mỗi câu gắn `skill` để dựng mô hình năng lực.
 * Ngắn gọn, ngôn ngữ đơn giản cho học sinh tiểu học. answerIndex là đáp án đúng.
 */
export const SCRATCH_PRIMARY_PLACEMENT = {
    passThreshold: 0.7,   // >= 70% một nhóm kỹ năng coi như đã nắm
    questions: [
        {
            id: 'q-found-1', skill: 'foundations', difficulty: 1,
            prompt: 'Lập trình gần nhất với việc nào sau đây?',
            options: ['Ra lệnh cho máy theo từng bước rõ ràng', 'Vẽ một bức tranh tự do', 'Hát một bài hát', 'Chạy thật nhanh']
        },
        {
            id: 'q-basic-1', skill: 'basics', difficulty: 1,
            prompt: 'Trong Scratch, muốn chương trình bắt đầu khi bấm cờ xanh, em dùng khối nào?',
            options: ['Khối "di chuyển 10 bước"', 'Khối "khi bấm cờ xanh"', 'Khối "phát âm thanh"', 'Khối "đổi màu"']
        },
        {
            id: 'q-basic-2', skill: 'basics', difficulty: 1,
            prompt: 'Nhân vật trong Scratch được gọi là gì?',
            options: ['Sprite', 'Server', 'File', 'Menu']
        },
        {
            id: 'q-loop-1', skill: 'loops', difficulty: 2,
            prompt: 'Muốn nhân vật nhảy 5 lần mà KHÔNG phải kéo 5 khối giống nhau, em dùng gì?',
            options: ['5 khối "nhảy" xếp chồng', 'Khối "lặp lại 5 lần"', 'Khối "nếu — thì"', 'Khối "đổi trang phục"']
        },
        {
            id: 'q-loop-2', skill: 'loops', difficulty: 2,
            prompt: 'Vòng lặp giúp ích gì nhất?',
            options: ['Làm chương trình chạy chậm hơn', 'Lặp lại công việc mà không phải viết lại nhiều lần', 'Đổi màu nhân vật', 'Thêm âm thanh']
        },
        {
            id: 'q-logic-1', skill: 'logic', difficulty: 2,
            prompt: 'Câu "nếu chạm mép màn hình thì quay lại" là ví dụ của khối nào?',
            options: ['Vòng lặp', 'Biến', 'Điều kiện nếu — thì', 'Âm thanh']
        },
        {
            id: 'q-data-1', skill: 'data', difficulty: 2,
            prompt: 'Muốn lưu điểm số của người chơi, em dùng gì?',
            options: ['Một biến', 'Một phông nền', 'Một âm thanh', 'Một trang phục']
        },
        {
            id: 'q-interaction-1', skill: 'interaction', difficulty: 3,
            prompt: 'Muốn biết hai nhân vật có chạm nhau không, em dùng gì?',
            options: ['Cảm biến "đang chạm"', 'Khối "nói"', 'Khối "đợi 1 giây"', 'Khối "xoay"']
        }
    ]
};

/** Gói toàn bộ khóa lại thành một object course thống nhất để engine dùng. */
export const SCRATCH_PRIMARY_COURSE = {
    id: 'scratch-primary',
    title: 'Lập trình Scratch cho Tiểu học',
    language: 'scratch',
    level: 'primary',                 // Tiểu học (khung tham chiếu TT 2345)
    circular: '2345',
    skills: SCRATCH_PRIMARY_SKILLS,
    nodes: SCRATCH_PRIMARY_NODES,
    placement: SCRATCH_PRIMARY_PLACEMENT
};

export default SCRATCH_PRIMARY_COURSE;
