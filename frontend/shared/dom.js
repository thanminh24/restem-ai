/* =========================================
   ReSTEM AI — Tiện ích DOM & chống XSS
   ========================================= */

export const $ = (id) => document.getElementById(id);
export const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

/* ---------- Escape ---------- */

const ESCAPE_MAP = {
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
};

/** Escape chuỗi trước khi nhét vào innerHTML. An toàn cho cả nội dung lẫn thuộc tính. */
export function escapeHtml(value) {
    if (value === null || value === undefined) return '';
    return String(value).replace(/[&<>"']/g, (c) => ESCAPE_MAP[c]);
}

/**
 * Đánh dấu một chuỗi là HTML đã tin cậy, để html`` không escape nó.
 * CHỈ dùng cho HTML do chính ta sinh ra — không bao giờ dùng cho dữ liệu người dùng.
 */
class RawHtml {
    constructor(value) { this.value = String(value ?? ''); }
    toString() { return this.value; }
}
export const raw = (value) => new RawHtml(value);

/**
 * Tagged template tự động escape mọi giá trị chèn vào.
 *
 *   el.innerHTML = html`<h3>${post.title}</h3>`;        // title được escape
 *   el.innerHTML = html`<div>${raw(aiGeneratedHtml)}</div>`; // cố ý không escape
 *
 * Mảng được nối liền — tiện cho việc render danh sách:
 *   html`<ul>${items.map(i => html`<li>${i.name}</li>`).map(raw)}</ul>`
 */
export function html(strings, ...values) {
    return strings.reduce((out, str, i) => {
        if (i >= values.length) return out + str;
        const v = values[i];
        if (Array.isArray(v)) return out + str + v.map((x) => (x instanceof RawHtml ? x.value : escapeHtml(x))).join('');
        return out + str + (v instanceof RawHtml ? v.value : escapeHtml(v));
    }, '');
}

/* ---------- Generated HTML ---------- */

const GENERATED_HTML_TAGS = new Set([
    'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'P', 'BR', 'HR',
    'STRONG', 'B', 'EM', 'I', 'U', 'S', 'UL', 'OL', 'LI',
    'TABLE', 'THEAD', 'TBODY', 'TFOOT', 'TR', 'TH', 'TD',
    'BLOCKQUOTE', 'PRE', 'CODE', 'SPAN', 'DIV', 'SUB', 'SUP',
]);
const GENERATED_HTML_ATTRS = new Set(['border', 'colspan', 'rowspan', 'scope']);
const GENERATED_HTML_DROP_WITH_CONTENT = new Set([
    'SCRIPT', 'STYLE', 'IFRAME', 'OBJECT', 'EMBED', 'LINK', 'META', 'SVG', 'MATH',
]);

/**
 * Sanitize HTML returned by AI or restored from storage before rendering.
 * The allowlist intentionally excludes URLs, inline styles, event handlers,
 * SVG and active/embedded content. The template element keeps parsing inert.
 */
export function sanitizeGeneratedHtml(value) {
    const template = document.createElement('template');
    template.innerHTML = String(value ?? '');
    for (const element of Array.from(template.content.querySelectorAll('*'))) {
        if (!GENERATED_HTML_TAGS.has(element.tagName)) {
            if (GENERATED_HTML_DROP_WITH_CONTENT.has(element.tagName)) {
                element.remove();
            } else {
                element.replaceWith(...element.childNodes);
            }
            continue;
        }
        for (const attribute of Array.from(element.attributes)) {
            if (!GENERATED_HTML_ATTRS.has(attribute.name.toLowerCase())) {
                element.removeAttribute(attribute.name);
            }
        }
    }
    return template.innerHTML;
}

/* ---------- Ảnh ---------- */

/** Avatar dự phòng khi người dùng chưa có ảnh. */
export function avatarUrl(name, photoUrl) {
    if (photoUrl) return photoUrl;
    const safeName = encodeURIComponent(name || 'Ẩn danh');
    return `https://ui-avatars.com/api/?name=${safeName}&background=27ae60&color=fff&size=96`;
}

/** true nếu là data-URL (base64). Những URL này không được ghi vào Firestore. */
export const isDataUrl = (url) => typeof url === 'string' && url.startsWith('data:');

/* ---------- Ngày giờ ---------- */

/** Định dạng "x phút trước" / "x giờ trước", quá 7 ngày thì hiện ngày cụ thể. */
export function formatRelativeTime(millis) {
    if (!millis) return 'Chưa rõ';
    const diff = Date.now() - millis;
    if (diff < 0) return 'Vừa xong';
    if (diff < 60_000) return 'Vừa xong';
    if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} phút trước`;
    if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} giờ trước`;
    if (diff < 604_800_000) return `${Math.floor(diff / 86_400_000)} ngày trước`;
    return new Date(millis).toLocaleDateString('vi-VN');
}

export function formatDate(millis) {
    if (!millis) return '--';
    return new Date(millis).toLocaleDateString('vi-VN');
}

/* ---------- Trạng thái nút ---------- */

/** Cho nút vào trạng thái đang tải, trả về hàm khôi phục lại nội dung cũ. */
export function setButtonLoading(btn, loadingHtml) {
    if (!btn) return () => {};
    const original = btn.innerHTML;
    const wasDisabled = btn.disabled;
    btn.disabled = true;
    btn.innerHTML = loadingHtml;
    return () => {
        btn.innerHTML = original;
        btn.disabled = wasDisabled;
    };
}
