/* =========================================
   ReSTEM AI — Khóa học STEM theo mô hình 5E (THCS)
   =========================================
   Mỗi CHỦ ĐỀ (unit) đi qua đủ 5 pha 5E:
     Engage (Gắn kết) -> Explore (Khám phá) -> Explain (Giải thích)
     -> Elaborate (Vận dụng/Mở rộng) -> Evaluate (Đánh giá).

   MẤU CHỐT KỸ THUẬT: mỗi pha teaches MỘT kỹ năng RIÊNG (`${unitId}_${phase}`) và
   KHÔNG có câu hỏi placement cho các kỹ năng này -> mastery của chúng chỉ tăng
   khi pha thực sự hoàn thành. Nhờ vậy bộ máy đề xuất (../recommendation.js) KHÔNG
   thể "nhảy cóc" bỏ qua pha nào — học sinh buộc phải hoàn thành tuần tự đủ 5E.
   (Nếu các pha dùng chung một kỹ năng, hoàn thành pha đầu sẽ vô tình đánh dấu các
   pha sau là "đã nắm" và bị bỏ qua.)

   Pha EXPLORE gắn `widget:'detect'`: học sinh mở công cụ nhận diện vật liệu để
   LÀM SẢN PHẨM THẬT; mức độ đi được trong pipeline detect (upload→nhận diện→gợi
   ý→hướng dẫn→hoàn thành) trở thành điểm (lastScore) cho pha Khám phá.

   Placement của STEM phân mức NĂNG LỰC KHOA HỌC chung (sci_*) theo thang Bloom,
   dùng để hiển thị + định tuyến chủ đề (personalizeCourse), không dùng để cho
   phép bỏ qua pha.
   ========================================= */

/** Năng lực khoa học chung — dùng cho placement + hiển thị mức. */
export const STEM_THCS_SKILLS = [
    { id: 'sci_observe', name: 'Quan sát & đặt câu hỏi' },
    { id: 'sci_explain', name: 'Giải thích khoa học' },
    { id: 'sci_design', name: 'Thiết kế kỹ thuật' },
    { id: 'sci_make', name: 'Chế tạo sản phẩm' },
    { id: 'sci_evaluate', name: 'Đánh giá & phản biện' }
];

export const STEM_PHASES = ['engage', 'explore', 'explain', 'elaborate', 'evaluate'];

export const PHASE_META = {
    engage: { label: 'Gắn kết', icon: 'ri-lightbulb-flash-line' },
    explore: { label: 'Khám phá', icon: 'ri-search-eye-line' },
    explain: { label: 'Giải thích', icon: 'ri-book-open-line' },
    elaborate: { label: 'Vận dụng & Mở rộng', icon: 'ri-tools-line' },
    evaluate: { label: 'Đánh giá', icon: 'ri-award-line' }
};

/* ---------- Bậc nhận thức theo TỪNG PHA của chu trình 5E ----------
   Bậc thang: nhan_biet -> thong_hieu -> van_dung -> van_dung_cao.

   VÌ SAO PHẢI TÍNH THEO PHA, KHÔNG DÙNG CHUNG BẬC CỦA CHỦ ĐỀ:
   Trước đây mọi node đều nhận `bloom: u.bloom`, nên cả 5 pha của chủ đề 1 đều là
   'van_dung'. Cổng mở bài (`ladderAllows` — frontend/courses/app.js) chỉ cho mở
   bài có bậc <= bậc em đang đứng, mà học sinh mới luôn bắt đầu ở 'nhan_biet'.
   Hệ quả: NGAY BÀI ĐẦU TIÊN đã khoá, và vì khoá STEM không có bài 'thong_hieu'
   nào nên cũng không có đường nào leo lên — khoá học không thể bắt đầu.

   Bản thân 5E đã là một đường dốc: Gắn kết chỉ cần nhận ra vấn đề, tới Vận dụng
   và Đánh giá mới thực sự làm sản phẩm. Nên bậc đi theo pha, còn `u.bloom` chỉ
   quyết định ĐỘ CAO của cả chủ đề (chủ đề khó thì cả dốc dịch lên một nấc). */
const LADDER_ORDER = ['nhan_biet', 'thong_hieu', 'van_dung', 'van_dung_cao'];

/** Độ dốc trong một chủ đề: pha càng sau càng cao. */
const PHASE_STEP = { engage: 0, explore: 1, explain: 1, elaborate: 2, evaluate: 2 };

