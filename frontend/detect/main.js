import { auth, onAuthStateChanged } from '../shared/firebase.js';
import { MATERIAL_VI_MAP, BUY_NEW_ITEMS, normalizeKey } from '../shared/constants.js';
import { escapeHtml } from '../shared/dom.js';
import { dialog } from '../shared/dialog.js';
import { postProgress, detectMaterials, matchStemProjects } from '../shared/api.js';

// Bắt buộc đăng nhập mới dùng được trang nhận diện (dữ liệu đọc là công khai
// nhưng sản phẩm yêu cầu đăng nhập từ đầu). Chưa đăng nhập -> sang login.
onAuthStateChanged(auth, (user) => {
    if (!user) {
        sessionStorage.setItem('redirectAfterLogin', window.location.href);
        window.location.href = '../login.html';
    }
});

// =============================
// 1. CẤU HÌNH & KHỞI TẠO
// =============================
const CONFIG = {
    COMPRESSION: { maxWidth: 1024, quality: 0.7 },
    // Đường dẫn từ /detect sang /community
    COMMUNITY_URL: "../community/index.html"
    // Firebase khởi tạo ở ../shared/firebase.js (một SDK, một config cho cả app).
};

// =============================
// CHẾ ĐỘ STEM (pha Khám phá của khóa học)
// =============================
// Khi detect được mở từ khóa STEM (?mode=stem), mức độ đi được trong pipeline
// (upload→nhận diện→gợi ý→hướng dẫn→hoàn thành) trở thành điểm cho pha Khám phá.
const STEM_CTX = (() => {
    try {
        const params = new URLSearchParams(location.search);
        if (params.get('mode') !== 'stem') return null;
        const raw = sessionStorage.getItem('stemExploreContext');
        return raw ? JSON.parse(raw) : null;
    } catch { return null; }
})();

let stemStage = STEM_CTX ? 0.2 : 0;   // mở trang = 0.2
function bumpStage(v) { if (STEM_CTX) stemStage = Math.max(stemStage, v); }

/**
 * Ghi tiến độ pha Khám phá qua BACKEND.
 * Trước đây hàm này setDoc thẳng vào `studentProgress` — rules đã DENY
 * collection đó nên mọi lần ghi đều permission-denied, mà lỗi lại bị nuốt vào
 * console.warn nên trang vẫn báo "đã ghi nhận". Giờ đi qua /progress và trả về
 * true/false để nơi gọi biết đường mà nói thật với học sinh.
 * @returns {Promise<boolean>} ghi được hay không
 */
async function recordStemEvidence(finished) {
    if (!STEM_CTX) return false;
    if (finished) bumpStage(1.0);
    try {
        await postProgress({
            lectureId: STEM_CTX.nodeId,
            curriculumId: STEM_CTX.courseId,
            // Mức đi được trong pipeline detect (0.2 -> 1.0) là "điểm" của pha
            // Khám phá; server vẫn là nơi chốt tiến độ.
            quizScore: Math.round(stemStage * 100),
        });
        return true;
    } catch (e) {
        console.warn('Không ghi được tiến độ STEM:', e);
        return false;
    }
}

/** Ghi tiến độ rồi quay lại khóa học. */
async function returnToCourse() {
    const url = STEM_CTX?.returnTo || '../courses/index.html';
    const saved = await recordStemEvidence(false);
    sessionStorage.removeItem('stemExploreContext');
    // Nói thật: ghi hỏng thì đừng để trang khóa học khoe "đã ghi nhận".
    const sep = url.includes('?') ? '&' : '?';
    location.href = saved ? url : `${url}${sep}saveFailed=1`;
}

// =============================
// TOAST NOTIFICATION SYSTEM
// =============================
class ToastNotification {
    constructor() {
        this.container = null;
        this.init();
    }

    init() {
        if (!document.querySelector('.toast-container')) {
            this.container = document.createElement('div');
            this.container.className = 'toast-container';
            document.body.appendChild(this.container);
        } else {
            this.container = document.querySelector('.toast-container');
        }
    }

    show(type = 'info', title = '', message = '', duration = 3000) {
        const toast = document.createElement('div');
        toast.className = `toast toast-${type}`;

        const icons = {
            success: 'ri-checkbox-circle-fill',
            error: 'ri-close-circle-fill',
            warning: 'ri-error-warning-fill',
            info: 'ri-information-fill'
        };

        toast.innerHTML = `
            <div class="toast-icon">
                <i class="${icons[type]}"></i>
            </div>
            <div class="toast-content">
                ${title ? `<div class="toast-title">${title}</div>` : ''}
                <div class="toast-message">${message}</div>
            </div>
            <button class="toast-close" aria-label="Close">
                <i class="ri-close-line"></i>
            </button>
            ${duration > 0 ? '<div class="toast-progress"><div class="toast-progress-bar"></div></div>' : ''}
        `;

        this.container.appendChild(toast);

        const closeBtn = toast.querySelector('.toast-close');
        closeBtn.addEventListener('click', () => this.dismiss(toast));

        if (duration > 0) {
            setTimeout(() => this.dismiss(toast), duration);
        }

        return toast;
    }

