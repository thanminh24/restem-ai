/* =========================================
   ReSTEM AI — Khóa học Lập trình Python (THCS)
   =========================================
   Lộ trình CHI TIẾT ~18 bài + 4 BÀI TEST MỐC, bám thang năng lực Việt Nam:
     nhận biết -> thông hiểu -> vận dụng -> vận dụng cao.

   Cấu trúc là "skill graph" (đồ thị kỹ năng) để bộ máy ../recommendation.js dùng
   lại NGUYÊN VẸN:
     - Mỗi bài là một node, có prerequisites (DAG, không vòng lặp) và teaches.
     - MỖI BÀI CỐT LÕI teaches MỘT kỹ năng riêng -> lộ trình rõ ràng từng bài.
     - Sau mỗi CỤM bài có một BÀI TEST (kind:'test'): là điều kiện tiên quyết để
       mở cụm tiếp theo -> "mốc kiểm tra cố định". Đạt >=50% coi như qua mốc; chưa
       đạt thì làm lại (engine cũng chèn bài bổ trợ khi vật lộn).
     - Bài nâng cao gắn optional:true + minLevel -> chỉ hiện cho HS đạt mức đó
       (lọc bởi shared/course-engine/personalize.js TRƯỚC khi chạy engine).

   Engine chỉ đọc id/order/area/difficulty/kind/prerequisites/teaches/remediates/
   title; các field bloom/theory/example/quiz do trang khóa học (courses/) render.
   ========================================= */

/** Kỹ năng: phần lớn 1 bài = 1 kỹ năng để lộ trình tách bạch từng bài. */
export const PYTHON_THCS_SKILLS = [
    { id: 'py_env', name: 'Môi trường & lệnh in' },
    { id: 'py_format', name: 'Chú thích & định dạng in' },
    { id: 'py_io', name: 'Biến & nhập/xuất' },
    { id: 'py_types', name: 'Kiểu dữ liệu & ép kiểu' },
    { id: 'py_operators', name: 'Toán tử' },
    { id: 'py_cond', name: 'Rẽ nhánh (if/else)' },
    { id: 'py_logic', name: 'Toán tử logic (and/or/not)' },
    { id: 'py_loop_for', name: 'Vòng lặp for' },
    { id: 'py_loop_while', name: 'Vòng lặp while' },
    { id: 'py_loop_control', name: 'break & continue' },
    { id: 'py_func', name: 'Hàm' },
    { id: 'py_func_adv', name: 'Hàm nâng cao' },
    { id: 'py_list', name: 'Danh sách' },
    { id: 'py_list_adv', name: 'Danh sách nâng cao' },
    { id: 'py_string', name: 'Chuỗi ký tự' },
    { id: 'py_dict', name: 'Từ điển (dict)' },
    { id: 'py_module', name: 'Thư viện & mô-đun' },
    { id: 'py_error', name: 'Gỡ lỗi & ngoại lệ' },
    { id: 'py_project', name: 'Dự án tổng hợp' },
    // Kỹ năng nâng cao — KHÔNG có câu hỏi placement -> chỉ hiện qua personalizeCourse.
    { id: 'py_oop', name: 'Nâng cao: Lớp & đối tượng' },
    { id: 'py_algo', name: 'Nâng cao: Thuật toán' },
    // Kỹ năng mốc kiểm tra — không có placement -> buộc phải làm bài test.
    { id: 'py_test1', name: 'Kiểm tra 1: Nền tảng' },
    { id: 'py_test2', name: 'Kiểm tra 2: Rẽ nhánh & lặp' },
    { id: 'py_test3', name: 'Kiểm tra 3: Hàm & dữ liệu' },
    { id: 'py_test4', name: 'Kiểm tra 4: Tổng hợp' }
];