/**
 * Bậc của một node = chân dốc của chủ đề + nấc của pha.
 * Chân dốc lấy sao cho pha CUỐI của chủ đề đúng bằng `u.bloom` đã soạn tay:
 * chủ đề 'van_dung' chạy nhan_biet -> van_dung, chủ đề 'van_dung_cao' chạy
 * thong_hieu -> van_dung_cao. Nhờ vậy nhãn khó/dễ của người soạn vẫn được tôn
 * trọng, chỉ khác là giờ có đường vào.
 */
function bloomOfPhase(unitBloom, phase) {
    const dinh = LADDER_ORDER.indexOf(unitBloom);
    if (dinh < 0) return unitBloom;                       // nhãn lạ -> giữ nguyên
    const chan = Math.max(0, dinh - 2);                   // 2 = nấc cao nhất trong PHASE_STEP
    return LADDER_ORDER[Math.min(LADDER_ORDER.length - 1, chan + PHASE_STEP[phase])];
}

/**
 * Nở một "unit spec" thành 5 phase-node chuỗi prerequisite + 1 bài bổ trợ tùy chọn.
 * @param {object} u  spec chủ đề (id, order, title, difficulty, bloom, phases{...}, prevUnitEvaluateId?)
 * @returns {object[]} mảng node theo đúng shape engine hiểu.
 */
function buildUnit(u) {
    const base = u.order;
    const skillOf = (p) => `${u.id}_${p}`;
    const nodeId = (p) => `${u.id}-${p}`;

    // Pha đầu (engage) của unit này nối tiếp pha đánh giá của unit trước (nếu có).
    const firstPrereq = u.prevUnitEvaluateId ? [u.prevUnitEvaluateId] : [];

    const nodes = STEM_PHASES.map((phase, i) => {
        const spec = u.phases[phase];
        const prev = i === 0 ? firstPrereq : [nodeId(STEM_PHASES[i - 1])];
        return {
            id: nodeId(phase),
            order: base + i,
            area: u.id,
            unitId: u.id,
            phase,
            difficulty: u.difficulty,
            estMinutes: spec.estMinutes || 30,
            kind: phase === 'evaluate' ? 'project' : 'lesson',
            bloom: bloomOfPhase(u.bloom, phase),
            prerequisites: prev,
            teaches: [skillOf(phase)],
            ...(phase === 'explore' && spec.widget ? { widget: spec.widget } : {}),
            ...(u.minUnitLevel ? { minUnitLevel: u.minUnitLevel } : {}),
            unitTitle: u.title,
            title: `5E · ${PHASE_META[phase].label} · ${spec.title}`,
            objective: spec.objective || '',
            concepts: spec.concepts || [],
            theory: spec.theory || '',
            activity: spec.activity || '',
            quiz: spec.quiz || []
        };
    });

    // Bài bổ trợ cho pha "explain" (pha hay khó với HS) — engine chèn khi vật lộn.
    if (u.phases.explain?.remedial) {
        const r = u.phases.explain.remedial;
        nodes.push({
            id: `${u.id}-explain-remedial`, order: base + 2.5, area: u.id, unitId: u.id,
            phase: 'explain', difficulty: 1, estMinutes: r.estMinutes || 20,
            kind: 'remedial', bloom: 'nhan_biet',
            prerequisites: [nodeId('explore')], teaches: [skillOf('explain')],
            remediates: nodeId('explain'),
            title: `Bổ trợ · ${r.title}`, objective: r.objective || '',
            concepts: r.concepts || [], theory: r.theory || '', activity: r.activity || '', quiz: r.quiz || []
        });
    }

    return nodes;
}