    dismiss(toast) {
        toast.classList.add('toast-out');
        setTimeout(() => {
            if (toast.parentNode) {
                toast.parentNode.removeChild(toast);
            }
        }, 300);
    }

    success(title, message, duration = 3000) {
        return this.show('success', title, message, duration);
    }

    error(title, message, duration = 4000) {
        return this.show('error', title, message, duration);
    }

    warning(title, message, duration = 3500) {
        return this.show('warning', title, message, duration);
    }

    info(title, message, duration = 3000) {
        return this.show('info', title, message, duration);
    }
}

const toast = new ToastNotification();

// MATERIAL_VI_MAP, BUY_NEW_ITEMS, normalizeKey nay dùng chung từ ../shared/constants.js

// DOM Elements
const dom = {
    screens: {
        upload: document.getElementById("screenUpload"),
        dashboard: document.getElementById("screenDashboard"),
        guide: document.getElementById("screenGuide")
    },
    steps: {
        upload: document.getElementById("stepUpload"),
        dashboard: document.getElementById("stepDashboard"),
        guide: document.getElementById("stepGuide")
    },
    buttons: {
        pickImage: document.getElementById("pickImageButton"),
        detect: document.getElementById("detectButton"),
        backUpload: document.getElementById("backToUpload"),
        backDashboard: document.getElementById("backToDashboard"),
        manualAdd: document.getElementById("manualMaterialAddBtn"),
        showSuggestions: document.getElementById("btnShowSuggestions"),
        finishProject: document.getElementById("btnFinishProject"),

    },
    inputs: {
        file: document.getElementById("fileInput"),
        manualSelect: document.getElementById("manualMaterialSelect"),
        manualQty: document.getElementById("manualMaterialQty"),
        filterDiff: document.getElementById("filterDifficulty"),
        filterField: document.getElementById("filterField")
    },
    display: {
        statusDot: document.getElementById("statusDot"), statusText: document.getElementById("statusText"),
        materialTable: document.getElementById("materialTableBody"),
        projectList: document.getElementById("projectList"), projectSummary: document.getElementById("projectSummary"),
        guideTitle: document.getElementById("guideTitle"), guideMedia: document.getElementById("guideMediaContainer"),
        guideTime: document.getElementById("guideTimeDisplay"), guideDiff: document.getElementById("guideDiffDisplay"),
        guideMaterials: document.getElementById("guideMaterials"), guideSafety: document.getElementById("guideSafetyAlert"),
        suggestionCTA: document.getElementById("projectSuggestionCTA"), resultsArea: document.getElementById("projectResultsArea")
    }
};

let state = {
    selectedFile: null,
    materialCounts: {},
    materialLabels: {},
    manualInputNeeded: {},
    allProjects: [],
    projectMatch: null,
    selectedProject: null,
    isSuggestionShown: false,
    filtersBound: false,
};

// =============================
// 2. CÁC HÀM TIỆN ÍCH HỆ THỐNG
// =============================

function switchScreen(screenName) {
    Object.values(dom.screens).forEach(el => el && el.classList.add("hidden"));
    if (dom.screens[screenName]) {
        dom.screens[screenName].classList.remove("hidden");
        dom.screens[screenName].classList.add("fade-in");
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });

    // HTML gắn sẵn opacity-60/grayscale cho bước chưa tới; phải thao tác đúng
    // class đó — bản trước dùng opacity-50 nên các bước 2/3 mờ vĩnh viễn.
    const steps = ['upload', 'dashboard', 'guide'];
    steps.forEach(key => {
        const el = dom.steps[key]; if (!el) return;
        const isCurrent = key === screenName;
        const isPast = steps.indexOf(key) < steps.indexOf(screenName);
        el.classList.toggle("step-active", isCurrent);
        el.classList.toggle("opacity-60", !isCurrent && !isPast);
        el.classList.toggle("grayscale", !isCurrent && !isPast);
    });
}

function setStatus(type, text) {
    if (dom.display.statusDot) {
        let colorClass = 'bg-slate-400'; // default
        if (type === 'loading') colorClass = 'bg-yellow-400 animate-pulse';
        else if (type === 'success') colorClass = 'bg-emerald-500';
        else if (type === 'ready') colorClass = 'bg-emerald-500'; // Green when image selected
        else if (type === 'error') colorClass = 'bg-red-500';

        dom.display.statusDot.className = `w-3 h-3 rounded-full shrink-0 ${colorClass}`;
        dom.display.statusText.textContent = text;
    }
}