export const PYTHON_THCS_NODES = [
    /* ================= CỤM 1 — NỀN TẢNG (Nhận biết → Thông hiểu) ================= */
    {
        id: 'py-setup', order: 10, area: 'py_env', difficulty: 1, estMinutes: 20,
        kind: 'lesson', bloom: 'nhan_biet', prerequisites: [], teaches: ['py_env'],
        title: 'Làm quen Python & lệnh print()',
        objective: 'Chạy được chương trình Python đầu tiên và in ra màn hình.',
        concepts: ['Trình thông dịch Python', 'Hàm print()', 'Chuỗi trong nháy'],
        theory: 'Python là ngôn ngữ lập trình dễ đọc. Lệnh print() dùng để in thông tin ra màn hình. Nội dung chữ (chuỗi) đặt trong dấu nháy đơn hoặc kép.',
        example: { code: 'print("Xin chào Python")' },
        practice: 'Viết chương trình in ra tên của em và lớp của em trên hai dòng.',
        quiz: [
            { q: 'Lệnh nào dùng để in ra màn hình trong Python?', options: ['echo', 'print()', 'say()', 'write'] },
            { q: 'Chuỗi ký tự trong Python được đặt trong?', options: ['dấu ngoặc ()', 'dấu nháy " " hoặc \' \'', 'dấu ngoặc []', 'không cần dấu gì'] }
        ]
    },
    {
        id: 'py-comments', order: 15, area: 'py_format', difficulty: 1, estMinutes: 20,
        kind: 'lesson', bloom: 'nhan_biet', prerequisites: ['py-setup'], teaches: ['py_format'],
        title: 'Chú thích & in nhiều thông tin',
        objective: 'Viết chú thích cho code và in nhiều giá trị trên một dòng.',
        concepts: ['Chú thích #', 'print nhiều tham số', 'Ký tự xuống dòng \\n'],
        theory: 'Dấu # bắt đầu một chú thích — Python bỏ qua khi chạy, dùng để ghi chú cho người đọc. print() có thể in nhiều giá trị, ngăn cách bởi dấu phẩy; \\n để xuống dòng.',
        example: { code: '# Đây là chú thích\nprint("Điểm:", 8, "và", 9)' },
        practice: 'In ra một câu giới thiệu bản thân và thêm chú thích giải thích dòng code đó.',
        quiz: [
            { q: 'Ký hiệu nào bắt đầu một dòng chú thích trong Python?', options: ['//', '#', '--', '/*'] },
            { q: 'print("A", "B") sẽ in ra?', options: ['AB', 'A B', 'A,B', 'A\\nB'] }
        ]
    },
    {
        id: 'py-vars', order: 20, area: 'py_io', difficulty: 1, estMinutes: 25,
        kind: 'lesson', bloom: 'nhan_biet', prerequisites: ['py-comments'], teaches: ['py_io'],
        title: 'Biến, input() và output',
        objective: 'Tạo biến để lưu dữ liệu và nhận dữ liệu từ người dùng bằng input().',
        concepts: ['Biến', 'Gán giá trị (=)', 'Hàm input()'],
        theory: 'Biến là một cái tên để lưu giá trị. Dùng dấu = để gán. Hàm input() đọc chuỗi người dùng nhập từ bàn phím.',
        example: { code: 'ten = input("Nhập tên: ")\nprint("Chào", ten)' },
        practice: 'Hỏi tuổi người dùng rồi in ra câu chào kèm tuổi.',
        quiz: [
            { q: 'Ký hiệu nào dùng để gán giá trị cho biến?', options: ['==', '=>', '=', ':='] },
            { q: 'Hàm input() trả về kiểu gì?', options: ['số nguyên', 'chuỗi', 'số thực', 'boolean'] }
        ]
    },
    {
        id: 'py-types', order: 30, area: 'py_types', difficulty: 2, estMinutes: 30,
        kind: 'lesson', bloom: 'thong_hieu', prerequisites: ['py-vars'], teaches: ['py_types'],
        title: 'Kiểu dữ liệu & ép kiểu',
        objective: 'Phân biệt số nguyên, số thực, chuỗi, boolean và chuyển đổi giữa chúng.',
        concepts: ['int, float, str, bool', 'Hàm int(), float(), str()'],
        theory: 'Mỗi giá trị có một kiểu: int (số nguyên), float (số thực), str (chuỗi), bool (đúng/sai). Vì input() trả về chuỗi, muốn tính toán phải ép kiểu bằng int() hoặc float().',
        example: { code: 'tuoi = int(input("Tuổi: "))\nprint("Sang năm em", tuoi + 1, "tuổi")' },
        practice: 'Nhập hai số rồi in ra tổng của chúng (nhớ ép kiểu).',
        quiz: [
            { q: 'Kiểu dữ liệu của 3.14 là?', options: ['int', 'float', 'str', 'bool'] },
            { q: 'Muốn cộng số từ input() phải làm gì trước?', options: ['không cần gì', 'ép kiểu bằng int()', 'dùng print()', 'thêm dấu +'] }
        ]
    },
    {
        id: 'py-operators', order: 40, area: 'py_operators', difficulty: 2, estMinutes: 30,
        kind: 'lesson', bloom: 'thong_hieu', prerequisites: ['py-types'], teaches: ['py_operators'],
        title: 'Toán tử số học & so sánh',
        objective: 'Dùng các toán tử +, -, *, /, //, %, ** và các phép so sánh.',
        concepts: ['Toán tử số học', 'Chia lấy nguyên //', 'Chia lấy dư %', 'So sánh ==, <, >'],
        theory: 'Python có các toán tử: + - * / (chia thực), // (chia lấy phần nguyên), % (lấy dư), ** (lũy thừa). Các phép so sánh trả về True/False.',
        example: { code: 'print(17 // 5, 17 % 5)' },
        practice: 'Nhập một số và kiểm tra nó chẵn hay lẻ bằng phép %.',
        quiz: [
            { q: 'Phép nào lấy phần dư của phép chia?', options: ['/', '//', '%', '**'] },
            { q: '10 % 3 bằng bao nhiêu?', options: ['3', '1', '0', '3.33'] }
        ]
    },
    {
        /* ===== MỐC KIỂM TRA 1 ===== */
        id: 'py-test-1', order: 45, area: 'py_test1', difficulty: 2, estMinutes: 20,
        kind: 'test', bloom: 'thong_hieu', prerequisites: ['py-operators'], teaches: ['py_test1'],
        title: '📝 Bài kiểm tra 1 — Nền tảng Python',
        objective: 'Kiểm tra kiến thức: print, biến, input, kiểu dữ liệu, toán tử. Đạt từ 50% để mở cụm tiếp theo.',
        concepts: ['Tổng hợp cụm 1'],
        theory: 'Đây là mốc kiểm tra sau 5 bài đầu. Trả lời các câu hỏi dưới đây. Đạt tối thiểu 50% để tiếp tục; chưa đạt em hãy ôn lại rồi làm lại.',
        quiz: [
            { q: 'Lệnh nào in ra màn hình?', options: ['print()', 'echo()', 'log()', 'show()'] },
            { q: 'input() trả về kiểu dữ liệu nào?', options: ['int', 'float', 'chuỗi (str)', 'bool'] },
            { q: 'Để cộng hai số nhập từ input, cần?', options: ['ép kiểu int()', 'không cần gì', 'dùng //', 'dùng str()'] },
            { q: '20 % 6 bằng?', options: ['3', '2', '1', '0'] },
            { q: '2 ** 3 bằng?', options: ['6', '8', '9', '5'] },
            { q: 'Ký hiệu # dùng để?', options: ['in ra', 'chú thích', 'chia lấy dư', 'gán biến'] }
        ]
    },

    /* ================= CỤM 2 — RẼ NHÁNH & VÒNG LẶP (Vận dụng) ================= */
    {
        id: 'py-cond', order: 50, area: 'py_cond', difficulty: 2, estMinutes: 35,
        kind: 'lesson', bloom: 'thong_hieu', prerequisites: ['py-test-1'], teaches: ['py_cond'],
        title: 'Rẽ nhánh: if / elif / else',
        objective: 'Cho chương trình ra quyết định dựa trên điều kiện.',
        concepts: ['if', 'elif', 'else', 'Thụt lề (indent)'],
        theory: 'Câu lệnh if chạy khối lệnh khi điều kiện đúng. elif kiểm tra điều kiện khác, else chạy khi mọi điều kiện đều sai. Khối lệnh con phải thụt lề.',
        example: { code: 'diem = int(input("Điểm: "))\nif diem >= 5:\n    print("Đạt")\nelse:\n    print("Chưa đạt")' },
        practice: 'Nhập một số, in ra "Dương", "Âm" hoặc "Bằng 0".',
        quiz: [
            { q: 'Từ khóa nào kiểm tra thêm một điều kiện khác sau if?', options: ['elseif', 'elif', 'else if', 'orif'] },
            { q: 'Khối lệnh bên trong if phải được?', options: ['viết hoa', 'thụt lề', 'đặt trong {}', 'kết thúc bằng ;'] }
        ]
    },
    {
        id: 'py-cond-practice', order: 51, area: 'py_cond', difficulty: 1, estMinutes: 20,
        kind: 'remedial', bloom: 'nhan_biet', prerequisites: ['py-test-1'],
        teaches: ['py_cond'], remediates: 'py-cond',
        title: 'Luyện thêm: nếu — thì trong đời sống',
        objective: 'Củng cố tư duy điều kiện bằng ví dụ quen thuộc trước khi lập trình.',
        concepts: ['Điều kiện đúng/sai', 'Tách điều kiện và hành động'],
        theory: 'Mỗi câu "nếu ... thì ..." có một điều kiện và một hành động. Nhận ra được hai phần này giúp viết if dễ hơn.',
        example: { code: 'if troi_mua:\n    mang_o = True' },
        practice: 'Viết 3 câu "nếu-thì" trong đời sống rồi chỉ ra điều kiện và hành động.',
        quiz: [
            { q: 'Trong "nếu đói thì ăn", đâu là điều kiện?', options: ['ăn', 'đói', 'nếu', 'thì'] }
        ]
    },
    {
        id: 'py-logic', order: 55, area: 'py_logic', difficulty: 2, estMinutes: 30,
        kind: 'lesson', bloom: 'van_dung', prerequisites: ['py-cond'], teaches: ['py_logic'],
        title: 'Toán tử logic: and, or, not',
        objective: 'Kết hợp nhiều điều kiện trong một câu if.',
        concepts: ['and', 'or', 'not', 'Điều kiện ghép'],
        theory: 'and đúng khi CẢ HAI điều kiện đúng; or đúng khi CÓ ÍT NHẤT một điều kiện đúng; not đảo ngược đúng/sai. Dùng để ghép nhiều điều kiện.',
        example: { code: 'diem = 8\nif diem >= 5 and diem <= 10:\n    print("Điểm hợp lệ & đạt")' },
        practice: 'Nhập tuổi, in "Được xem phim" nếu tuổi >= 13 and tuổi <= 17.',
        quiz: [
            { q: 'a and b đúng khi nào?', options: ['một trong hai đúng', 'cả hai đúng', 'cả hai sai', 'luôn đúng'] },
            { q: 'not True cho kết quả?', options: ['True', 'False', 'None', 'lỗi'] }
        ]
    },
    {
        id: 'py-loop-for', order: 60, area: 'py_loop_for', difficulty: 2, estMinutes: 35,
        kind: 'lesson', bloom: 'van_dung', prerequisites: ['py-logic'], teaches: ['py_loop_for'],
        title: 'Vòng lặp for & range()',
        objective: 'Lặp một hành động số lần xác định bằng for và range().',
        concepts: ['for', 'range(n)', 'Biến đếm'],
        theory: 'Vòng lặp for chạy qua từng phần tử. range(n) tạo dãy 0..n-1, thường dùng để lặp n lần.',
        example: { code: 'for i in range(5):\n    print("Xin chào", i)' },
        practice: 'In bảng cửu chương 5 (từ 5x1 đến 5x10) bằng vòng for.',
        quiz: [
            { q: 'range(3) tạo ra các số nào?', options: ['1,2,3', '0,1,2', '0,1,2,3', '1,2'] },
            { q: 'Vòng for thường dùng khi?', options: ['số lần lặp đã biết', 'không biết số lần', 'chỉ khi có điều kiện', 'không bao giờ'] }
        ]
    },
    {
        id: 'py-loop-practice', order: 61, area: 'py_loop_for', difficulty: 1, estMinutes: 20,
        kind: 'remedial', bloom: 'thong_hieu', prerequisites: ['py-logic'],
        teaches: ['py_loop_for'], remediates: 'py-loop-for',
        title: 'Luyện thêm: hiểu vòng lặp qua ví dụ nhỏ',
        objective: 'Củng cố ý nghĩa của lặp: tránh chép đi chép lại một lệnh.',
        concepts: ['Đếm số lần lặp', 'So sánh có lặp vs không lặp'],
        theory: 'Thay vì viết print 5 lần, dùng một vòng lặp lặp 5 lần. Vòng lặp giúp chương trình ngắn và dễ sửa.',
        example: { code: 'for i in range(3):\n    print("*")' },
        practice: 'Dùng for in ra dấu * đúng 4 lần, rồi thử đổi thành 6 lần.',
        quiz: [
            { q: 'Vòng lặp giúp ích chính điều gì?', options: ['làm chậm máy', 'tránh viết lại nhiều lần', 'đổi màu', 'thêm âm thanh'] }
        ]
    },
    {
        id: 'py-loop-while', order: 70, area: 'py_loop_while', difficulty: 2, estMinutes: 35,
        kind: 'lesson', bloom: 'van_dung', prerequisites: ['py-loop-for'], teaches: ['py_loop_while'],
        title: 'Vòng lặp while',
        objective: 'Lặp khi chưa biết trước số lần, dựa vào điều kiện.',
        concepts: ['while', 'Điều kiện dừng', 'Tránh lặp vô hạn'],
        theory: 'Vòng while lặp chừng nào điều kiện còn đúng. Phải thay đổi biến điều kiện trong vòng lặp, nếu không sẽ lặp vô hạn.',
        example: { code: 'n = 1\nwhile n <= 3:\n    print(n)\n    n = n + 1' },
        practice: 'Yêu cầu người dùng đoán số bí mật cho tới khi đoán đúng.',
        quiz: [
            { q: 'while lặp khi nào?', options: ['điều kiện còn đúng', 'điều kiện sai', 'đúng 1 lần', 'không bao giờ'] },
            { q: 'Nguy cơ hay gặp với while là?', options: ['lặp vô hạn', 'in sai màu', 'thiếu bộ nhớ chuỗi', 'không chạy được'] }
        ]
    },
    {
        id: 'py-loop-control', order: 75, area: 'py_loop_control', difficulty: 3, estMinutes: 30,
        kind: 'lesson', bloom: 'van_dung', prerequisites: ['py-loop-while'], teaches: ['py_loop_control'],
        title: 'Điều khiển vòng lặp: break & continue',
        objective: 'Dừng sớm hoặc bỏ qua một vòng lặp khi cần.',
        concepts: ['break (dừng hẳn)', 'continue (bỏ lượt)', 'Vòng lặp có điều kiện'],
        theory: 'break thoát khỏi vòng lặp ngay lập tức. continue bỏ qua phần còn lại của lượt hiện tại và chuyển sang lượt kế tiếp.',
        example: { code: 'for i in range(10):\n    if i == 5:\n        break\n    print(i)' },
        practice: 'Duyệt các số 1..20, dùng continue để chỉ in các số chẵn.',
        quiz: [
            { q: 'Lệnh nào thoát khỏi vòng lặp ngay?', options: ['stop', 'break', 'exit', 'return'] },
            { q: 'continue có tác dụng gì?', options: ['dừng hẳn vòng lặp', 'bỏ qua lượt hiện tại', 'lặp lại từ đầu chương trình', 'thoát chương trình'] }
        ]
    },
    {
        /* ===== MỐC KIỂM TRA 2 ===== */
        id: 'py-test-2', order: 78, area: 'py_test2', difficulty: 2, estMinutes: 20,
        kind: 'test', bloom: 'van_dung', prerequisites: ['py-loop-control'], teaches: ['py_test2'],
        title: '📝 Bài kiểm tra 2 — Rẽ nhánh & Vòng lặp',
        objective: 'Kiểm tra: if/elif/else, and/or/not, for, while, break/continue. Đạt 50% để tiếp tục.',
        concepts: ['Tổng hợp cụm 2'],
        theory: 'Mốc kiểm tra sau cụm rẽ nhánh và vòng lặp. Đạt tối thiểu 50% để mở cụm Hàm & Dữ liệu.',
        quiz: [
            { q: 'Từ khóa kiểm tra điều kiện khác sau if?', options: ['elif', 'elseif', 'when', 'orif'] },
            { q: '(5 > 3) and (2 > 4) cho kết quả?', options: ['True', 'False', 'lỗi', 'None'] },
            { q: 'range(2, 6) tạo dãy?', options: ['2,3,4,5', '2,3,4,5,6', '0,1,..5', '2..6'] },
            { q: 'Vòng lặp nào hợp khi CHƯA biết số lần?', options: ['for', 'while', 'range', 'break'] },
            { q: 'break trong vòng lặp sẽ?', options: ['bỏ lượt hiện tại', 'thoát vòng lặp', 'lặp lại', 'in ra'] },
            { q: 'Lỗi hay gặp với while là?', options: ['lặp vô hạn', 'sai màu', 'thiếu dấu ;', 'không có'] }
        ]
    },

    /* ================= CỤM 3 — HÀM & DỮ LIỆU (Vận dụng) ================= */
    {
        id: 'py-func', order: 80, area: 'py_func', difficulty: 2, estMinutes: 40,
        kind: 'lesson', bloom: 'van_dung', prerequisites: ['py-test-2'], teaches: ['py_func'],
        title: 'Hàm: def, tham số & return',
        objective: 'Đóng gói một đoạn xử lý thành hàm dùng lại được.',
        concepts: ['def', 'Tham số', 'return'],
        theory: 'Hàm là một khối lệnh có tên, nhận tham số và có thể trả về kết quả bằng return. Hàm giúp chia nhỏ chương trình và tái sử dụng.',
        example: { code: 'def dien_tich(a, b):\n    return a * b\nprint(dien_tich(3, 4))' },
        practice: 'Viết hàm kiem_tra_chan(n) trả về True nếu n chẵn.',
        quiz: [
            { q: 'Từ khóa nào định nghĩa hàm?', options: ['func', 'def', 'function', 'define'] },
            { q: 'return dùng để?', options: ['in ra màn hình', 'trả về kết quả của hàm', 'lặp lại', 'dừng chương trình'] }
        ]
    },
    {
        id: 'py-func-adv', order: 85, area: 'py_func_adv', difficulty: 3, estMinutes: 35,
        kind: 'lesson', bloom: 'van_dung', prerequisites: ['py-func'], teaches: ['py_func_adv'],
        title: 'Hàm nâng cao: giá trị mặc định & biến cục bộ',
        objective: 'Dùng tham số mặc định và hiểu phạm vi biến trong hàm.',
        concepts: ['Tham số mặc định', 'Biến cục bộ vs toàn cục', 'Nhiều tham số'],
        theory: 'Tham số có thể có giá trị mặc định (dùng khi không truyền). Biến tạo trong hàm là biến cục bộ, chỉ tồn tại trong hàm đó.',
        example: { code: 'def chao(ten, loi="Xin chào"):\n    return loi + " " + ten\nprint(chao("Lan"))' },
        practice: 'Viết hàm tinh_tien(gia, giam=0) trả về giá sau khi giảm giá (%).',
        quiz: [
            { q: 'Tham số mặc định được dùng khi?', options: ['luôn luôn', 'khi không truyền giá trị', 'không bao giờ', 'khi có lỗi'] },
            { q: 'Biến tạo bên trong hàm là?', options: ['toàn cục', 'cục bộ', 'hằng số', 'công khai'] }
        ]
    },
    {
        id: 'py-list', order: 90, area: 'py_list', difficulty: 3, estMinutes: 40,
        kind: 'lesson', bloom: 'van_dung', prerequisites: ['py-func-adv'], teaches: ['py_list'],
        title: 'Danh sách (list)',
        objective: 'Lưu nhiều giá trị trong một danh sách và duyệt qua chúng.',
        concepts: ['[] tạo list', 'Chỉ số (index)', 'append()', 'Duyệt bằng for'],
        theory: 'Danh sách lưu nhiều giá trị theo thứ tự, truy cập bằng chỉ số bắt đầu từ 0. append() thêm phần tử vào cuối.',
        example: { code: 'diem = [7, 8, 9]\ndiem.append(10)\nprint(diem[0], len(diem))' },
        practice: 'Nhập 5 số vào một danh sách rồi in ra số lớn nhất.',
        quiz: [
            { q: 'Phần tử đầu tiên của list có chỉ số?', options: ['1', '0', '-1', 'đầu'] },
            { q: 'Phương thức nào thêm phần tử vào cuối list?', options: ['add()', 'push()', 'append()', 'insert()'] }
        ]
    },
    {
        id: 'py-list-adv', order: 95, area: 'py_list_adv', difficulty: 3, estMinutes: 35,
        kind: 'lesson', bloom: 'van_dung_cao', prerequisites: ['py-list'], teaches: ['py_list_adv'],
        title: 'Danh sách nâng cao: cắt, sắp xếp, tổng hợp',
        objective: 'Cắt lát danh sách, sắp xếp và tính toán trên danh sách.',
        concepts: ['Cắt lát [a:b]', 'sort()', 'sum(), max(), min()'],
        theory: 'Có thể lấy một đoạn của danh sách bằng [a:b], sắp xếp bằng sort(), và tính nhanh bằng sum(), max(), min(), len().',
        example: { code: 'a = [5, 2, 9, 1]\na.sort()\nprint(a, sum(a), max(a))' },
        practice: 'Nhập điểm của 5 bạn, in ra điểm cao nhất, thấp nhất và trung bình.',
        quiz: [
            { q: 'a[1:3] lấy các phần tử ở chỉ số?', options: ['1 và 2', '1,2,3', '0,1,2', '2,3'] },
            { q: 'Hàm nào tính tổng danh sách số?', options: ['total()', 'sum()', 'add()', 'plus()'] }
        ]
    },
    {
        id: 'py-string', order: 100, area: 'py_string', difficulty: 3, estMinutes: 35,
        kind: 'lesson', bloom: 'van_dung', prerequisites: ['py-list-adv'], teaches: ['py_string'],
        title: 'Chuỗi ký tự (string)',
        objective: 'Xử lý chuỗi: nối, cắt, đổi hoa/thường, đếm ký tự.',
        concepts: ['len()', 'upper()/lower()', 'Cắt chuỗi [a:b]', 'Nối chuỗi +'],
        theory: 'Chuỗi là dãy ký tự. Có thể lấy độ dài bằng len(), đổi hoa/thường bằng upper()/lower(), cắt bằng [bắt_đầu:kết_thúc].',
        example: { code: 's = "Python"\nprint(s.upper(), s[0:3])' },
        practice: 'Nhập một từ, in ra từ đó viết ngược (dùng s[::-1]).',
        quiz: [
            { q: 'len("STEM") trả về?', options: ['3', '4', '5', 'STEM'] },
            { q: '"abc".upper() cho kết quả?', options: ['abc', 'ABC', 'Abc', 'lỗi'] }
        ]
    },
    {
        /* ===== MỐC KIỂM TRA 3 ===== */
        id: 'py-test-3', order: 105, area: 'py_test3', difficulty: 3, estMinutes: 20,
        kind: 'test', bloom: 'van_dung', prerequisites: ['py-string'], teaches: ['py_test3'],
        title: '📝 Bài kiểm tra 3 — Hàm & Dữ liệu',
        objective: 'Kiểm tra: hàm, tham số mặc định, danh sách, chuỗi. Đạt 50% để tiếp tục.',
        concepts: ['Tổng hợp cụm 3'],
        theory: 'Mốc kiểm tra sau cụm Hàm & Dữ liệu. Đạt tối thiểu 50% để mở cụm Tổng hợp.',
        quiz: [
            { q: 'Từ khóa định nghĩa hàm?', options: ['def', 'func', 'fn', 'lambda'] },
            { q: 'return trong hàm để?', options: ['in ra', 'trả kết quả', 'lặp', 'dừng máy'] },
            { q: 'Chỉ số phần tử đầu list là?', options: ['1', '0', '-1', 'A'] },
            { q: 'append() làm gì?', options: ['xóa phần tử', 'thêm vào cuối', 'sắp xếp', 'đảo ngược'] },
            { q: '"abc"[::-1] cho?', options: ['abc', 'cba', 'ABC', 'a'] },
            { q: 'sum([1,2,3]) bằng?', options: ['6', '123', '3', 'lỗi'] }
        ]
    },

    /* ================= CỤM 4 — TỔNG HỢP & ỨNG DỤNG (Vận dụng cao) ================= */
    {
        id: 'py-dict', order: 110, area: 'py_dict', difficulty: 3, estMinutes: 35,
        kind: 'lesson', bloom: 'van_dung_cao', prerequisites: ['py-test-3'], teaches: ['py_dict'],
        title: 'Từ điển (dict): cặp khóa – giá trị',
        objective: 'Lưu dữ liệu theo cặp khóa–giá trị và tra cứu nhanh.',
        concepts: ['{} tạo dict', 'Truy cập bằng khóa', 'Thêm/sửa giá trị', 'Duyệt dict'],
        theory: 'Từ điển lưu dữ liệu dạng khóa: giá trị, ví dụ điểm của từng môn. Truy cập bằng khóa thay vì chỉ số. Rất hợp để lưu hồ sơ, cấu hình.',
        example: { code: 'diem = {"Toan": 9, "Van": 8}\nprint(diem["Toan"])\ndiem["Ly"] = 7' },
        practice: 'Tạo dict lưu tên và tuổi của 3 bạn, rồi in tuổi của một bạn.',
        quiz: [
            { q: 'Từ điển truy cập giá trị bằng?', options: ['chỉ số 0,1,2', 'khóa', 'màu', 'độ dài'] },
            { q: 'Ký hiệu nào tạo một từ điển?', options: ['[]', '()', '{}', '<>'] }
        ]
    },
    {
        id: 'py-module', order: 120, area: 'py_module', difficulty: 3, estMinutes: 30,
        kind: 'lesson', bloom: 'van_dung', prerequisites: ['py-dict'], teaches: ['py_module'],
        title: 'Thư viện & mô-đun: random, math',
        objective: 'Dùng thư viện có sẵn để mở rộng khả năng chương trình.',
        concepts: ['import', 'random.randint()', 'math.sqrt()'],
        theory: 'Python có nhiều thư viện dựng sẵn. Dùng import để nạp. random tạo số ngẫu nhiên, math cung cấp hàm toán học như căn bậc hai.',
        example: { code: 'import random\nprint(random.randint(1, 6))' },
        practice: 'Viết chương trình tung xúc xắc: in ra một số ngẫu nhiên 1–6.',
        quiz: [
            { q: 'Lệnh nào nạp một thư viện?', options: ['include', 'import', 'use', 'require'] },
            { q: 'random.randint(1, 6) trả về?', options: ['luôn là 6', 'số ngẫu nhiên 1..6', 'chuỗi', 'lỗi'] }
        ]
    },
    {
        id: 'py-error', order: 130, area: 'py_error', difficulty: 3, estMinutes: 30,
        kind: 'lesson', bloom: 'van_dung_cao', prerequisites: ['py-module'], teaches: ['py_error'],
        title: 'Gỡ lỗi & xử lý ngoại lệ (try/except)',
        objective: 'Đọc thông báo lỗi và xử lý lỗi để chương trình không "chết".',
        concepts: ['Lỗi cú pháp vs lỗi chạy', 'try / except', 'Kiểm tra dữ liệu nhập'],
        theory: 'Lỗi cú pháp là viết sai; lỗi chạy xảy ra khi chương trình đang chạy (vd chia cho 0, nhập chữ khi cần số). Dùng try/except để bắt lỗi và xử lý êm.',
        example: { code: 'try:\n    n = int(input("Số: "))\n    print(10 / n)\nexcept:\n    print("Dữ liệu không hợp lệ")' },
        practice: 'Nhập hai số và chia, dùng try/except để báo lỗi khi chia cho 0.',
        quiz: [
            { q: 'try/except dùng để?', options: ['tăng tốc', 'bắt và xử lý lỗi', 'in màu', 'tạo hàm'] },
            { q: 'Chia 10 / 0 gây ra?', options: ['bằng 0', 'lỗi chạy', 'bằng 10', 'True'] }
        ]
    },
    {
        /* ===== MỐC KIỂM TRA 4 (cuối khóa) ===== */
        id: 'py-test-4', order: 140, area: 'py_test4', difficulty: 3, estMinutes: 25,
        kind: 'test', bloom: 'van_dung_cao', prerequisites: ['py-error'], teaches: ['py_test4'],
        title: '📝 Bài kiểm tra 4 — Tổng hợp cuối khóa',
        objective: 'Kiểm tra tổng hợp: dict, thư viện, xử lý lỗi và toàn bộ kiến thức. Đạt 50% để mở dự án.',
        concepts: ['Tổng hợp toàn khóa'],
        theory: 'Bài kiểm tra tổng hợp cuối khóa. Đạt tối thiểu 50% để mở khóa Dự án tổng hợp.',
        quiz: [
            { q: 'dict truy cập giá trị bằng?', options: ['chỉ số', 'khóa', 'màu', 'độ dài'] },
            { q: 'import dùng để?', options: ['xóa file', 'nạp thư viện', 'in ra', 'lặp'] },
            { q: 'try/except để?', options: ['bắt lỗi', 'tăng tốc', 'sắp xếp', 'in màu'] },
            { q: 'random.randint(1,6) mô phỏng?', options: ['đồng hồ', 'xúc xắc', 'máy tính', 'nhiệt kế'] },
            { q: 'Hàm giúp chương trình?', options: ['dài hơn', 'tái sử dụng & gọn', 'chậm hơn', 'khó đọc'] },
            { q: 'Vòng lặp for phù hợp khi?', options: ['biết số lần lặp', 'không biết', 'chỉ 1 lần', 'không bao giờ'] }
        ]
    },

    /* ================= NÂNG CAO (gate bởi personalizeCourse) ================= */
    {
        id: 'py-algo', order: 150, area: 'py_algo', difficulty: 3, estMinutes: 45,
        kind: 'lesson', bloom: 'van_dung_cao', optional: true, minLevel: 'van_dung',
        prerequisites: ['py-list-adv'], teaches: ['py_algo'],
        title: 'Nâng cao: Thuật toán tìm kiếm & sắp xếp',
        objective: 'Cài đặt tìm kiếm tuyến tính và sắp xếp nổi bọt đơn giản.',
        concepts: ['Tìm kiếm tuyến tính', 'Sắp xếp nổi bọt', 'Vòng lặp lồng nhau'],
        theory: 'Tìm kiếm tuyến tính duyệt từng phần tử để tìm giá trị. Sắp xếp nổi bọt đổi chỗ các cặp kề nhau nhiều lượt cho tới khi dãy có thứ tự.',
        example: { code: 'for i in range(len(a)):\n    for j in range(len(a)-1-i):\n        if a[j] > a[j+1]:\n            a[j], a[j+1] = a[j+1], a[j]' },
        practice: 'Sắp xếp một danh sách 6 số theo thứ tự tăng dần.',
        quiz: [
            { q: 'Sắp xếp nổi bọt dựa trên thao tác nào?', options: ['nhân đôi', 'đổi chỗ cặp kề nhau', 'xóa phần tử', 'cộng dồn'] }
        ]
    },
    {
        id: 'py-oop', order: 160, area: 'py_oop', difficulty: 3, estMinutes: 45,
        kind: 'lesson', bloom: 'van_dung_cao', optional: true, minLevel: 'van_dung_cao',
        prerequisites: ['py-func-adv'], teaches: ['py_oop'],
        title: 'Nâng cao: Lớp và đối tượng (class)',
        objective: 'Tạo lớp với thuộc tính và phương thức, khởi tạo đối tượng.',
        concepts: ['class', '__init__', 'self', 'Đối tượng'],
        theory: 'Lớp (class) là khuôn mẫu mô tả dữ liệu (thuộc tính) và hành vi (phương thức). __init__ khởi tạo đối tượng, self trỏ tới chính đối tượng đó.',
        example: { code: 'class HinhTron:\n    def __init__(self, r):\n        self.r = r\n    def dien_tich(self):\n        return 3.14 * self.r * self.r' },
        practice: 'Tạo lớp HocSinh có tên và điểm, phương thức in thông tin.',
        quiz: [
            { q: 'Phương thức khởi tạo đối tượng tên là?', options: ['start', '__init__', 'new', 'create'] }
        ]
    },

    /* ================= DỰ ÁN TỔNG HỢP ================= */
    {
        id: 'py-project', order: 200, area: 'py_project', difficulty: 3, estMinutes: 60,
        kind: 'project', bloom: 'van_dung', prerequisites: ['py-test-4'],
        teaches: ['py_project', 'py_list'],
        title: 'Dự án: Trò chơi đoán số & quản lý điểm',
        objective: 'Kết hợp biến, điều kiện, vòng lặp, hàm, danh sách, thư viện vào một chương trình hoàn chỉnh.',
        concepts: ['Tổng hợp kiến thức', 'Chia hàm', 'random', 'Lưu điểm bằng list'],
        theory: 'Một chương trình thực tế ghép nhiều kỹ năng: dùng random chọn số, nhận input, xử lý bằng điều kiện/vòng lặp, đóng gói bằng hàm, lưu kết quả bằng danh sách.',
        example: { code: 'import random\nso = random.randint(1, 100)\n# vòng while cho người chơi đoán, đếm số lần, lưu lịch sử' },
        practice: 'Hoàn thiện trò chơi đoán số: máy chọn số ngẫu nhiên, người chơi đoán, gợi ý cao/thấp, đếm số lần và lưu điểm các lượt vào danh sách.',
        quiz: [
            { q: 'Dự án tốt nên chia chương trình thành?', options: ['một dòng duy nhất', 'các hàm nhỏ', 'nhiều file rời rạc', 'không cần cấu trúc'] }
        ]
    }
];