/* ---------- CHỦ ĐỀ MẪU 1: Bộ lọc nước từ vật liệu tái chế ---------- */
const UNIT_WATER = {
    id: 'u1', order: 100, title: 'Bộ lọc nước từ vật liệu tái chế',
    difficulty: 2, bloom: 'van_dung',
    phases: {
        engage: {
            title: 'Vì sao nước sạch lại quan trọng?', estMinutes: 20,
            objective: 'Khơi gợi tò mò về vấn đề nước sạch và ô nhiễm.',
            concepts: ['Nước sạch', 'Ô nhiễm nguồn nước', 'Vai trò của lọc nước'],
            theory: 'Nhiều nơi trên thế giới thiếu nước sạch. Quan sát một cốc nước đục và đặt câu hỏi: làm sao để nước trong hơn bằng những vật liệu quanh ta?',
            activity: 'Xem ảnh nước bẩn/sạch, viết ra 3 câu hỏi em muốn tìm hiểu về lọc nước.'
        },
        explore: {
            title: 'Chế tạo bộ lọc nước từ rác tái chế', estMinutes: 45, widget: 'detect',
            objective: 'Tự tay làm một bộ lọc nước từ vật liệu tái chế (chai nhựa, cát, sỏi, bông...).',
            concepts: ['Vật liệu lọc', 'Thứ tự các lớp lọc', 'Thử nghiệm'],
            theory: 'Dùng công cụ nhận diện vật liệu để xem em đang có gì (chai nhựa, bìa, nắp chai...) và nhận gợi ý sản phẩm. Sau đó làm theo hướng dẫn để tạo bộ lọc.',
            activity: 'Mở công cụ Khám phá, chụp/tải ảnh vật liệu em có, chọn sản phẩm bộ lọc và làm theo các bước tới khi hoàn thành.'
        },
        explain: {
            title: 'Nguyên lý lọc & vai trò từng vật liệu', estMinutes: 30,
            objective: 'Giải thích vì sao các lớp vật liệu giúp làm sạch nước.',
            concepts: ['Lọc cơ học', 'Kích thước lỗ lọc', 'Vai trò của than/cát/sỏi'],
            theory: 'Các lớp sỏi–cát–bông giữ lại cặn bẩn theo kích thước; than hoạt tính hấp phụ mùi và tạp chất. Nước chảy qua nhiều lớp nên sạch dần.',
            activity: 'Vẽ sơ đồ bộ lọc và chú thích tác dụng của từng lớp.',
            remedial: {
                title: 'Lọc nước bằng ví dụ đơn giản', estMinutes: 20,
                objective: 'Hiểu ý tưởng "giữ lại cặn to, cho nước đi qua" bằng ví dụ rây bột.',
                concepts: ['Rây/lưới lọc', 'To thì giữ, nhỏ thì qua'],
                theory: 'Giống như cái rây giữ lại bột vón cục mà cho bột mịn đi qua, lớp lọc giữ cặn to và cho nước đi qua.',
                activity: 'Kể một vật dụng ở nhà hoạt động như bộ lọc và giải thích.'
            }
        },
        elaborate: {
            title: 'Cải tiến bộ lọc cho nước trong hơn', estMinutes: 35,
            objective: 'Áp dụng kiến thức để cải tiến bộ lọc (thêm lớp, đổi vật liệu).',
            concepts: ['Cải tiến thiết kế', 'So sánh trước/sau', 'Biến số thí nghiệm'],
            theory: 'Thay đổi một yếu tố mỗi lần (thêm lớp than, nén chặt cát...) rồi so sánh độ trong của nước để biết cải tiến nào hiệu quả.',
            activity: 'Thử một cải tiến, so sánh nước trước và sau, ghi lại kết quả.'
        },
        evaluate: {
            title: 'Kiểm tra & báo cáo sản phẩm', estMinutes: 25,
            objective: 'Đánh giá hiệu quả bộ lọc và trình bày kết quả.',
            concepts: ['Tiêu chí đánh giá', 'Báo cáo khoa học'],
            theory: 'Đánh giá dựa trên: độ trong của nước, vật liệu tái chế đã dùng, và khả năng giải thích nguyên lý.',
            activity: 'Hoàn thành bài đánh giá ngắn dưới đây và mô tả sản phẩm của em.',
            quiz: [
                { q: 'Lớp nào thường dùng để khử mùi và tạp chất trong bộ lọc?', options: ['sỏi to', 'than hoạt tính', 'bông gòn', 'chai nhựa'] },
                { q: 'Khi cải tiến bộ lọc, ta nên thay đổi mấy yếu tố mỗi lần để so sánh?', options: ['thật nhiều cùng lúc', 'một yếu tố', 'không thay đổi gì', 'thay toàn bộ'] },
                { q: 'Bộ lọc làm sạch nước chủ yếu nhờ?', options: ['đun sôi', 'giữ lại cặn theo lớp', 'thêm màu', 'lắc mạnh'] }
            ]
        }
    }
};