function compressImage(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = (e) => {
            const img = new Image();
            // Bọc onerror cho cả ảnh lẫn toBlob — bản trước thiếu, nên file hỏng/HEIC
            // làm Promise treo mãi mãi, nút "Phân tích" kẹt spinner không báo lỗi.
            img.onerror = () => reject(new Error('Không đọc được ảnh. Vui lòng chọn ảnh khác.'));
            img.onload = () => {
                let w = img.width, h = img.height;
                if (w > CONFIG.COMPRESSION.maxWidth) {
                    h = Math.round((h * CONFIG.COMPRESSION.maxWidth) / w);
                    w = CONFIG.COMPRESSION.maxWidth;
                }
                const canvas = document.createElement('canvas');
                canvas.width = w;
                canvas.height = h;
                canvas.getContext('2d').drawImage(img, 0, 0, w, h);
                canvas.toBlob((blob) => {
                    if (!blob) return reject(new Error('Không nén được ảnh.'));
                    resolve(new File([blob], file.name, { type: 'image/jpeg' }));
                }, 'image/jpeg', CONFIG.COMPRESSION.quality);
            };
            img.src = e.target.result;
        };
        reader.onerror = () => reject(new Error('Không đọc được tệp ảnh.'));
        reader.readAsDataURL(file);
    });
}

// =============================
// 3. LOGIC XỬ LÝ VẬT LIỆU (CORE)
// =============================

function processDetectData(data) {
    state.materialCounts = {};
    state.materialLabels = {};
    state.manualInputNeeded = {};

    const items = data.items || [];
    items.forEach(item => {
        const key = normalizeKey(item.name);
        const label = item.label || MATERIAL_VI_MAP[key] || item.name;
        const qty = Number(item.quantity) || 0;   // tránh undefined <= 0 -> count = undefined
        const isManual = item.manual_input_required;

        state.materialLabels[key] = label;
        state.manualInputNeeded[key] = isManual;
        state.materialCounts[key] = (isManual || qty <= 0) ? 0 : qty;
    });

    // A new photo invalidates every previous material-dependent ranking.
    state.allProjects = [];
    state.projectMatch = null;
    state.isSuggestionShown = false;
    dom.display.suggestionCTA.classList.remove('hidden');
    dom.display.resultsArea.classList.add('hidden');
}

// Hàm cập nhật số lượng và tự động render lại
window.updateQuantity = function (key, change) {
    let currentQty = state.materialCounts[key] || 0;
    let newQty = currentQty + change;

    if (newQty < 0) newQty = 0;

    state.materialCounts[key] = newQty;
    renderMaterialTable();
    // Auto-update projects if already shown
    if (state.isSuggestionShown) scheduleProjectRefresh();
}

// Nhập trực tiếp vào ô input
window.handleInputQty = function (key, value) {
    let val = parseInt(value) || 0;
    if (val < 0) val = 0;
    state.materialCounts[key] = val;
    // Auto-update projects if already shown
    if (state.isSuggestionShown) scheduleProjectRefresh();
}

// Xác nhận Đúng/Sai cho AI
window.verifyMaterial = function (key, isCorrect) {
    if (isCorrect) {
        state.manualInputNeeded[key] = false;
        if ((state.materialCounts[key] || 0) <= 0) state.materialCounts[key] = 1;
    } else {
        delete state.materialCounts[key];
        delete state.manualInputNeeded[key];
        delete state.materialLabels[key];
    }
    renderMaterialTable();
    // Auto-update projects if already shown
    if (state.isSuggestionShown) scheduleProjectRefresh();
}

window.removeMaterial = function (key) {
    delete state.materialCounts[key];
    delete state.manualInputNeeded[key];
    renderMaterialTable();
    // Auto-update projects if already shown
    if (state.isSuggestionShown) scheduleProjectRefresh();
}