/**
 * Bài kiểm tra đầu vào. Mỗi câu gắn { skill, level } để classifyLevels() phân
 * mức theo thang Bloom. Phủ đại diện các kỹ năng cốt lõi ở đủ 4 mức.
 */
export const PYTHON_THCS_PLACEMENT = {
    passThreshold: 0.6,
    questions: [
        // --- NHẬN BIẾT ---
        { id: 'q-env-nb', skill: 'py_env', level: 'nhan_biet', difficulty: 1,
            prompt: 'Lệnh nào in ra màn hình trong Python?',
            options: ['echo', 'print()', 'say', 'output'] },
        { id: 'q-io-nb', skill: 'py_io', level: 'nhan_biet', difficulty: 1,
            prompt: 'Lệnh nào đọc dữ liệu người dùng nhập vào?',
            options: ['get()', 'input()', 'read()', 'scan()'] },
        // --- THÔNG HIỂU ---
        { id: 'q-types-th', skill: 'py_types', level: 'thong_hieu', difficulty: 2,
            prompt: 'input() trả về kiểu dữ liệu gì?',
            options: ['số nguyên', 'chuỗi (str)', 'số thực', 'boolean'] },
        { id: 'q-ops-th', skill: 'py_operators', level: 'thong_hieu', difficulty: 2,
            prompt: '17 % 5 cho kết quả bao nhiêu?',
            options: ['3', '2', '3.4', '85'] },
        { id: 'q-cond-th', skill: 'py_cond', level: 'thong_hieu', difficulty: 2,
            prompt: 'Từ khóa nào kiểm tra thêm một điều kiện khác sau if?',
            options: ['elseif', 'elif', 'else if', 'when'] },
        { id: 'q-logic-th', skill: 'py_logic', level: 'thong_hieu', difficulty: 2,
            prompt: '(5 > 3) and (2 > 4) cho kết quả?',
            options: ['True', 'False', 'lỗi', 'None'] },
        // --- VẬN DỤNG ---
        { id: 'q-for-vd', skill: 'py_loop_for', level: 'van_dung', difficulty: 2,
            prompt: 'range(4) tạo ra dãy số nào?',
            options: ['1,2,3,4', '0,1,2,3', '0,1,2,3,4', '1,2,3'] },
        { id: 'q-func-vd', skill: 'py_func', level: 'van_dung', difficulty: 2,
            prompt: 'Lệnh nào trả kết quả về từ một hàm?',
            options: ['print', 'return', 'give', 'output'] },
        { id: 'q-list-vd', skill: 'py_list', level: 'van_dung', difficulty: 3,
            prompt: 'Phần tử đầu tiên của danh sách có chỉ số là?',
            options: ['1', '0', '-1', 'first'] },
        { id: 'q-dict-vd', skill: 'py_dict', level: 'van_dung', difficulty: 3,
            prompt: 'Từ điển (dict) truy cập giá trị bằng?',
            options: ['chỉ số 0,1,2', 'khóa', 'màu sắc', 'độ dài'] },
        // --- VẬN DỤNG CAO ---
        { id: 'q-str-vdc', skill: 'py_string', level: 'van_dung_cao', difficulty: 3,
            prompt: 'Biểu thức s[::-1] cho kết quả gì với chuỗi s?',
            options: ['chuỗi gốc', 'chuỗi viết ngược', 'ký tự đầu', 'độ dài chuỗi'] },
        { id: 'q-for-vdc', skill: 'py_loop_for', level: 'van_dung_cao', difficulty: 3,
            prompt: 'Vòng lặp lồng nhau (for trong for) thường dùng để?',
            options: ['in một dòng', 'duyệt bảng/ma trận 2 chiều', 'khai báo biến', 'ép kiểu'] }
    ]
};

export const PYTHON_THCS_COURSE = {
    id: 'python-thcs',
    title: 'Lập trình Python cho THCS',
    subtitle: '18 bài + 4 bài kiểm tra mốc · theo mức: Nhận biết → Thông hiểu → Vận dụng → Vận dụng cao',
    language: 'python',
    level: 'thcs',
    circular: '5512',
    kind: 'linear-bloom',
    skills: PYTHON_THCS_SKILLS,
    nodes: PYTHON_THCS_NODES,
    placement: PYTHON_THCS_PLACEMENT
};

export default PYTHON_THCS_COURSE;
