/* =========================================
   ReSTEM AI — Hộp thoại tuỳ chỉnh
   =========================================
   Thay cho alert() / confirm() của trình duyệt.

   Bản trước dựng HTML bằng cách nối chuỗi rồi gán innerHTML, nên title/message
   lấy từ dữ liệu người dùng có thể chèn được script. Bản này dựng bằng DOM API
   và gán qua textContent, nên nội dung luôn được coi là văn bản thuần.
   ========================================= */

const ICONS = {
    success: 'ri-checkbox-circle-fill',
    warning: 'ri-error-warning-fill',
    danger: 'ri-close-circle-fill',
    info: 'ri-information-fill'
};

const CLOSE_ANIMATION_MS = 200;

class CustomDialog {
    #current = null;
    #resolve = null;
    #escapeHandler = null;

    /**
     * @param {object} options
     * @param {string} [options.title]
     * @param {string} [options.message]      Luôn được xử lý như văn bản thuần.
     * @param {'success'|'warning'|'danger'|'info'} [options.type]
     * @param {string} [options.confirmText]
     * @param {string|null} [options.cancelText]  null => chỉ 1 nút (kiểu alert).
     * @returns {Promise<boolean>} true nếu bấm xác nhận.
     */
    show({
        title = 'ReSTEM AI',
        message = '',
        type = 'info',
        confirmText = 'OK',
        cancelText = 'Hủy'
    } = {}) {
        // Chỉ cho phép 1 hộp thoại tại một thời điểm; cái cũ coi như bị huỷ.
        if (this.#current) this.#finish(false);

        return new Promise((resolve) => {
            this.#resolve = resolve;

            const overlay = document.createElement('div');
            overlay.className = 'dialog-overlay';

            const container = document.createElement('div');
            container.className = `dialog-container dialog-${ICONS[type] ? type : 'info'}`;

            // Header
            const header = document.createElement('div');
            header.className = 'dialog-header';

            const iconWrap = document.createElement('div');
            iconWrap.className = 'dialog-icon';
            const icon = document.createElement('i');
            // Loại hộp thoại do lập trình viên chọn, nhưng vẫn ràng vào danh sách trắng
            // để một biến lọt vào đây cũng không thể bịa ra class khác.
            icon.className = ICONS[type] || ICONS.info;
            iconWrap.appendChild(icon);

            const headerText = document.createElement('div');
            headerText.className = 'dialog-header-text';
            const titleEl = document.createElement('h3');
            titleEl.className = 'dialog-title';
            titleEl.textContent = title;        // textContent => không thể chèn HTML
            headerText.appendChild(titleEl);

            header.append(iconWrap, headerText);

            // Body
            const body = document.createElement('div');
            body.className = 'dialog-body';
            const messageEl = document.createElement('p');
            messageEl.className = 'dialog-message';
            messageEl.textContent = message;
            body.appendChild(messageEl);

            // Footer
            const footer = document.createElement('div');
            footer.className = 'dialog-footer';

            let cancelBtn = null;
            if (cancelText !== null) {
                cancelBtn = document.createElement('button');
                cancelBtn.className = 'dialog-btn dialog-btn-cancel';
                cancelBtn.textContent = cancelText;
                cancelBtn.addEventListener('click', () => this.#finish(false));
                footer.appendChild(cancelBtn);
            }

            const confirmBtn = document.createElement('button');
            confirmBtn.className = 'dialog-btn dialog-btn-confirm';
            confirmBtn.textContent = confirmText;
            confirmBtn.addEventListener('click', () => this.#finish(true));
            footer.appendChild(confirmBtn);

            container.append(header, body, footer);
            overlay.appendChild(container);

            overlay.addEventListener('click', (e) => {
                if (e.target === overlay) this.#finish(false);
            });

            this.#escapeHandler = (e) => {
                if (e.key === 'Escape') this.#finish(false);
            };
            document.addEventListener('keydown', this.#escapeHandler);

            document.body.appendChild(overlay);
            document.body.classList.add('dialog-open');
            this.#current = overlay;

            requestAnimationFrame(() => confirmBtn.focus());
        });
    }

    #finish(result) {
        const overlay = this.#current;
        const resolve = this.#resolve;
        if (!overlay) return;

        // Xoá tham chiếu ngay để hộp thoại mới mở được trong lúc cái cũ đang đóng.
        this.#current = null;
        this.#resolve = null;

        if (this.#escapeHandler) {
            document.removeEventListener('keydown', this.#escapeHandler);
            this.#escapeHandler = null;
        }

        overlay.classList.add('closing');
        setTimeout(() => {
            overlay.remove();
            if (!this.#current) document.body.classList.remove('dialog-open');
        }, CLOSE_ANIMATION_MS);

        resolve?.(result);
    }

    /* ---------- Hàm tắt ---------- */

    /** Thay alert(): chỉ 1 nút, không có lựa chọn huỷ. */
    alert(message, title = 'ReSTEM AI', type = 'info') {
        return this.show({ title, message, type, confirmText: 'OK', cancelText: null });
    }

    /** Thay confirm(): trả về Promise<boolean>. */
    confirm(message, title = 'Xác nhận') {
        return this.show({ title, message, type: 'info', confirmText: 'OK', cancelText: 'Hủy' });
    }

    success(message, title = 'Thành công') {
        return this.show({ title, message, type: 'success', confirmText: 'OK', cancelText: null });
    }

    error(message, title = 'Đã có lỗi') {
        return this.show({ title, message, type: 'danger', confirmText: 'OK', cancelText: null });
    }

    warning(message, title = 'Cảnh báo') {
        return this.show({ title, message, type: 'warning', confirmText: 'Đồng ý', cancelText: 'Hủy' });
    }

    /** Xác nhận cho hành động không thể hoàn tác (xoá...). */
    danger(message, title = 'Xác nhận xoá') {
        return this.show({ title, message, type: 'danger', confirmText: 'Xoá', cancelText: 'Hủy' });
    }
}

export const dialog = new CustomDialog();
export default dialog;