function renderMaterialTable() {
    const tbody = dom.display.materialTable;
    const entries = Object.entries(state.materialCounts);

    if (entries.length === 0) {
        tbody.innerHTML = `<tr><td colspan="2" class="py-10 text-center text-slate-400 font-medium">Chưa có vật liệu nào được ghi nhận.</td></tr>`;
        return;
    }

    tbody.innerHTML = entries.map(([key, count]) => {
        const isManual = state.manualInputNeeded[key];
        const label = state.materialLabels[key] || key;

        // Control số lượng: fix lỗi không tăng/giảm
        const qtyControl = `
        <div class="flex items-center bg-slate-100 rounded-xl p-1 border border-slate-200">
            <button onclick="updateQuantity('${key}', -1)" class="w-8 h-8 flex items-center justify-center hover:bg-white hover:shadow-sm rounded-lg transition-all text-slate-600 font-bold">-</button>
            <input type="number" value="${count}" min="0" oninput="handleInputQty('${key}', this.value)" 
                   class="w-12 bg-transparent text-center font-bold text-slate-800 border-none focus:ring-0 text-sm" />
            <button onclick="updateQuantity('${key}', 1)" class="w-8 h-8 flex items-center justify-center hover:bg-white hover:shadow-sm rounded-lg transition-all text-slate-600 font-bold">+</button>
        </div>
      `;

        // Nút xác nhận - Layout dọc để tránh bị cắt trên mobile
        const actionControl = isManual ? `
        <div class="flex flex-col gap-1.5 min-w-[70px]">
            <button onclick="verifyMaterial('${key}', true)" class="bg-emerald-500 text-white px-2.5 py-1.5 rounded-lg text-xs font-bold hover:bg-emerald-600 shadow-sm transition-all flex items-center justify-center gap-1 whitespace-nowrap">
                <i class="ri-check-line text-sm"></i> Đúng
            </button>
            <button onclick="verifyMaterial('${key}', false)" class="bg-red-50 text-red-500 px-2.5 py-1.5 rounded-lg text-xs font-bold hover:bg-red-100 transition-all flex items-center justify-center gap-1 whitespace-nowrap">
                <i class="ri-close-line text-sm"></i> Sai
            </button>
        </div>
      ` : `
        <button onclick="removeMaterial('${key}')" class="w-10 h-10 flex items-center justify-center text-slate-300 hover:text-red-500 hover:bg-red-50 rounded-xl transition-all">
            <i class="ri-delete-bin-6-line text-lg"></i>
        </button>
      `;

        return `
        <tr class="${isManual ? 'bg-amber-50/30' : 'hover:bg-slate-50/50'} border-b border-slate-50 transition-all">
          <td class="py-4 px-3">
            <div class="flex flex-col gap-1">
              <div class="flex items-center gap-2">
                <div class="w-3 h-3 rounded-full bg-emerald-500 flex-shrink-0"></div>
                <span class="font-bold text-slate-800 text-sm">${escapeHtml(label)}</span>
              </div>
              ${isManual ? '<div class="flex items-center gap-1 ml-5"><i class="ri-error-warning-line text-amber-500 text-xs"></i><span class="text-amber-600 text-xs font-bold uppercase tracking-wide">Cần bạn xác nhận</span></div>' : ''}
            </div>
          </td>
          <td class="py-4 px-3">
            <div class="flex items-center justify-end gap-3">
              ${qtyControl}
              ${actionControl}
            </div>
          </td>
        </tr>
      `;
    }).join("");
}

// =============================
// 4. BACKEND PROJECT MATCHING
// =============================

function confirmedMaterials() {
    return Object.entries(state.materialCounts)
        .filter(([, count]) => Number(count) > 0)
        .map(([key, count]) => ({ key, count: Number(count) }));
}

function projectFromBackendMatch(row) {
    const project = row?.project || {};
    const rawRequired = project.materials && typeof project.materials === 'object'
        ? project.materials : {};
    const required = Object.fromEntries(
        Object.entries(rawRequired).map(([key, quantity]) => [normalizeKey(key), quantity]),
    );
    const requiredKeys = Object.keys(required);
    const userKeys = confirmedMaterials().map((item) => item.key);
    const matchedKeys = requiredKeys.filter(
        (key) => (state.materialCounts[key] || 0) >= (Number(required[key]) || 1),
    );
    const missingCount = Math.max(0, requiredKeys.length - matchedKeys.length);
    const materialScore = Number(row?.score_breakdown?.material) || 0;
    const requiredLabels = requiredKeys.map((key) => {
        const quantity = Number(required[key]) || 1;
        return `${MATERIAL_VI_MAP[key] || key} × ${quantity}`;
    });
    const extraNeed = Array.isArray(project.extra_need) ? project.extra_need : [];
    const steps = (Array.isArray(project.steps) ? project.steps : []).map((step, index) => (
        typeof step === 'string'
            ? { order: index + 1, text: step, image: '' }
            : { order: step.order || index + 1, text: step.text || step.description || '', image: step.image || '' }
    ));

    return {
        id: project.id,
        name: project.title_vi || project.title || 'Dự án STEM',
        field: project.field_vi || project.field || 'STEM',
        purpose: project.principle_vi || project.description || '',
        difficulty: project.difficulty_vi || project.difficulty || 'Trung bình',
        time: `${Number(project.time_minutes) || 0} phút`,
        image: project.image_url || project.image || '',
        materials: required,
        materials_list: [...requiredLabels, ...extraNeed],
        // Canonical STEM projects are structured text. Do not render stored
        // arbitrary HTML/iframes in the learner page.
        iframe: '',
        steps,
        author_name: project.author_name || 'ReSTEM AI',
        safety_warnings: Array.isArray(row?.safety_warnings) ? row.safety_warnings : [],
        matched_tags: Array.isArray(row?.matched_tags) ? row.matched_tags : [],
        confidenceScore: Number(row?.score) || 0,
        percentage: Math.round(materialScore / 50 * 100),
        matchCount: matchedKeys.length,
        missingCount,
        totalRequired: requiredKeys.length,
        userMaterialsUsed: userKeys.filter((key) => requiredKeys.includes(key)).length,
    };
}