/* ---------- CHỦ ĐỀ 2: Tua-bin gió mini từ vật liệu tái chế ---------- */
const UNIT_WIND = {
    id: 'u2', order: 200, title: 'Tua-bin gió mini từ vật liệu tái chế',
    difficulty: 2, bloom: 'van_dung', prevUnitEvaluateId: 'u1-evaluate',
    phases: {
        engage: {
            title: 'Gió có thể tạo ra điện không?', estMinutes: 20,
            objective: 'Khơi gợi tò mò về năng lượng gió — nguồn năng lượng sạch.',
            concepts: ['Năng lượng tái tạo', 'Gió → chuyển động', 'Điện gió'],
            theory: 'Những cánh đồng điện gió khổng lồ biến sức gió thành điện sạch. Quan sát chong chóng quay và đặt câu hỏi: làm sao để cánh quạt quay nhanh và mạnh nhất từ vật liệu bỏ đi?',
            activity: 'Xem ảnh/clip tua-bin gió, viết 3 câu hỏi em muốn tìm hiểu về cách gió làm quay cánh quạt.'
        },
        explore: {
            title: 'Chế tạo cánh quạt tua-bin từ rác tái chế', estMinutes: 45, widget: 'detect',
            objective: 'Tự tay làm một tua-bin gió mini từ vật liệu tái chế (chai nhựa, bìa, nắp chai, que...).',
            concepts: ['Cánh quạt', 'Trục quay', 'Vật liệu nhẹ & cứng'],
            theory: 'Dùng công cụ nhận diện vật liệu để xem em đang có gì và nhận gợi ý sản phẩm. Sau đó làm theo hướng dẫn để lắp cánh quạt gắn lên một trục quay được.',
            activity: 'Mở công cụ Khám phá, chụp/tải ảnh vật liệu em có, chọn sản phẩm tua-bin gió và làm theo các bước tới khi cánh quạt quay được.'
        },
        explain: {
            title: 'Vì sao cánh quạt quay? Hình dạng & góc nghiêng', estMinutes: 30,
            objective: 'Giải thích cách gió đẩy cánh nghiêng làm trục quay.',
            concepts: ['Lực đẩy của gió', 'Góc nghiêng cánh', 'Số lượng & độ cân của cánh'],
            theory: 'Gió thổi vào mặt nghiêng của cánh tạo lực đẩy làm cánh quay quanh trục. Góc nghiêng vừa phải và các cánh cân đối giúp quay đều và nhanh hơn.',
            activity: 'Vẽ sơ đồ tua-bin, đánh dấu chiều gió và giải thích vì sao cánh nghiêng lại quay.',
            remedial: {
                title: 'Hiểu lực gió qua chong chóng giấy', estMinutes: 20,
                objective: 'Cảm nhận "gió đẩy mặt nghiêng thì quay" bằng chong chóng giấy đơn giản.',
                concepts: ['Mặt hứng gió', 'Nghiêng thì quay'],
                theory: 'Chong chóng giấy quay vì các cánh được gấp nghiêng để hứng gió. Không nghiêng thì gió thổi thẳng qua, không quay.',
                activity: 'Gấp một chong chóng giấy, thổi thử và mô tả khi nào nó quay nhanh nhất.'
            }
        },
        elaborate: {
            title: 'Cải tiến để tua-bin quay nhanh hơn', estMinutes: 35,
            objective: 'Thay đổi số cánh/góc nghiêng và so sánh tốc độ quay.',
            concepts: ['Biến số thí nghiệm', 'Số cánh', 'Góc & kích thước cánh'],
            theory: 'Thay đổi MỘT yếu tố mỗi lần (số cánh, góc nghiêng, độ dài cánh) rồi đếm số vòng quay trong 10 giây để biết cải tiến nào hiệu quả.',
            activity: 'Thử một cải tiến (vd tăng số cánh), đếm số vòng quay trước và sau, ghi lại kết quả.'
        },
        evaluate: {
            title: 'Đo tốc độ quay & báo cáo sản phẩm', estMinutes: 25,
            objective: 'Đánh giá hiệu quả tua-bin và trình bày kết quả.',
            concepts: ['Tiêu chí đánh giá', 'Đo lường', 'Báo cáo khoa học'],
            theory: 'Đánh giá dựa trên: tốc độ quay (vòng/10 giây), độ bền, vật liệu tái chế đã dùng, và khả năng giải thích nguyên lý.',
            activity: 'Hoàn thành bài đánh giá ngắn dưới đây và mô tả tua-bin của em.',
            quiz: [
                { q: 'Gió làm cánh quạt quay được là nhờ?', options: ['màu của cánh', 'lực đẩy vào mặt nghiêng', 'trọng lượng lớn', 'điện'] },
                { q: 'Muốn biết cải tiến nào giúp quay nhanh hơn, ta nên?', options: ['đổi nhiều thứ cùng lúc', 'đổi một yếu tố rồi so sánh', 'không đo', 'đoán'] },
                { q: 'Đơn vị hợp lý để đo tốc độ tua-bin mini là?', options: ['kg', 'số vòng quay trong 10 giây', 'mét', 'độ C'] }
            ]
        }
    }
};