let projectMatchRequest = 0;
let projectRefreshTimer = null;

async function loadProjectMatches({ render = false } = {}) {
    const materials = confirmedMaterials();
    if (!materials.length) {
        state.allProjects = [];
        state.projectMatch = null;
        if (render) renderProjectList();
        return;
    }

    const requestId = ++projectMatchRequest;
    dom.display.projectSummary.textContent = 'Đang gợi ý...';
    const lessonId = STEM_CTX?.nodeId || 'detect-standalone';
    const result = await matchStemProjects(materials, lessonId);
    if (requestId !== projectMatchRequest) return;

    state.projectMatch = result;
    state.allProjects = (result?.results || []).map(projectFromBackendMatch);
    setupFilters();
    if (render) renderProjectList();
}

function scheduleProjectRefresh() {
    clearTimeout(projectRefreshTimer);
    projectRefreshTimer = setTimeout(() => {
        loadProjectMatches({ render: true }).catch((error) => {
            console.error('Project matching error:', error);
            toast.error('Lỗi', `Không cập nhật được gợi ý: ${error.message}`);
        });
    }, 250);
}

// Initialize manual material selector (independent of projects)
function initManualMaterialSelector() {
    const sortedMaterials = Object.entries(MATERIAL_VI_MAP).sort((a, b) => a[1].localeCompare(b[1]));
    if (dom.inputs.manualSelect) {
        dom.inputs.manualSelect.innerHTML = `<option value="">-- Chọn vật liệu --</option>` + sortedMaterials.map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
    }
}