/* ---------- CHỦ ĐỀ 3: Chậu cây tự tưới từ chai nhựa ---------- */
const UNIT_GREENHOUSE = {
    id: 'u3', order: 300, title: 'Chậu cây tự tưới từ chai nhựa tái chế',
    difficulty: 3, bloom: 'van_dung_cao', prevUnitEvaluateId: 'u2-evaluate',
    phases: {
        engage: {
            title: 'Làm sao để cây không bị khô khi ta đi vắng?', estMinutes: 20,
            objective: 'Khơi gợi vấn đề tưới nước đều cho cây và tiết kiệm nước.',
            concepts: ['Nhu cầu nước của cây', 'Tưới tự động', 'Tiết kiệm nước'],
            theory: 'Cây cần nước đều đặn nhưng không phải lúc nào ta cũng ở nhà để tưới. Quan sát một chậu cây héo và đặt câu hỏi: làm sao để cây tự "uống" nước khi cần?',
            activity: 'Viết 3 câu hỏi về cách giữ cho cây đủ nước khi không có người tưới.'
        },
        explore: {
            title: 'Làm chậu tự tưới từ chai nhựa', estMinutes: 45, widget: 'detect',
            objective: 'Tự tay làm chậu cây tự tưới từ chai nhựa và bấc thấm nước.',
            concepts: ['Bình chứa nước', 'Bấc thấm (dây/vải)', 'Cắt & lắp chai'],
            theory: 'Dùng công cụ nhận diện vật liệu để xem em có gì (chai nhựa, dây vải, bông...) và nhận gợi ý. Sau đó làm chậu: phần trên đựng đất & cây, phần dưới chứa nước, một sợi bấc dẫn nước lên.',
            activity: 'Mở công cụ Khám phá, chụp/tải ảnh vật liệu, chọn sản phẩm chậu tự tưới và làm theo các bước tới khi hoàn thành.'
        },
        explain: {
            title: 'Nguyên lý mao dẫn & giữ ẩm', estMinutes: 30,
            objective: 'Giải thích vì sao nước tự "leo" lên qua sợi bấc.',
            concepts: ['Hiện tượng mao dẫn', 'Bấc thấm nước', 'Giữ ẩm cho đất'],
            theory: 'Nước tự dâng lên trong các khe nhỏ của sợi bấc nhờ hiện tượng mao dẫn (giống giấy ăn hút nước). Nhờ đó đất luôn ẩm vừa đủ mà không úng.',
            activity: 'Vẽ sơ đồ chậu tự tưới, chú thích đường đi của nước từ bình chứa lên đất.',
            remedial: {
                title: 'Mao dẫn qua ví dụ giấy ăn', estMinutes: 20,
                objective: 'Thấy tận mắt nước "leo" lên qua vật liệu có khe nhỏ.',
                concepts: ['Khe nhỏ hút nước', 'Vật liệu thấm'],
                theory: 'Nhúng mép một tờ giấy ăn vào nước có màu, nước sẽ tự leo lên. Đó chính là mao dẫn — nguyên lý của bấc tưới.',
                activity: 'Làm thử với giấy ăn và nước màu, mô tả điều em quan sát được.'
            }
        },
        elaborate: {
            title: 'Cải tiến để giữ ẩm lâu hơn', estMinutes: 35,
            objective: 'Thay đổi loại bấc/lượng nước và so sánh độ ẩm giữ được.',
            concepts: ['Biến số thí nghiệm', 'Loại bấc', 'Che phủ giảm bay hơi'],
            theory: 'Thử đổi một yếu tố mỗi lần (loại dây bấc, thêm lớp che chống bay hơi) rồi kiểm tra sau 1–2 ngày xem đất còn ẩm không.',
            activity: 'Thử một cải tiến, theo dõi độ ẩm đất sau một ngày, ghi lại kết quả.'
        },
        evaluate: {
            title: 'Theo dõi cây & báo cáo sản phẩm', estMinutes: 25,
            objective: 'Đánh giá hiệu quả chậu tự tưới và trình bày kết quả.',
            concepts: ['Tiêu chí đánh giá', 'Quan sát dài ngày', 'Báo cáo'],
            theory: 'Đánh giá dựa trên: đất giữ ẩm được bao lâu, cây có tươi không, vật liệu tái chế đã dùng, và khả năng giải thích mao dẫn.',
            activity: 'Hoàn thành bài đánh giá ngắn dưới đây và mô tả chậu tự tưới của em.',
            quiz: [
                { q: 'Nước tự dâng lên qua sợi bấc là nhờ hiện tượng?', options: ['bay hơi', 'mao dẫn', 'đông đặc', 'phản xạ'] },
                { q: 'Vật liệu nào sau đây thấm nước tốt, hợp làm bấc?', options: ['dây nilon trơn', 'sợi vải/bông', 'que sắt', 'nắp nhựa'] },
                { q: 'Che bớt mặt đất giúp gì cho chậu tự tưới?', options: ['giảm bay hơi, giữ ẩm lâu', 'cây mọc nhanh gấp đôi', 'đổi màu lá', 'không tác dụng'] }
            ]
        }
    }
};

export const STEM_THCS_NODES = [
    ...buildUnit(UNIT_WATER),
    ...buildUnit(UNIT_WIND),
    ...buildUnit(UNIT_GREENHOUSE)
];

export const STEM_THCS_PLACEMENT = {
    passThreshold: 0.6,
    questions: [
        { id: 's-obs-nb', skill: 'sci_observe', level: 'nhan_biet', difficulty: 1,
            prompt: 'Bước đầu của phương pháp khoa học thường là?',
            options: ['kết luận ngay', 'quan sát & đặt câu hỏi', 'bỏ cuộc', 'đoán bừa'] },
        { id: 's-make-nb', skill: 'sci_make', level: 'nhan_biet', difficulty: 1,
            prompt: 'Vật liệu nào sau đây có thể tái chế để làm sản phẩm STEM?',
            options: ['chai nhựa đã dùng', 'không có gì', 'chỉ vật liệu mua mới', 'nước'] },
        { id: 's-explain-th', skill: 'sci_explain', level: 'thong_hieu', difficulty: 2,
            prompt: 'Vì sao lớp cát giúp lọc nước?',
            options: ['làm nước có màu', 'giữ lại hạt cặn lớn', 'đun nóng nước', 'thêm khoáng'] },
        { id: 's-design-th', skill: 'sci_design', level: 'thong_hieu', difficulty: 2,
            prompt: 'Trong thiết kế kỹ thuật, sau khi làm thử ta nên?',
            options: ['dừng lại', 'thử nghiệm & cải tiến', 'vứt đi', 'giữ nguyên mãi'] },
        { id: 's-design-vd', skill: 'sci_design', level: 'van_dung', difficulty: 3,
            prompt: 'Muốn biết cải tiến nào làm nước trong hơn, ta nên?',
            options: ['đổi mọi thứ cùng lúc', 'đổi một yếu tố rồi so sánh', 'không so sánh', 'hỏi bạn'] },
        { id: 's-eval-vd', skill: 'sci_evaluate', level: 'van_dung', difficulty: 3,
            prompt: 'Đánh giá một sản phẩm STEM nên dựa vào?',
            options: ['cảm tính', 'tiêu chí rõ ràng', 'màu sắc', 'giá tiền'] }
    ]
};

export const STEM_THCS_COURSE = {
    id: 'stem-thcs',
    title: 'STEM 5E cho THCS',
    subtitle: 'Học qua dự án theo chu trình 5E: Gắn kết → Khám phá → Giải thích → Vận dụng → Đánh giá',
    language: 'stem',
    level: 'thcs',
    circular: '5512',
    kind: '5e',
    phases: STEM_PHASES,
    skills: STEM_THCS_SKILLS,
    nodes: STEM_THCS_NODES,
    placement: STEM_THCS_PLACEMENT
};

export default STEM_THCS_COURSE;