function setupFilters() {
    const uniqueFields = [...new Set(state.allProjects.map(p => p.field).filter(Boolean))];
    if (dom.inputs.filterField) dom.inputs.filterField.innerHTML = `<option value="all">Tất cả lĩnh vực</option>` + uniqueFields.map(p => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`).join("");

    if (!state.filtersBound) {
        [dom.inputs.filterDiff, dom.inputs.filterField].forEach((select) => {
            if (select) select.addEventListener('change', renderProjectList);
        });
        state.filtersBound = true;
    }
}

function renderProjectList() {
    if (!state.isSuggestionShown) return;
    const container = dom.display.projectList;
    const userHasItems = Object.keys(state.materialCounts).some(k => state.materialCounts[k] > 0);

    if (!userHasItems) {
        container.innerHTML = `<div class="col-span-full text-center py-16 text-slate-400">Hãy thêm vật liệu để xem gợi ý.</div>`;
        dom.display.projectSummary.textContent = "0 dự án";
        return;
    }

    // Filter projects that have at least one matching material
    let projects = state.allProjects.filter(p => {
        const pMats = Object.keys(p.materials || {}).map(normalizeKey);
        const uMats = Object.keys(state.materialCounts).filter(k => state.materialCounts[k] > 0);
        return pMats.some(mat => uMats.includes(mat));
    });

    // Apply user filters
    const fDiff = dom.inputs.filterDiff.value;
    const fField = dom.inputs.filterField.value;
    projects = projects.filter(p =>
        (fDiff === 'all' || p.difficulty === fDiff) &&
        (fField === 'all' || (p.field || "Khác") === fField)
    );

    // Keep the backend's learner-aware 50/30/20 ordering. Filters may remove
    // rows, but the browser must not silently replace server authority.

    if (projects.length === 0) {
        container.innerHTML = `<div class="col-span-full text-center py-16 text-slate-400">Không tìm thấy dự án phù hợp với vật liệu hiện có.</div>`;
        dom.display.projectSummary.textContent = "0 dự án";
        return;
    }

    container.innerHTML = projects.map(p => {
        // Enhanced badge with confidence score
        let badge = p.percentage === 100
            ? `<div class="absolute top-3 right-3 bg-emerald-500 text-white text-[10px] font-black px-2 py-1 rounded-lg shadow-lg">ĐỦ VẬT LIỆU</div>`
            : `<div class="absolute top-3 right-3 bg-amber-500 text-white text-[10px] font-black px-2 py-1 rounded-lg shadow-lg">THIẾU ${p.missingCount} MÓN</div>`;

        // Confidence indicator
        let confidenceBadge = '';
        if (p.confidenceScore >= 80) {
            confidenceBadge = `<div class="absolute top-3 left-3 bg-blue-500 text-white text-[10px] font-black px-2 py-1 rounded-lg shadow-lg">⭐ ${p.confidenceScore}%</div>`;
        }

        return `
      <div class="project-card group bg-white rounded-3xl shadow-sm border border-slate-100 overflow-hidden cursor-pointer flex flex-col hover:shadow-2xl hover:border-emerald-100 transition-all duration-300" data-id="${escapeHtml(p.id)}">
          <div class="relative h-48 overflow-hidden shrink-0">
              <img src="${escapeHtml(p.image || 'https://placehold.co/600x400')}" class="w-full h-full object-cover group-hover:scale-110 transition-transform duration-700" alt="${escapeHtml(p.name)}">
              ${confidenceBadge}
              ${badge}
          </div>
          <div class="p-6 flex flex-col flex-grow">
              <h4 class="font-bold text-slate-800 text-lg mb-2 line-clamp-1">${escapeHtml(p.name)}</h4>
              <p class="text-sm text-slate-500 line-clamp-2 mb-3 h-10 leading-relaxed">${escapeHtml(p.purpose || 'Dự án tái chế thân thiện môi trường')}</p>
              <div class="flex items-center gap-2 mb-4 text-xs text-slate-400">
                  <i class="ri-user-line"></i>
                  <span class="font-medium">${escapeHtml(p.author_name)}</span>
              </div>
              <div class="mt-auto">
                <div class="flex justify-between text-[10px] font-black text-slate-400 mb-2 uppercase tracking-widest">
                    <span>Độ phù hợp</span>
                    <span>${p.confidenceScore}%</span>
                </div>
                <div class="w-full bg-slate-50 rounded-full h-2.5">
                    <div class="bg-primary-gradient h-full rounded-full transition-all duration-1000 ease-out" style="width: ${p.confidenceScore}%"></div>
                </div>
                <div class="mt-2 text-[9px] text-slate-400 flex justify-between">
                    <span>Vật liệu: ${p.matchCount}/${p.totalRequired}</span>
                    <span>Sử dụng: ${p.userMaterialsUsed}/${Object.keys(state.materialCounts).filter(k => state.materialCounts[k] > 0).length}</span>
                </div>
              </div>
          </div>
      </div>`;
    }).join("");

    dom.display.projectSummary.textContent = `${projects.length} dự án`;
}



// =============================
// 6. HƯỚNG DẪN CHI TIẾT
// =============================

function showGuide(projectId) {
    const project = state.allProjects.find(p => String(p.id) === String(projectId));
    if (!project) return;

    state.selectedProject = project;
    dom.display.guideTitle.textContent = project.name;
    if (dom.display.guideTime) dom.display.guideTime.textContent = project.time;
    if (dom.display.guideDiff) dom.display.guideDiff.textContent = project.difficulty;
    // (guideTitle/Time/Diff dùng textContent nên an toàn.)

    const mediaContainer = dom.display.guideMedia;
    mediaContainer.innerHTML = "";

    if (project.iframe && project.iframe.trim() !== "") {
        mediaContainer.innerHTML = project.iframe.replace(/width="[^"]*"/, 'width="100%"').replace(/height="[^"]*"/, 'height="100%"');
    } else if (project.steps && project.steps.length > 0) {
        const stepsHtml = project.steps.map((step) => {
            const image = step.image
                ? `<div class="w-full md:w-5/12 shrink-0"><img src="${escapeHtml(step.image)}" class="w-full h-56 object-cover rounded-3xl border border-slate-100 shadow-md" alt="Minh họa bước ${escapeHtml(step.order)}"></div>`
                : '';
            return `
            <div class="flex flex-col md:flex-row gap-8 mb-10 border-b border-slate-50 pb-8 last:border-0">
                ${image}
                <div class="w-full ${image ? 'md:w-7/12' : ''}"><h5 class="font-black text-emerald-600 mb-3 text-xl tracking-tight">BƯỚC ${escapeHtml(step.order)}</h5><p class="text-slate-700 leading-loose text-base">${escapeHtml(step.text || step.description || '')}</p></div>
            </div>`;
        }).join("");
        mediaContainer.innerHTML = `<div class="p-8 bg-white rounded-3xl h-full overflow-y-auto custom-scrollbar">${stepsHtml}</div>`;
    } else {
        mediaContainer.innerHTML = `<div class="flex flex-col items-center justify-center h-full bg-slate-50 text-slate-300 aspect-video rounded-3xl border-2 border-dashed border-slate-100">
            <i class="ri-article-line text-5xl mb-3"></i><span class="font-bold">Đang soạn nội dung hướng dẫn...</span>
        </div>`;
    }

    const matListHtml = (project.materials_list || []).map(m => `
        <li class="flex items-center gap-4 py-3 border-b border-slate-50 last:border-0 font-bold text-slate-600">
            <i class="ri-checkbox-circle-fill text-emerald-500 text-xl"></i> ${escapeHtml(m)}
        </li>`).join("");
    dom.display.guideMaterials.innerHTML = matListHtml || "<li>Đang lấy dữ liệu...</li>";

    const materialWarnings = (project.materials_list || [])
        .filter(m => BUY_NEW_ITEMS.some(danger => String(m).toLowerCase().includes(danger)))
        .map((item) => `Cần người lớn giám sát khi dùng: ${item}.`);
    const warnings = [...new Set([...(project.safety_warnings || []), ...materialWarnings])];
    dom.display.guideSafety.innerHTML = warnings.length > 0 ? `
        <div class="p-5 bg-red-50 border border-red-100 rounded-3xl flex gap-5 items-center">
            <div class="w-12 h-12 bg-red-500 text-white rounded-2xl flex items-center justify-center shrink-0 shadow-lg animate-pulse">
                <i class="ri-shield-flash-fill text-2xl"></i>
            </div>
            <div>
                <h4 class="font-black text-red-700 text-xs uppercase mb-1 tracking-widest">An toàn là trên hết</h4>
                <p class="text-sm text-red-600 font-medium">Lưu ý khi dùng: ${warnings.map(escapeHtml).join(", ")}.</p>
            </div>
        </div>` : "";

    if (dom.buttons.finishProject) dom.buttons.finishProject.disabled = false;
    bumpStage(0.8);   // đã mở hướng dẫn làm sản phẩm
    switchScreen('guide');
}

// =============================
// 7. SỰ KIỆT KHỞI CHẠY (EVENTS)
// =============================

document.addEventListener("DOMContentLoaded", async () => {
    // Chế độ STEM: hiện nút quay lại khóa học (ghi tiến độ trước khi rời đi).
    if (STEM_CTX) {
        const back = document.createElement('button');
        back.innerHTML = '<i class="ri-arrow-left-line"></i> Quay lại khóa học';
        back.style.cssText = 'position:fixed;top:16px;left:16px;z-index:1000;background:#10b981;color:#fff;'
            + 'border:none;border-radius:12px;padding:10px 16px;font-weight:700;font-family:inherit;cursor:pointer;'
            + 'box-shadow:0 4px 12px rgba(16,185,129,.3);display:flex;align-items:center;gap:6px';
        back.addEventListener('click', returnToCourse);
        document.body.appendChild(back);
    }

    // Initialize manual material selector immediately (doesn't depend on Firebase)
    initManualMaterialSelector();

    // Project recommendations are requested after materials are confirmed;
    // loading an unrelated public Firestore collection here produced an empty
    // bank and bypassed the backend's learner-aware matcher.
    setupFilters();

    // Get dropZone element
    const dropZone = document.getElementById('dropZone');

    // Drag & Drop Handlers
    if (dropZone) {
        ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(eventName => {
            dropZone.addEventListener(eventName, preventDefaults, false);
        });

        function preventDefaults(e) {
            e.preventDefault();
            e.stopPropagation();
        }

        ['dragenter', 'dragover'].forEach(eventName => {
            dropZone.addEventListener(eventName, () => {
                dropZone.classList.add('border-emerald-500', 'bg-emerald-50');
            }, false);
        });

        ['dragleave', 'drop'].forEach(eventName => {
            dropZone.addEventListener(eventName, () => {
                dropZone.classList.remove('border-emerald-500', 'bg-emerald-50');
            }, false);
        });

        dropZone.addEventListener('drop', (e) => {
            const files = e.dataTransfer.files;
            if (files.length > 0) {
                handleFileSelect(files[0]);
            }
        }, false);

        // Click to select
        dropZone.addEventListener('click', () => {
            dom.inputs.file.click();
        });
    }

    // File input change handler
    function handleFileSelect(file) {
        if (file && file.type.startsWith('image/')) {
            state.selectedFile = file;
            dom.buttons.detect.disabled = false;
            setStatus("ready", `Đã chọn: ${file.name}`);
        } else {
            toast.error("Lỗi", "Vui lòng chọn file ảnh (JPG, PNG, WEBP)");
        }
    }

    // Pick & File Change
    dom.buttons.pickImage.addEventListener("click", () => dom.inputs.file.click());
    dom.inputs.file.addEventListener("change", (e) => {
        if (e.target.files[0]) {
            handleFileSelect(e.target.files[0]);
        }
    });

    // Nút Detect AI
    dom.buttons.detect.addEventListener("click", async () => {
        if (!state.selectedFile) return;
        const btn = dom.buttons.detect;
        btn.disabled = true;
        btn.innerHTML = `<i class="ri-loader-4-line animate-spin mr-2"></i> Đang nhận diện...`;

        try {
            const compressed = await compressImage(state.selectedFile);

            // Qua BACKEND (/api/v1/detect) thay vì gọi thẳng HF Space: Space chỉ
            // chạy YOLO, phần nhãn vật liệu + kiểm tra an toàn do backend làm.
            const data = await detectMaterials(compressed);

            // Backend trả is_safe=false (không còn cờ SAFETY_BLOCKED của Space).
            if (data.is_safe === false) {
                toast.error("Lỗi an toàn", data.safety_reason || "Hình ảnh vi phạm quy tắc an toàn. Vui lòng chọn ảnh khác.");
                btn.disabled = false;
                btn.innerHTML = "Thử lại";
                return;
            }

            processDetectData(data);
            renderMaterialTable();
            bumpStage(Object.keys(state.materialCounts).length ? 0.4 : 0.2);   // đã nhận diện
            setStatus("success", "Nhận diện hoàn tất!");
            setTimeout(() => { switchScreen('dashboard'); btn.disabled = false; btn.innerHTML = "Phân tích ngay"; }, 600);
        } catch (e) {
            console.error("Detection Error:", e);
            toast.error("Lỗi kết nối", `Không thể kết nối Server AI: ${e.message}`);
            btn.disabled = false;
            btn.innerHTML = "Thử lại";
        }
    });

    // Gợi ý sản phẩm
    dom.buttons.showSuggestions.addEventListener("click", async () => {
        if (!confirmedMaterials().length) {
            toast.warning('Chưa xác nhận vật liệu', 'Hãy xác nhận hoặc nhập số lượng vật liệu trước khi xem dự án.');
            return;
        }

        const button = dom.buttons.showSuggestions;
        const original = button.innerHTML;
        button.disabled = true;
        button.innerHTML = '<i class="ri-loader-4-line animate-spin"></i> Đang gợi ý...';
        try {
            await loadProjectMatches();
            state.isSuggestionShown = true;
            bumpStage(0.6);   // đã xem gợi ý sản phẩm
            dom.display.suggestionCTA.classList.add("hidden");
            dom.display.resultsArea.classList.remove("hidden");
            renderProjectList();
            dom.display.resultsArea.scrollIntoView({ behavior: 'smooth' });
        } catch (error) {
            console.error('Project matching error:', error);
            toast.error('Lỗi', `Không thể gợi ý dự án: ${error.message}`);
        } finally {
            button.disabled = false;
            button.innerHTML = original;
        }
    });

    // Click project
    dom.display.projectList.addEventListener('click', (e) => {
        const card = e.target.closest('.project-card');
        if (card) showGuide(card.getAttribute('data-id'));
    });

    // Add thủ công
    dom.buttons.manualAdd.addEventListener("click", () => {
        const k = dom.inputs.manualSelect.value, q = parseInt(dom.inputs.manualQty.value) || 1;
        if (k) {
            state.materialCounts[k] = (state.materialCounts[k] || 0) + q;
            state.materialLabels[k] = MATERIAL_VI_MAP[k];
            state.manualInputNeeded[k] = false;
            renderMaterialTable();
            // Auto-update projects if already shown
            if (state.isSuggestionShown) renderProjectList();
        }
    });

    // [QUAN TRỌNG] NÚT HOÀN THÀNH -> HỎI CHIA SẺ RỒI CHUYỂN SANG CỘNG ĐỒNG
    dom.buttons.finishProject.addEventListener("click", async () => {
        const projectName = state.selectedProject?.name || "dự án";

        // Chế độ STEM: ghi nhận hoàn thành pha Khám phá rồi quay lại khóa học.
        if (STEM_CTX) {
            await recordStemEvidence(true);
            await dialog.show({
                title: '🎉 Tuyệt vời!',
                message: `Em đã hoàn thành phần Khám phá với "${projectName}". Quay lại khóa học để tiếp tục nhé!`,
                type: 'success', confirmText: 'Quay lại khóa học', cancelText: null
            });
            sessionStorage.removeItem('stemExploreContext');
            window.location.href = STEM_CTX.returnTo || '../courses/index.html';
            return;
        }

        const shouldShare = await dialog.show({
            title: '🎉 Chúc mừng!',
            message: `Bạn đã hoàn thành "${projectName}". Chia sẻ thành quả với cộng đồng nhé?`,
            type: 'success',
            confirmText: 'Chia sẻ ngay',
            cancelText: 'Để sau'
        });

        if (shouldShare) {
            sessionStorage.setItem('completedProject', JSON.stringify({
                projectName,
                completedAt: new Date().toISOString()
            }));
            toast.success("Hoàn thành!", "Đang chuyển đến trang cộng đồng để chia sẻ...", 2000);
            setTimeout(() => { window.location.href = CONFIG.COMMUNITY_URL + "?action=share"; }, 2000);
        } else if (await dialog.confirm('Bạn có muốn làm dự án khác không?', 'Tuyệt vời!')) {
            switchScreen('dashboard');
        }
    });



    dom.buttons.backUpload.addEventListener("click", () => switchScreen('upload'));
    dom.buttons.backDashboard.addEventListener("click", () => switchScreen('dashboard'));


    switchScreen('upload');
});
