/* HanDeck 本机编辑器：指令列表（顺序即手机顺序，可拖动）+ 表单 + 手机预览。
   action_id 由这里生成，用户不需要看到也不需要理解它。 */
(function () {
    'use strict';

    const API = {
        state: '/editor/api/state',
        save: '/editor/api/orderlist',
        test: '/editor/api/test',
        testStop: '/editor/api/test/stop',
        identity: '/editor/api/identity',
        devices: '/editor/api/devices',
    };

    /** 取译文：语言由服务端渲染页面时定好（<html data-lang>），运行期不切换。 */
    const T =
        (window.HD_I18N && window.HD_I18N.T) ||
        function (text) {
            return text;
        };

    const SVG = window.HAN_DECK_SVG || {};
    const ICON_GROUPS = window.HAN_DECK_ICONS || [];

    const ACCENTS = [
        { id: 'blue', name: T('蓝'), hex: '#0d84ff' },
        { id: 'orange', name: T('橙'), hex: '#ff6900' },
        { id: 'green', name: T('绿'), hex: '#00b578' },
        { id: 'red', name: T('红'), hex: '#ff3b30' },
    ];

    // 卡片上的标题、说明各占一行：手机半宽卡一行只放得下十来个字，超了就撑破排版。
    // 输入框的 maxlength 拦得住手敲，拦不住粘贴导入和回填，所以数据层再收一道。
    // 字数不再当限制用：写多长都收，卡上超出就省略（line-clamp 兜底），布局不会坏。
    // SUGGEST 只是计数器上的建议值——半宽与整行能塞下的字数不一样，整行正好翻倍。
    const SUGGEST = { title: 15, subtitle: 34 };
    const SUGGEST_WIDE = { title: 30, subtitle: 68 };
    // DEFENSE 是最后的防线：误粘一整篇文章进来时，别让 orderlist 和广播被撑爆。
    const DEFENSE = { title: 200, subtitle: 400 };

    function suggestOf(item) {
        return item && item.span === 2 ? SUGGEST_WIDE : SUGGEST;
    }

    const ICON_LABEL = {};
    ICON_GROUPS.forEach((group) => {
        group.icons.forEach(([name, label]) => { ICON_LABEL[name] = label; });
    });

    const state = {
        items: [],
        selectedId: null,
        dirty: false,
        serverName: '',
        communityUrl: '',
        dragging: null,
        platform: 'windows',
        shells: ['cmd', 'powershell'],
        defaultShell: 'cmd',
    };

    const $ = (id) => document.getElementById(id);

    function isLinux() {
        return state.platform === 'linux';
    }

    function normalizeShell(value) {
        const supported = state.shells && state.shells.length ? state.shells : ['cmd', 'powershell'];
        const candidate = String(value || '').trim().toLowerCase();
        if (supported.indexOf(candidate) >= 0) return candidate;
        if (supported.indexOf(state.defaultShell) >= 0) return state.defaultShell;
        return supported[0];
    }

    function shellOptions() {
        const supported = state.shells && state.shells.length ? state.shells : ['cmd', 'powershell'];
        return supported.map((value) => ({
            value: value,
            label: value === 'powershell' ? 'PowerShell' : value,
        }));
    }

    function shellHelp() {
        return isLinux()
            ? 'sh 适合一行系统命令；bash 适合要多步处理的脚本。'
            : 'cmd 适合一行系统命令；PowerShell 适合要多步处理的脚本。';
    }

    // ------------------------------------------------------------------ 工具

    const ICON_NAME_RE = /^[a-z0-9-]{1,32}$/;
    const ICON_URL_RE = /^https?:\/\/[^\s"'<>]+$/i;
    const ICON_URL_MAX = 512;

    function isIconUrl(value) {
        const s = String(value || '').trim();
        return s.length > 0 && s.length <= ICON_URL_MAX && ICON_URL_RE.test(s);
    }

    function normalizeIcon(value) {
        const s = String(value || '').trim();
        if (ICON_NAME_RE.test(s) || isIconUrl(s)) return s;
        return 'circle';
    }

    /** 图片链接一律经本机服务端代理：拉取、校验、SVG 清洗都在服务端做一次，
        编辑器里能看见的图，手机端拿到的就是同一份缓存。 */
    function iconProxy(url) {
        return '/editor/api/icon-preview?url=' + encodeURIComponent(String(url || '').trim());
    }

    function icon(name, cls) {
        const body = SVG[name] || SVG.circle || '';
        return (
            '<svg class="i' + (cls ? ' ' + cls : '') + '" viewBox="0 0 24 24" fill="none" ' +
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" ' +
            'aria-hidden="true">' + body + '</svg>'
        );
    }

    function iconMarkup(value, cls) {
        const s = String(value || '').trim();
        if (isIconUrl(s)) {
            return (
                '<img class="custom-icon-img' + (cls ? ' ' + cls : '') + '" src="' + esc(iconProxy(s)) +
                '" alt="" referrerpolicy="no-referrer" decoding="async"' +
                ' onerror="this.style.display=\'none\';if(this.nextElementSibling)this.nextElementSibling.style.display=\'\'" />' +
                '<svg class="i' + (cls ? ' ' + cls : '') + '" style="display:none" viewBox="0 0 24 24" fill="none" ' +
                'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" ' +
                'aria-hidden="true">' + (SVG.circle || '') + '</svg>'
            );
        }
        return icon(s, cls);
    }

    function iconLabelText(value) {
        if (isIconUrl(value)) return T('自定义图片');
        return ICON_LABEL[value] || T('未选择');
    }

    function esc(text) {
        return String(text == null ? '' : text).replace(/[&<>"']/g, (ch) => (
            { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
        ));
    }

    function num(value, fallback) {
        const parsed = Number(value);
        return Number.isFinite(parsed) ? parsed : fallback;
    }

    /** 按「字」截断，不按 UTF-16 单元——否则一个 emoji 会被切成半个。 */
    function clampText(value, max) {
        const chars = Array.from(String(value == null ? '' : value));
        return chars.length > max ? chars.slice(0, max).join('') : chars.join('');
    }

    function paintCount(inputId, max) {
        const input = $(inputId);
        const label = $(inputId + '-count');
        if (!input || !label) return;
        const used = Array.from(input.value || '').length;
        label.textContent = used + '/' + max;
        label.classList.toggle('full', used >= max);
    }

    function newId() {
        const taken = new Set(state.items.map((item) => item.action_id));
        for (let i = 0; i < 60; i += 1) {
            const id = 'act_' + Math.random().toString(16).slice(2, 8);
            if (!taken.has(id)) return id;
        }
        return 'act_' + Date.now().toString(16);
    }

    function current() {
        return state.items.find((item) => item.action_id === state.selectedId) || null;
    }

    const HEX_RE = /^#[0-9a-f]{6}$/;

    function isHex(value) {
        return HEX_RE.test(String(value || '').toLowerCase());
    }

    // accent 可以是四个预设名，也可以是 #rrggbb，编辑器里两种都要画出来。
    function tone(item) {
        const value = String(item.accent || '').toLowerCase();
        if (isHex(value)) return value;
        return ['blue', 'orange', 'green', 'red'].includes(value) ? value : 'blue';
    }

    function accentHex(item) {
        const value = tone(item);
        if (isHex(value)) return value;
        const found = ACCENTS.find((entry) => entry.id === value);
        return found ? found.hex : ACCENTS[0].hex;
    }

    function toneVars(item) {
        const hex = accentHex(item);
        return (
            'style="--tone:' + hex +
            ';--tone-soft:' + hexToSoft(hex) +
            ';--tone-line:' + hexLine(hex) + '"'
        );
    }

    function toast(text) {
        const node = $('toast');
        node.textContent = text;
        node.classList.add('show');
        clearTimeout(toast.timer);
        toast.timer = setTimeout(() => node.classList.remove('show'), 2200);
    }

    function markDirty(dirty) {
        state.dirty = dirty;
        const node = $('save-state');
        node.textContent = dirty ? T('未保存') : T('已保存');
        node.classList.toggle('dirty', dirty);
        $('btn-save').disabled = !dirty;
    }

    function segmentedMarkup(id, options, active, extraClass, full) {
        const classes = 'segmented' + (full === false ? '' : ' full') + (extraClass ? ' ' + extraClass : '');
        return (
            '<div class="' + classes + '" id="' + id + '">' +
            options.map((option) => (
                '<button type="button" data-value="' + option.value + '"' +
                (option.help ? ' data-help="' + esc(T(option.help)) + '"' : '') +
                (option.value === active ? ' class="active"' : '') + '>' + esc(T(option.label)) + '</button>'
            )).join('') +
            '</div>'
        );
    }

    function paintSegmented(id, value) {
        const root = $(id);
        if (!root) return;
        root.querySelectorAll('button[data-value]').forEach((button) => {
            button.classList.toggle('active', button.dataset.value === String(value));
        });
    }

    // ------------------------------------------------------------ 指令列表

    function stateChip(item) {
        if (item.type === 'toggle') {
            return '<span class="row-state' + (item.value ? ' on' : '') + '">' +
                (item.value ? T('已开启') : T('已关闭')) + '</span>';
        }
        if (item.type === 'slider') {
            return '<span class="row-state">' + esc(item.value) + esc(item.unit || '') + '</span>';
        }
        return '';
    }

    function renderList() {
        const root = $('action-list');

        if (!state.items.length) {
            root.innerHTML = '<div class="empty">' + T('还没有指令。<br />点右上角「新建」加一条。') + '</div>';
            return;
        }

        root.innerHTML = state.items.map((item) => (
            '<div class="row' + (item.action_id === state.selectedId ? ' active' : '') + '" ' +
            'data-id="' + esc(item.action_id) + '">' +
            '<span class="row-grip">' + icon('grip-vertical') + '</span>' +
            '<span class="row-icon' + (isIconUrl(item.icon) ? ' is-custom' : '') + '"' +
            (isIconUrl(item.icon) ? '' : ' ' + toneVars(item)) + '>' + iconMarkup(item.icon) + '</span>' +
            '<span class="row-main">' +
            '  <span class="row-title">' + esc(item.title || T('未命名')) + '</span>' +
            '  <span class="row-sub">' + esc(item.subtitle || T('没有说明')) + '</span>' +
            '</span>' +
            stateChip(item) +
            '</div>'
        )).join('');
    }

    function bindList() {
        const root = $('action-list');
        let drag = null;
        let lastDragAt = 0;

        root.addEventListener('click', (event) => {
            if (Date.now() - lastDragAt < 250) return;
            const row = event.target.closest('.row');
            if (row) select(row.dataset.id);
        });

        // 自己实现拖动：比浏览器原生 drag 更稳，也不会出现半透明的拖影。
        root.addEventListener('pointerdown', (event) => {
            if (event.button !== 0) return;
            const row = event.target.closest('.row');
            if (!row) return;
            drag = { row: row, startY: event.clientY, moved: false };
        });

        window.addEventListener('pointermove', (event) => {
            if (!drag) return;
            if (!drag.moved) {
                if (Math.abs(event.clientY - drag.startY) < 4) return;
                drag.moved = true;
                state.dragging = drag.row.dataset.id;
                drag.row.classList.add('dragging');
                document.body.classList.add('dragging');
            }
            event.preventDefault();
            const others = Array.from(root.querySelectorAll('.row:not(.dragging)'));
            const below = others.find((row) => {
                const box = row.getBoundingClientRect();
                return event.clientY < box.top + box.height / 2;
            });
            if (below) root.insertBefore(drag.row, below);
            else root.appendChild(drag.row);
        });

        window.addEventListener('pointerup', () => {
            if (!drag) return;
            const moved = drag.moved;
            drag.row.classList.remove('dragging');
            document.body.classList.remove('dragging');
            drag = null;
            state.dragging = null;
            if (moved) {
                lastDragAt = Date.now();
                applyOrder(root);
            }
        });

        window.addEventListener('pointercancel', () => {
            if (!drag) return;
            drag.row.classList.remove('dragging');
            document.body.classList.remove('dragging');
            drag = null;
            state.dragging = null;
        });
    }

    function applyOrder(root) {
        const order = Array.from(root.querySelectorAll('.row')).map((row) => row.dataset.id);
        if (order.length !== state.items.length) return;
        const byId = new Map(state.items.map((item) => [item.action_id, item]));
        const before = state.items.map((item) => item.action_id).join('|');
        state.items = order.map((id) => byId.get(id)).filter(Boolean);
        if (state.items.map((item) => item.action_id).join('|') !== before) {
            markDirty(true);
            renderPreview();
        }
        renderList();
    }

    // ------------------------------------------------------------ 手机预览

    /** 手机端那张卡的三段式：上区（图标 + 标题 / 说明）、下区（状态行或滑轨）。 */
    function cardMarkup(item) {
        const wide = item.span === 2;
        const picked = item.action_id === state.selectedId;
        const min = num(item.min, 0);
        const max = num(item.max, 100);
        const value = num(item.value, min);
        const fill = max > min ? Math.round(((value - min) / (max - min)) * 100) : 50;
        const isOn = item.type === 'toggle' && !!item.value;
        const custom = isIconUrl(item.icon);

        let corner = '';
        let foot = '';
        if (item.type === 'slider') {
            corner = '<span class="card-value">' + esc(value) + esc(item.unit || '') + '</span>';
            foot = '<div class="card-bar" style="--fill:' + fill + '%"></div>';
        } else if (item.type === 'toggle') {
            // 状态交给底栏那一行，卡内不再放小拨动开关（规范 §3）。
            foot =
                '<span class="card-state' + (isOn ? ' is-on' : '') + '">' +
                '<span class="card-dot"></span>' +
                T(isOn ? '已开启' : '已关闭') +
                '</span>';
        } else if (item.require_confirm) {
            foot = '<span class="card-flag">' + T('需确认') + '</span>';
        }
        // 等待完成有回执能翻，给箭头；启动即走点完就散，不给。
        if (item.type !== 'slider' && item.type !== 'toggle' && item._wait) {
            // 只有箭头时也要贴在右下：撑一个弹性空位，别让它跑到左下角。
            if (!foot) foot = '<span class="card-foot-pad"></span>';
            foot += '<span class="card-chevron">' + icon('chevron-right') + '</span>';
        }
        // 没有底栏的卡把下半张让给说明：两行变三行。

        return (
            '<div class="card' + (wide ? ' wide' : '') + (picked ? ' picked' : '') +
            (isOn ? ' is-on' : '') + '" ' + toneVars(item) + '>' +
            '<div class="card-body">' +
            '  <div class="card-head">' +
            '    <span class="card-icon' + (custom ? ' is-custom' : '') + '">' +
            iconMarkup(item.icon) + '</span>' +
            '    <div class="card-title">' + esc(item.title || T('未命名')) + '</div>' +
            corner +
            '  </div>' +
            (item.subtitle
                ? '  <div class="card-sub' + (foot ? '' : ' is-loose') + '">' + esc(item.subtitle) + '</div>'
                : '') +
            '</div>' +
            (foot ? '<div class="card-foot' + (item.type === 'slider' ? ' is-bar' : '') + '">' + foot + '</div>' : '') +
            '</div>'
        );
    }

    function renderPreview() {
        const grid = $('preview-grid');
        $('preview-count').textContent = T('{count} 条', { count: state.items.length });

        if (!state.items.length) {
            grid.innerHTML = '<div class="card placeholder">' + T('这里会出现你的指令') + '</div>';
        } else {
            grid.innerHTML = state.items.map(cardMarkup).join('');
        }

        $('preview-host').textContent = state.serverName || T('我的电脑');
        $('preview-clock').textContent = new Date().toTimeString().slice(0, 5);
        $('preview-dot').innerHTML = icon('laptop');
    }

    // ------------------------------------------------------------ 表单骨架

    function renderForm() {
        const item = current();
        $('form-empty').classList.toggle('hidden', !!item);
        $('form-fields').classList.toggle('hidden', !item);
        $('btn-delete').disabled = !item;
        $('btn-export').disabled = !item;
        if (!item) return;

        // 回填不按当前宽度重截：从整行切到半宽时把已有文字砍掉，等于替用户丢内容。
        // 计数器显示的是建议值，不是上限。
        const tips = suggestOf(item);
        $('f-title').value = item.title || '';
        $('f-subtitle').value = item.subtitle || '';
        paintCount('f-title', tips.title);
        paintCount('f-subtitle', tips.subtitle);
        $('icon-name').textContent = iconLabelText(item.icon);
        $('icon-preview').innerHTML = iconMarkup(item.icon);
        applyAccent(item);

        syncAccentPicker(item);
        paintSegmented('f-type', item.type || 'button');
        paintSegmented('f-width', item.span === 2 ? '2' : '1');
        renderExec(item);
        renderSafety(item);
    }

    function hexToSoft(hex) {
        const value = hex.replace('#', '');
        const r = parseInt(value.slice(0, 2), 16);
        const g = parseInt(value.slice(2, 4), 16);
        const b = parseInt(value.slice(4, 6), 16);
        return 'rgba(' + r + ',' + g + ',' + b + ',0.1)';
    }

    /** 开启态卡片的描边色：比 soft 重一点，才看得出是「这一张」被点亮。 */
    function hexLine(hex) {
        const value = hex.replace('#', '');
        const r = parseInt(value.slice(0, 2), 16);
        const g = parseInt(value.slice(2, 4), 16);
        const b = parseInt(value.slice(4, 6), 16);
        return 'rgba(' + r + ',' + g + ',' + b + ',0.3)';
    }

    // ------------------------------------------------------------ 颜色选择器

    // 预设色板 + 自定义（色相 / 亮度）。表单只管 color-change，
    // 回填走 picker.cp1.setColor(hex, { silent: true })。
    function initColorPicker() {
        const root = document.querySelector('[data-color-picker]');
        if (!root) return;

        const VIBRANT = ['#0D84FF', '#00B8D9', '#10B981', '#F59E0B', '#F97316', '#EF4444', '#FF2D55', '#AF52DE'];
        const PASTEL = ['#93C5FD', '#6EE7B7', '#A7C4A0', '#FDE68A', '#FDBA74', '#FBCFE8', '#C4B5FD', '#A5B4FC'];
        const CHECK = '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 10.5l3.5 3.5 7.5-8"/></svg>';

        const seg = root.querySelector('.cp1-seg');
        const segBtns = Array.from(root.querySelectorAll('.cp1-seg-btn'));
        const panels = Array.from(root.querySelectorAll('.cp1-panel'));
        const dot = root.querySelector('.cp1-dot');
        const hexInput = root.querySelector('.cp1-hex-input');
        const hueRange = root.querySelector('.cp1-range-hue');
        const lightRange = root.querySelector('.cp1-range-light');
        const hueVal = root.querySelector('.cp1-hue-val');
        const lightVal = root.querySelector('.cp1-light-val');
        const copyBtn = root.querySelector('.cp1-copy-btn');
        let current = '#0D84FF';

        // 触发器：收起时只显示当前色块和 HEX，点开才是浮层
        const wrap = root.closest('details');
        const triggerPreview = wrap ? wrap.querySelector('.color-preview') : null;
        const triggerLabel = wrap ? wrap.querySelector('.color-hex-label') : null;

        function paintTrigger() {
            if (triggerPreview) triggerPreview.style.background = current;
            if (triggerLabel) triggerLabel.textContent = current;
        }

        function closePopover() {
            if (wrap) wrap.open = false;
        }

        function normalize(value) {
            let v = String(value || '').trim().toUpperCase();
            if (/^#[0-9A-F]{3}$/.test(v)) v = '#' + v[1] + v[1] + v[2] + v[2] + v[3] + v[3];
            return /^#[0-9A-F]{6}$/.test(v) ? v : '';
        }

        function hexToHsl(hex) {
            const r = parseInt(hex.slice(1, 3), 16) / 255;
            const g = parseInt(hex.slice(3, 5), 16) / 255;
            const b = parseInt(hex.slice(5, 7), 16) / 255;
            const max = Math.max(r, g, b);
            const min = Math.min(r, g, b);
            const l = (max + min) / 2;
            const d = max - min;
            let h = 0;
            if (d) {
                if (max === r) h = ((g - b) / d) % 6;
                else if (max === g) h = (b - r) / d + 2;
                else h = (r - g) / d + 4;
                h *= 60;
                if (h < 0) h += 360;
            }
            return { h: Math.round(h), l: Math.round(l * 100) };
        }

        function hslToHex(h, s, l) {
            l /= 100;
            const a = (s * Math.min(l, 1 - l)) / 100;
            const f = (n) => {
                const k = (n + h / 30) % 12;
                const c = l - a * Math.max(Math.min(k - 3, 9 - k, 1), -1);
                return Math.round(255 * c).toString(16).padStart(2, '0');
            };
            return ('#' + f(0) + f(8) + f(4)).toUpperCase();
        }

        function updateLightTrack(h) {
            lightRange.style.background = 'linear-gradient(90deg, hsl(' + h + ',95%,20%), hsl(' + h + ',95%,52%), hsl(' + h + ',95%,85%))';
        }

        // opts.silent 不派发事件（回填用）；opts.select=false 不点亮色块；
        // opts.syncSliders=false 拖动滑块时别回写滑块，否则会被取整拽回去。
        function apply(hex, opts) {
            const options = opts || {};
            const next = normalize(hex);
            if (!next) return;
            current = next;
            dot.style.background = next;
            hexInput.value = next;
            paintTrigger();
            root.querySelectorAll('.cp1-swatch').forEach((el) => {
                el.classList.toggle('active', options.select !== false && el.dataset.color === next);
            });
            if (options.syncSliders !== false) {
                const hsl = hexToHsl(next);
                hueRange.value = hsl.h;
                lightRange.value = Math.min(Math.max(hsl.l, 20), 85);
                hueVal.textContent = hsl.h + '°';
                lightVal.textContent = lightRange.value + '%';
                updateLightTrack(hsl.h);
            }
            if (!options.silent) {
                root.dispatchEvent(new CustomEvent('color-change', { detail: { color: current } }));
            }
        }

        function renderSwatches(selector, colors) {
            const box = root.querySelector(selector);
            box.innerHTML = colors.map((hex) => (
                '<button type="button" class="cp1-swatch" data-color="' + hex + '"' +
                ' style="background:' + hex + ';--swatch-color:' + hex + '"' +
                ' aria-label="' + hex + '" title="' + hex + '">' + CHECK + '</button>'
            )).join('');
        }

        function onSliderInput() {
            const h = Number(hueRange.value);
            const l = Number(lightRange.value);
            hueVal.textContent = h + '°';
            lightVal.textContent = l + '%';
            updateLightTrack(h);
            apply(hslToHex(h, 92, l), { syncSliders: false });
        }

        renderSwatches('[data-group="vibrant"]', VIBRANT);
        renderSwatches('[data-group="pastel"]', PASTEL);

        root.addEventListener('click', (event) => {
            const swatch = event.target.closest('.cp1-swatch');
            if (swatch) {
                apply(swatch.dataset.color);
                closePopover();      // 选完就走，别让浮层挡着表单
                return;
            }

            const segBtn = event.target.closest('.cp1-seg-btn');
            if (segBtn) {
                const target = segBtn.dataset.target;
                seg.dataset.tab = target;
                segBtns.forEach((b) => b.classList.toggle('active', b === segBtn));
                panels.forEach((p) => p.classList.toggle('active', p.dataset.panel === target));
                return;
            }

            if (event.target.closest('.cp1-copy-btn')) {
                if (navigator.clipboard && navigator.clipboard.writeText) {
                    navigator.clipboard.writeText(current).catch(() => {});
                }
                copyBtn.style.color = '#10B981';
                setTimeout(() => { copyBtn.style.color = ''; }, 900);
            }
        });

        hueRange.addEventListener('input', onSliderInput);
        lightRange.addEventListener('input', onSliderInput);

        hexInput.addEventListener('change', () => {
            const next = normalize(hexInput.value);
            if (next) {
                apply(next);
                closePopover();
            } else {
                hexInput.value = current;
            }
        });

        // 点浮层外面、按 Esc 都收起
        document.addEventListener('click', (event) => {
            if (wrap && wrap.open && !wrap.contains(event.target)) wrap.open = false;
        });
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && wrap && wrap.open) wrap.open = false;
        });

        // 浮层用 fixed 定位：表单是滚动容器，absolute 会被裁掉半截。
        function placePopover() {
            if (!wrap || !wrap.open) return;
            const trigger = wrap.querySelector('.color-trigger');
            const pop = wrap.querySelector('.color-popover');
            if (!trigger || !pop) return;
            const rect = trigger.getBoundingClientRect();
            const width = Math.min(320, window.innerWidth - 16);
            // 用实际高度判断放不放得下，估计值会把能向下展开的挤到上方
            const height = pop.offsetHeight || 300;
            let top = rect.bottom + 8;
            if (top + height > window.innerHeight - 8) {
                top = Math.max(8, rect.top - height - 8);
            }
            pop.style.position = 'fixed';
            pop.style.width = width + 'px';
            pop.style.minWidth = width + 'px';
            pop.style.maxWidth = width + 'px';
            // 右对齐触发器：触发器比浮层宽时，浮层贴着右边不飘
            pop.style.left = Math.max(8, Math.min(rect.right - width, window.innerWidth - width - 8)) + 'px';
            pop.style.top = top + 'px';
        }

        if (wrap) {
            wrap.addEventListener('toggle', () => {
                if (wrap.open) placePopover();
            });
            // 滚动或缩放时收起，浮层不会跟着漂；浮层内部滚动不关
            window.addEventListener('scroll', (event) => {
                if (!wrap.open) return;
                if (event.target === wrap || (event.target instanceof Node && wrap.contains(event.target))) return;
                wrap.open = false;
            }, true);
            window.addEventListener('resize', () => {
                if (wrap.open) wrap.open = false;
            });
        }

        apply(current, { silent: true });
        root.cp1 = { setColor: apply };
    }

    function syncAccentPicker(item) {
        const picker = document.querySelector('[data-color-picker]');
        if (picker && picker.cp1) picker.cp1.setColor(accentHex(item), { silent: true });
    }

    function applyAccent(item) {
        const custom = isIconUrl(item.icon);
        const colorField = $('field-color');
        if (colorField) colorField.classList.toggle('hidden', custom);
        const dropdown = $('f-accent-dropdown');
        if (custom && dropdown) dropdown.open = false;

        const preview = $('icon-preview');
        if (custom) {
            preview.className = 'icon-preview is-custom';
            preview.style.removeProperty('--tone');
            preview.style.background = '';
            return;
        }
        const hex = accentHex(item);
        preview.className = 'icon-preview';
        preview.style.setProperty('--tone', hex);
        preview.style.background = hexToSoft(hex);
    }

    // ------------------------------------------------------------ 执行设置

    function cmdBlock(options) {
        return (
            '<div class="field' + (options.wide ? ' span-2' : '') + '">' +
            (options.label
                ? '<span class="label" data-help="' + esc(T(options.help)) + '">' + esc(T(options.label)) + '</span>'
                : '') +
            '<div class="cmd-box">' +
            '<textarea class="cmd" id="cmd-' + options.key + '" data-key="' + options.key + '" ' +
            'spellcheck="false" placeholder="' + esc(T(options.placeholder)) + '"></textarea>' +
            '<div class="cmd-bar">' +
            '<span class="cmd-note">' + esc(T(options.note || '')) + '</span>' +
            '<button class="btn-test" type="button" data-test="' + options.key + '">' +
            icon('play') + '<span>' + T('测试') + '</span></button>' +
            '</div>' +
            '</div>' +
            '<div class="test-out hidden" id="out-' + options.key + '"></div>' +
            '</div>'
        );
    }

    function inlineItem(label, help, control, extraClass) {
        return (
            '<div class="inline-item' + (extraClass ? ' ' + extraClass : '') + '">' +
            '<span class="label"' + (help ? ' data-help="' + esc(T(help)) + '"' : '') + '>' + esc(T(label)) + '</span>' +
            control +
            '</div>'
        );
    }

    function runRow(item) {
        const shell = normalizeShell(item._shell);
        const waiting = item._wait ? 'wait' : 'launch';
        const hidden = item._hidden === false ? 'normal' : 'hidden';

        let markup = '';

        if (item.type === 'toggle') {
            markup += inlineItem('当前状态',
                '每执行一次自动翻转，记在这台电脑上，手机重连后照样对得上。',
                '<div class="inline-switch">' +
                '<button class="switch" id="f-value" role="switch" aria-checked="' +
                (item.value ? 'true' : 'false') + '"></button>' +
                '<span class="switch-word">' + (item.value ? T('已开启') : T('已关闭')) + '</span>' +
                '</div>');
        }

        markup += inlineItem('运行环境', shellHelp(),
            segmentedMarkup('f-shell', shellOptions(), shell, 'sm', false));

        markup += inlineItem('运行方式',
            '启动即走：命令发出就结束，适合打开程序。等待完成：等它真的跑完并拿到退出码，' +
            '适合关机、脚本这类要确认结果的命令；连续 60 秒没有任何输出会当成卡住停掉。',
            segmentedMarkup('f-mode', [
                { value: 'launch', label: '启动即走' },
                { value: 'wait', label: '等待完成' },
            ], waiting, 'sm', false));

        if (!isLinux()) {
            markup += inlineItem('终端窗口',
                '隐藏：不闪黑窗口。显示：命令自己弹窗，调试时能看清报错。',
                segmentedMarkup('f-window', [
                    { value: 'hidden', label: '隐藏' },
                    { value: 'normal', label: '显示' },
                ], hidden, 'sm', false));
        }

        // 启动即走下没有回执可言：进程在后台自己跑，手机端也不消费它的输出。
        const receiptOff = !item._wait;
        markup += inlineItem('显示回执',
            '仅在「等待完成」下可用。打开后，手机端实时显示命令输出、退出码和耗时。',
            '<div class="inline-switch">' +
            '<button class="switch" id="f-receipt" role="switch" aria-checked="' +
            (item._receipt && !receiptOff ? 'true' : 'false') + '"' +
            (receiptOff ? ' disabled' : '') + '></button>' +
            '</div>',
            receiptOff ? 'is-disabled' : '');

        // 手机端只在按钮卡上弹确认：开关和滑块没有这一层，配置项也就不给。
        if (item.type === 'button') {
            markup += inlineItem('安全确认',
                '打开后，手机上执行前先弹一次确认框，点「确定」才执行。',
                '<div class="inline-switch">' +
                '<button class="switch" id="f-confirm" role="switch" aria-checked="' +
                (item.require_confirm ? 'true' : 'false') + '"></button>' +
                '</div>');

            markup +=
                '<div class="inline-item' + (item.require_confirm ? '' : ' hidden') + '" id="confirm-msg-item">' +
                '<span class="label">' + T('确认文案') + '</span>' +
                '<input class="input inline-input" id="f-confirm-msg" maxlength="40" placeholder="' +
                esc(T('确定要关机吗？')) + '" />' +
                '</div>';
        }

        return '<div class="inline-row span-2">' + markup + '</div>' +
            '<div class="note-strip span-2 hidden" id="receipt-note"></div>' +
            '<div class="warn-strip span-2 hidden" id="warn-strip"></div>';
    }

    /** 回执这条线最容易踩的坑：程序不自己退出，就永远没有回执。 */
    function receiptNote(item) {
        // 启动即走没有回执，这条说明只在「等待完成 + 开了回执」时才有意义。
        if (!item._wait || !item._receipt) return '';
        if (isLinux()) {
            return T(
                '命令要自己退出才有回执。连续 60 秒没有任何输出会当成卡住停掉；' +
                    '一直不退出又不输出内容的程序会跑满 5 分钟被强制结束。'
            );
        }
        return T(
            '命令要自己退出才有回执。连续 60 秒没有任何输出会当成卡住停掉；' +
                '任务管理器这类一直不关的程序会跑满 5 分钟被强制结束。'
        );
    }

    function paintReceiptNote(item) {
        const note = $('receipt-note');
        if (!note) return;
        const text = receiptNote(item);
        note.textContent = text;
        note.classList.toggle('hidden', !text);
    }

    /** 切换运行方式后同步回执开关：启动即走一律置灰并取消勾选。 */
    function paintReceiptState(item) {
        const button = $('f-receipt');
        if (!button) return;
        const off = !item._wait;
        if (off) item._receipt = false;
        button.disabled = off;
        button.setAttribute('aria-checked', item._receipt ? 'true' : 'false');
        const row = button.closest('.inline-item');
        if (row) row.classList.toggle('is-disabled', off);
        paintReceiptNote(item);
    }

    function renderExec(item) {
        const body = $('exec-body');
        const examples = isLinux()
            ? {
                toggleOn: 'systemctl --user start my-service',
                toggleOff: 'systemctl --user stop my-service',
                slider: 'brightnessctl set {value}%',
                button: 'loginctl lock-session',
            }
            : {
                toggleOn: 'start "" "D:\\Tools\\light.exe" --on',
                toggleOff: 'start "" "D:\\Tools\\light.exe" --off',
                slider: '"D:\\Tools\\monitor.exe" --brightness {value}',
                button: 'shutdown /s /t 10',
            };
        let markup = '<div class="group-grid">';

        if (item.type === 'toggle') {
            markup += cmdBlock({
                key: 'on', label: '打开时执行',
                help: '开关从「关」拨到「开」时，电脑跑的这条命令。',
                placeholder: examples.toggleOn,
            });
            markup += cmdBlock({
                key: 'off', label: '关闭时执行',
                help: '开关从「开」拨到「关」时，电脑跑的这条命令。',
                placeholder: examples.toggleOff,
            });
        } else if (item.type === 'slider') {
            markup += cmdBlock({
                key: 'exec', label: '命令', wide: true,
                help: '拖动滑块时电脑跑这条命令。写 {value} 的位置会换成当前数值。',
                placeholder: examples.slider,
                note: T('{value} 换成 {min}–{max} 之间的数值', {
                    value: '{value}',
                    min: num(item.min, 0),
                    max: num(item.max, 100),
                }),
            });
            markup +=
                '<div class="field span-2">' +
                '<div class="range-grid">' +
                '  <div><span class="label" data-help="' + esc(T('滑块最左端是多少。')) + '">' + T('最小值') + '</span>' +
                '    <input class="input" type="number" data-field="min" value="' + num(item.min, 0) + '" /></div>' +
                '  <div><span class="label" data-help="' + esc(T('滑块最右端是多少。')) + '">' + T('最大值') + '</span>' +
                '    <input class="input" type="number" data-field="max" value="' + num(item.max, 100) + '" /></div>' +
                '  <div><span class="label" data-help="' + esc(T('每拖一格跳多少。1 最顺，10 最省事。')) + '">' + T('步长') + '</span>' +
                '    <input class="input" type="number" data-field="step" min="1" value="' + num(item.step, 1) + '" /></div>' +
                '  <div><span class="label" data-help="' + esc(T('数值后面跟的单位，比如 % 或 dB，可以不填。')) + '">' + T('单位') + '</span>' +
                '    <input class="input" data-field="unit" maxlength="6" value="' + esc(item.unit || '') + '" /></div>' +
                '  <div><span class="label" data-help="' + esc(T('测试命令时用的数值，也决定手机第一次显示多少。')) + '">' + T('当前数值') + '</span>' +
                '    <input class="input" type="number" data-field="value" value="' + num(item.value, 50) + '" /></div>' +
                '</div>' +
                '</div>';
        } else {
            markup += cmdBlock({
                key: 'exec', label: '命令', wide: true,
                help: '手机按下按钮后，电脑跑的这条命令。',
                placeholder: examples.button,
            });
        }

        markup += runRow(item);
        markup += '</div>';

        body.innerHTML = markup;

        const fields = { exec: '_exec', on: '_exec_on', off: '_exec_off' };
        Object.keys(fields).forEach((key) => {
            const node = $('cmd-' + key);
            if (node) node.value = item[fields[key]] || '';
        });

        paintReceiptNote(item);
    }

    function renderSafety(item) {
        const input = $('f-confirm-msg');
        if (input) input.value = item.confirm_msg || '';

        const warn = $('warn-strip');
        if (!warn) return;
        const slider = item.type === 'slider';
        warn.classList.toggle('hidden', !slider);
        warn.textContent = T('滑块每松开一次就执行一次命令，手机上不会先弹确认。');
    }

    // ------------------------------------------------------------ 测试

    function sampleValue(item, key) {
        if (item.type === 'slider') {
            const field = document.querySelector('[data-field="value"]');
            return num(field ? field.value : item.value, 50);
        }
        if (item.type === 'toggle') return key === 'off' ? 0 : 1;
        return 0;
    }

    // 正在跑的测试：同一时刻只允许一个，按钮就地变成「停止」。
    const testRun = { controller: null, runId: null };

    const LIVE_LIMIT = 40000; // 前端只留这么多字符，超了掐头（用户关心的是最后几行）

    function clip(text) {
        return text.length > LIVE_LIMIT ? text.slice(text.length - LIVE_LIMIT) : text;
    }

    function setTestButton(button, running) {
        if (!button.dataset.label) {
            button.dataset.label = button.innerHTML;
        }
        button.innerHTML = running ? '<span>' + T('停止') + '</span>' : button.dataset.label;
        button.classList.toggle('stopping', running);
    }

    function paintLive(out, head, stdout, stderr) {
        out.className = 'test-out running';
        out.innerHTML =
            '<div class="test-head">' + esc(head) + '</div>' +
            (stdout || stderr
                ? '<pre class="test-body">' + esc(stdout) +
                  (stderr ? '<span class="test-err">' + esc(stderr) + '</span>' : '') + '</pre>'
                : '<div class="test-empty">' + T('还没有输出。') + '</div>');
    }

    function stopTest() {
        const runId = testRun.runId;
        if (runId) {
            fetch(API.testStop, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-HanDeck-Editor': '1' },
                body: JSON.stringify({ run_id: runId }),
            }).catch(() => {});
        }
        if (testRun.controller) testRun.controller.abort();
    }

    async function runTest(button) {
        // 已经在跑：这次点击的意思是「停下」。
        if (testRun.controller) {
            stopTest();
            return;
        }

        const item = current();
        if (!item) return;

        const key = button.dataset.test;
        const field = $('cmd-' + key);
        const command = (field ? field.value : '').trim();
        const out = $('out-' + key);
        if (!command) {
            toast(T('先写命令，再点测试'));
            if (field) field.focus();
            return;
        }

        const rendered = command.replace(/\{value\}/g, String(sampleValue(item, key)));
        out.classList.remove('hidden');
        paintLive(out, T('正在执行'), '', '');
        setTestButton(button, true);

        const controller = new AbortController();
        testRun.controller = controller;
        testRun.runId = null;
        let stdout = '';
        let stderr = '';

        try {
            const response = await fetch(API.test, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-HanDeck-Editor': '1' },
                body: JSON.stringify({
                    command: rendered,
                    shell: normalizeShell(item._shell),
                }),
                signal: controller.signal,
            });
            if (!response.ok) {
                const data = await response.json().catch(() => ({}));
                throw new Error(data.detail || ('HTTP ' + response.status));
            }

            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = '';
            while (true) {
                const chunk = await reader.read();
                if (chunk.done) break;
                buffer += decoder.decode(chunk.value, { stream: true });
                let index;
                while ((index = buffer.indexOf('\n')) >= 0) {
                    const line = buffer.slice(0, index).trim();
                    buffer = buffer.slice(index + 1);
                    if (!line) continue;
                    let event;
                    try {
                        event = JSON.parse(line);
                    } catch (err) {
                        continue;
                    }
                    if (event.run_id) {
                        testRun.runId = event.run_id;
                        continue;
                    }
                    if (event.done) {
                        paintTestDone(out, event, stdout, stderr);
                        continue;
                    }
                    if (event.stream && event.text) {
                        if (event.stream === 'stderr') stderr = clip(stderr + event.text);
                        else stdout = clip(stdout + event.text);
                        paintLive(out, T('正在执行'), stdout, stderr);
                    }
                }
            }
        } catch (error) {
            out.className = 'test-out fail';
            if (error && error.name === 'AbortError') {
                out.innerHTML =
                    '<div class="test-head">' + T('已经停掉') + '</div>' +
                    (stdout || stderr
                        ? '<pre class="test-body">' + esc(stdout) +
                          (stderr ? '<span class="test-err">' + esc(stderr) + '</span>' : '') + '</pre>'
                        : '');
            } else {
                out.innerHTML =
                    '<div class="test-head">' + T('没跑起来') + '</div>' +
                    '<pre class="test-body">' + esc(friendlyNetError(error)) + '</pre>';
            }
        } finally {
            testRun.controller = null;
            testRun.runId = null;
            setTestButton(button, false);
        }
    }

    /** 浏览器的 "Failed to fetch" 只说明请求没走通，人话是「服务不在了」。 */
    function friendlyNetError(error) {
        const raw = (error && error.message) || String(error || '');
        if (/Failed to fetch|NetworkError|Load failed|net::ERR/i.test(raw)) {
            return T('连不上本机服务：HanDeck 可能已经退出。重新启动后再点测试。');
        }
        return raw || T('测试没有跑完');
    }

    function paintTestDone(out, data, stdout, stderr) {
        const body =
            stdout || stderr
                ? '<pre class="test-body">' + esc(stdout) +
                  (stderr ? '<span class="test-err">' + esc(stderr) + '</span>' : '') + '</pre>'
                : '';

        if (data.started === false) {
            out.className = 'test-out fail';
            out.innerHTML = '<div class="test-head">' + T('没跑起来') + '</div>' +
                '<pre class="test-body">' + esc(data.message || '') + '</pre>';
            return;
        }

        if (data.stopped === 'idle') {
            out.className = 'test-out fail';
            out.innerHTML =
                '<div class="test-head">' +
                T('{seconds} 秒没有任何输出，已经停掉', { seconds: num(data.idle_seconds, 15) }) +
                '</div>' +
                '<div class="test-empty">' +
                T('命令可能卡在等输入，或者它自己不会退出。要看到这条命令的真实结果，改用带输出的循环再试。') +
                '</div>' + body;
            return;
        }

        if (data.stopped === 'max') {
            out.className = 'test-out fail';
            out.innerHTML =
                '<div class="test-head">' +
                T('跑满 {seconds} 秒，已经停掉', { seconds: num(data.max_seconds, 300) }) +
                '</div>' +
                '<div class="test-empty">' +
                T('这么大的活建议写成脚本，勾上「显示回执」，在手机上边跑边看。') +
                '</div>' + body;
            return;
        }

        const ok = data.returncode === 0;
        out.className = 'test-out ' + (ok ? 'ok' : 'fail');
        out.innerHTML =
            '<div class="test-head">' + (ok ? T('跑通了') : T('命令返回了错误')) +
            T('· 退出码 {code} · {ms} 毫秒', { code: data.returncode, ms: data.duration_ms }) + '</div>' +
            (body || '<div class="test-empty">' + T('命令跑完了，没有输出。') + '</div>');
    }

    // ------------------------------------------------------------ 选中 / 新建 / 删除

    function select(id) {
        if (state.selectedId === id) return;
        state.selectedId = id;
        closeIconPop();
        renderList();
        renderForm();
        renderPreview();
    }

    function addItem() {
        const item = blankItem();
        state.items.push(item);
        state.selectedId = item.action_id;
        markDirty(true);
        renderList();
        renderForm();
        renderPreview();
        const title = $('f-title');
        title.focus();
        title.select();
    }

    /** 新建和导入共用同一份字段骨架，少一处漏字段就少一个 bug。 */
    function blankItem() {
        return {
            action_id: newId(),
            title: T('新指令'),
            subtitle: '',
            icon: 'zap',
            accent: 'blue',
            type: 'button',
            span: 1,
            require_confirm: false,
            confirm_msg: '',
            _exec: '',
            _exec_on: '',
            _exec_off: '',
            _shell: state.defaultShell,
            _wait: false,
            _hidden: true,
            _receipt: false,
            min: 0,
            max: 100,
            step: 1,
            unit: '',
            value: false,
        };
    }

    function deleteItem() {
        const item = current();
        if (!item) return;
        if (
            !window.confirm(
                T('删除「{name}」？手机上的这张卡片会一起消失。', {
                    name: item.title || T('未命名'),
                })
            )
        )
            return;
        state.items = state.items.filter((entry) => entry.action_id !== item.action_id);
        state.selectedId = state.items.length ? state.items[0].action_id : null;
        markDirty(true);
        renderList();
        renderForm();
        renderPreview();
    }

    // ------------------------------------------------------------ 保存

    function sanitize(item) {
        const kind = item.type === 'toggle' || item.type === 'slider' ? item.type : 'button';
        const out = {
            action_id: item.action_id,
            title: clampText((item.title || '').trim(), DEFENSE.title) || T('未命名'),
            subtitle: clampText((item.subtitle || '').trim(), DEFENSE.subtitle),
            icon: normalizeIcon(item.icon),
            accent: tone(item),
            type: kind,
            span: item.span === 2 ? 2 : 1,
            require_confirm: kind === 'button' && !!item.require_confirm,
        };
        if (out.require_confirm) {
            out.confirm_msg =
                (item.confirm_msg || '').trim() || T('确定要执行「{name}」吗？', { name: out.title });
        }
        if (item._handler) out._handler = item._handler;

        if (out.type === 'toggle') {
            out._exec_on = (item._exec_on || '').trim();
            out._exec_off = (item._exec_off || '').trim();
            out.value = !!item.value;
        } else {
            out._exec = (item._exec || '').trim();
        }

        if (out.type === 'slider') {
            out.min = num(item.min, 0);
            out.max = num(item.max, 100);
            out.step = Math.max(1, num(item.step, 1));
            out.unit = (item.unit || '').trim();
            out.value = num(item.value, out.min);
        }

        out._shell = normalizeShell(item._shell);
        out._wait = !!item._wait;
        out._hidden = item._hidden !== false;
        out._receipt = out._wait && !!item._receipt;
        return out;
    }

    function validate() {
        for (const item of state.items) {
            if (!(item.title || '').trim()) {
                select(item.action_id);
                toast(T('有一条指令还没有标题'));
                return false;
            }
            if (item._handler) continue;
            if (item.type === 'toggle') {
                if (!(item._exec_on || '').trim() && !(item._exec_off || '').trim()) {
                    select(item.action_id);
                    toast(T('「{name}」还没写命令', { name: item.title }));
                    return false;
                }
            } else if (!(item._exec || '').trim()) {
                select(item.action_id);
                toast(T('「{name}」还没写命令', { name: item.title }));
                return false;
            }
            if (item.type === 'slider' && num(item.max, 100) <= num(item.min, 0)) {
                select(item.action_id);
                toast(T('「{name}」的最大值要比最小值大', { name: item.title }));
                return false;
            }
        }
        return true;
    }

    async function save() {
        if (!validate()) return false;
        const button = $('btn-save');
        button.disabled = true;
        try {
            const response = await fetch(API.save, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json', 'X-HanDeck-Editor': '1' },
                body: JSON.stringify({ items: state.items.map(sanitize) }),
            });
            if (!response.ok) {
                const detail = await response.json().catch(() => ({}));
                throw new Error(detail.detail || ('HTTP ' + response.status));
            }
            const data = await response.json();
            state.items = data.items || state.items;
            if (!current() && state.items.length) state.selectedId = state.items[0].action_id;
            markDirty(false);
            renderList();
            renderForm();
            renderPreview();
            toast(T('已保存，手机上会立刻换成新的'));
            return true;
        } catch (error) {
            markDirty(true);
            toast(T('保存失败：{error}', { error: error.message || error }));
            return false;
        } finally {
            button.disabled = !state.dirty;
        }
    }

    // ------------------------------------------------------------ 指令社区
    //
    // 社区是一个公开的静态站点：卡片导出成一段 JSON 贴上去，别人复制回来导入。
    // 这里不联网同步，只做「打开链接 + 复制/读取剪贴板 + 解析粘进来的内容」。

    // 导入时认的字段：和 orderlist.json 一一对应。action_id 一律重新生成，
    // _handler 不收——那是这台电脑上的内置执行源，别人的机器上没有。
    const IMPORT_KEYS = [
        'title', 'subtitle', 'icon', 'accent', 'type', 'span', 'require_confirm', 'confirm_msg',
        '_exec', '_exec_on', '_exec_off', '_shell', '_wait', '_hidden', '_receipt',
        'min', 'max', 'step', 'unit', 'value',
    ];

    async function copyText(text) {
        if (navigator.clipboard && window.isSecureContext) {
            await navigator.clipboard.writeText(text);
            return;
        }
        const node = document.createElement('textarea');
        node.value = text;
        node.style.position = 'fixed';
        node.style.top = '-9999px';
        document.body.appendChild(node);
        node.select();
        document.execCommand('copy');
        node.remove();
    }

    async function exportItem() {
        const item = current();
        if (!item) return;
        const payload = sanitize(item);
        delete payload.action_id;
        delete payload._handler;
        if (isIconUrl(payload.icon)) delete payload.accent;
        try {
            await copyText(JSON.stringify(payload, null, 2));
            toast(T('已复制「{name}」，粘到命令社区就行', { name: item.title || T('未命名') }));
        } catch (error) {
            toast(T('复制失败，浏览器不让写剪贴板'));
        }
    }

    function openCommunity() {
        if (!state.communityUrl) {
            toast(T('还没有配社区地址'));
            return;
        }
        window.open(state.communityUrl, '_blank', 'noopener');
    }

    /** 社区里贴过来的东西五花八门：代码块包着、''' 包着、行尾带逗号、一条或多条。 */
    function readImportText(text) {
        let raw = String(text || '').trim();
        if (!raw) throw new Error(T('还没有粘内容'));
        raw = raw.replace(/^```[a-zA-Z]*\s*/, '').replace(/```$/, '').trim();
        if (raw.startsWith("'''") && raw.endsWith("'''")) raw = raw.slice(3, -3).trim();
        if (raw.endsWith(',')) raw = raw.slice(0, -1).trim();

        try {
            const data = JSON.parse(raw);
            return Array.isArray(data) ? data : [data];
        } catch (error) {
            // 一行一条地贴也认
            const lines = raw.split('\n').map((line) => line.trim().replace(/,$/, '')).filter(Boolean);
            return lines.map((line) => JSON.parse(line));
        }
    }

    function importedItem(raw) {
        if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
        const source = Object.assign({}, raw);
        // 上个项目的社区表把命令放在 datacommand 里，顺手接过来；Windows 才去壳。
        if (!source._exec && typeof source.datacommand === 'string') {
            source._exec = isLinux()
                ? source.datacommand
                : source.datacommand.replace(/^cmd\.exe\s*\/c\s+/i, '');
        }
        if (!String(source.title || '').trim()) return null;

        const item = blankItem();
        IMPORT_KEYS.forEach((key) => {
            if (source[key] !== undefined) item[key] = source[key];
        });
        item.icon = normalizeIcon(item.icon);
        const type = String(item.type || 'button').toLowerCase();
        item.type = ['button', 'toggle', 'slider'].indexOf(type) >= 0 ? type : 'button';
        item.span = Number(item.span) === 2 ? 2 : 1;
        item.title = clampText(String(item.title).trim(), DEFENSE.title);
        item.subtitle = clampText(String(item.subtitle || '').trim(), DEFENSE.subtitle);
        item.require_confirm = !!item.require_confirm;
        item._shell = normalizeShell(item._shell);
        item._wait = !!item._wait;
        item._hidden = item._hidden !== false;
        item._receipt = item._wait && !!item._receipt;
        if (item.type === 'toggle') {
            item.value = !!item.value;
        } else if (item.type === 'slider') {
            item.min = num(item.min, 0);
            item.max = num(item.max, 100);
            item.step = Math.max(1, num(item.step, 1));
            item.unit = String(item.unit || '').slice(0, 6);
            item.value = num(item.value, item.min);
        } else {
            item.value = false;
        }
        return item;
    }

    function showImportError(text) {
        const box = $('import-error');
        box.textContent = text;
        box.classList.remove('hidden');
    }

    async function runImport() {
        $('import-error').classList.add('hidden');

        let rows;
        try {
            rows = readImportText($('import-text').value);
        } catch (error) {
            showImportError(T('这段内容不是有效的 JSON，检查一下是不是复制完整了'));
            return;
        }

        const items = rows.map(importedItem).filter(Boolean);
        if (!items.length) {
            showImportError(T('这段内容里没有能用的指令'));
            return;
        }

        state.items = state.items.concat(items);
        state.selectedId = items[0].action_id;
        markDirty(true);
        renderList();
        renderForm();
        renderPreview();
        closeImport();

        if (!(await save())) return;
        toast(
            items.length === rows.length
                ? T('已导入 {ok} 条，手机上已经能用', { ok: items.length })
                : T('已导入 {ok} 条，另有 {bad} 条认不出来', {
                      ok: items.length,
                      bad: rows.length - items.length,
                  })
        );
    }

    async function pasteClipboard() {
        try {
            const text = await navigator.clipboard.readText();
            if (!text || !text.trim()) {
                toast(T('剪贴板是空的'));
                return;
            }
            $('import-text').value = text;
            $('import-error').classList.add('hidden');
        } catch (error) {
            toast(T('读不到剪贴板，在输入框里按 Ctrl+V'));
        }
    }

    function openImport() {
        $('import-modal').classList.remove('hidden');
        $('import-text').value = '';
        $('import-error').classList.add('hidden');
        setTimeout(() => $('import-text').focus(), 30);
    }

    function closeImport() {
        $('import-modal').classList.add('hidden');
    }

    function bindCommunity() {
        $('btn-import').addEventListener('click', openImport);
        $('btn-export').addEventListener('click', exportItem);
        // 顶栏和导入弹窗各有一个入口，行为一样：都是开浏览器到社区表格。
        ['btn-community', 'btn-community-top'].forEach((id) => {
            const button = $(id);
            if (button) button.addEventListener('click', openCommunity);
        });
        $('btn-paste').addEventListener('click', pasteClipboard);
        $('btn-import-do').addEventListener('click', runImport);
        $('btn-close-import').addEventListener('click', closeImport);
        $('import-modal').addEventListener('click', (event) => {
            if (event.target === $('import-modal')) closeImport();
        });
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') closeImport();
            if ((event.ctrlKey || event.metaKey) && event.key === 'Enter'
                && !$('import-modal').classList.contains('hidden')) {
                event.preventDefault();
                runImport();
            }
        });
    }

    // ------------------------------------------------------------ AI 提示词
    //
    // 提示词是纯文本资产（static/ai-card-prompt.txt），改内容不用动 JS；
    // 点开才取，不占首屏。

    function aiPromptUrl() {
        return isLinux()
            ? '/editor/assets/ai-card-prompt-linux.txt'
            : '/editor/assets/ai-card-prompt.txt';
    }

    async function loadAiPrompt() {
        const box = $('ai-prompt-text');
        if (box.dataset.loaded === '1') return;
        box.textContent = T('正在读取…');
        try {
            const response = await fetch(aiPromptUrl(), { cache: 'no-store' });
            if (!response.ok) throw new Error('HTTP ' + response.status);
            box.textContent = await response.text();
            box.dataset.loaded = '1';
        } catch (error) {
            box.textContent = T('读不到提示词，重开一次编辑器再试');
        }
    }

    function openAiPrompt() {
        $('ai-prompt-modal').classList.remove('hidden');
        loadAiPrompt();
    }

    function closeAiPrompt() {
        $('ai-prompt-modal').classList.add('hidden');
    }

    async function copyAiPrompt() {
        const text = $('ai-prompt-text').textContent || '';
        if (!text.trim()) {
            toast(T('提示词还没读出来'));
            return;
        }
        try {
            await copyText(text);
            toast(T('已复制提示词，粘给 AI 就行'));
        } catch (error) {
            toast(T('复制失败，浏览器不让写剪贴板'));
        }
    }

    function bindAiPrompt() {
        $('btn-ai-prompt').addEventListener('click', openAiPrompt);
        $('btn-copy-ai-prompt').addEventListener('click', copyAiPrompt);
        $('btn-close-ai-prompt').addEventListener('click', closeAiPrompt);
        $('ai-prompt-modal').addEventListener('click', (event) => {
            if (event.target === $('ai-prompt-modal')) closeAiPrompt();
        });
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && !$('ai-prompt-modal').classList.contains('hidden')) {
                closeAiPrompt();
            }
        });
    }

    // ------------------------------------------------------------ 图标选择

    function renderIconGroups(keyword) {
        const search = (keyword || '').trim().toLowerCase();
        const root = $('icon-groups');
        const item = current();
        const active = item ? item.icon : null;
        let matched = 0;
        root.innerHTML = '';

        ICON_GROUPS.forEach((group) => {
            const hits = group.icons.filter(([name, label]) => (
                !search || name.toLowerCase().includes(search) || label.includes(search)
            ));
            if (!hits.length) return;
            matched += hits.length;

            const title = document.createElement('div');
            title.className = 'icon-group-name';
            title.textContent = group.name;
            root.appendChild(title);

            const grid = document.createElement('div');
            grid.className = 'icon-grid';
            hits.forEach(([name, label]) => {
                const cell = document.createElement('button');
                cell.type = 'button';
                cell.className = 'icon-cell' + (name === active ? ' active' : '');
                cell.setAttribute('aria-label', label);
                cell.innerHTML = icon(name);
                cell.addEventListener('click', () => pickIcon(name));
                grid.appendChild(cell);
            });
            root.appendChild(grid);
        });

        if (!matched) {
            root.innerHTML = '<div class="empty">' + T('没有叫这个名字的图标') + '</div>';
        }
    }

    function pickIcon(name) {
        const item = current();
        if (!item) return;
        item.icon = name;
        markDirty(true);
        closeIconPop();
        renderList();
        renderForm();
        renderPreview();
    }

    let iconUrlPreviewToken = 0;

    function switchIconTab(tab) {
        const isUrl = tab === 'url';
        paintSegmented('icon-pop-tabs', isUrl ? 'url' : 'builtin');
        $('icon-panel-builtin').classList.toggle('hidden', isUrl);
        $('icon-panel-url').classList.toggle('hidden', !isUrl);
        placeIconPop();
        if (isUrl) {
            setTimeout(() => $('icon-url-input').focus(), 30);
        } else {
            setTimeout(() => $('icon-search').focus(), 30);
        }
    }

    function previewIconUrl(raw) {
        const url = String(raw || '').trim();
        const box = $('icon-url-preview');
        const hint = $('icon-url-hint');
        const applyBtn = $('icon-url-apply');
        hint.classList.remove('is-error');
        iconUrlPreviewToken += 1;
        const token = iconUrlPreviewToken;

        if (!url) {
            box.innerHTML = icon('link');
            hint.textContent = T('输入 http(s) 图片或 SVG 链接，自带色彩不叠加底色');
            applyBtn.disabled = true;
            return;
        }
        if (!isIconUrl(url)) {
            box.innerHTML = icon('x');
            hint.textContent = T('请输入有效的 http:// 或 https:// 图片链接');
            hint.classList.add('is-error');
            applyBtn.disabled = true;
            return;
        }

        applyBtn.disabled = false;
        hint.textContent = T('正在加载预览…');
        const img = document.createElement('img');
        img.className = 'custom-icon-img';
        img.alt = '';
        img.referrerPolicy = 'no-referrer';
        img.onload = () => {
            if (token !== iconUrlPreviewToken) return;
            hint.textContent = T('图片可用');
            hint.classList.remove('is-error');
        };
        img.onerror = () => {
            if (token !== iconUrlPreviewToken) return;
            box.innerHTML = icon('x');
            hint.textContent = T('图片加载失败，请检查链接是否可访问');
            hint.classList.add('is-error');
        };
        box.innerHTML = '';
        box.appendChild(img);
        img.src = iconProxy(url);
    }

    function applyIconUrl() {
        const url = String($('icon-url-input').value || '').trim();
        if (!isIconUrl(url)) {
            toast(T('请输入有效的 http:// 或 https:// 图片链接'));
            $('icon-url-input').focus();
            return;
        }
        pickIcon(url);
    }

    function placeIconPop() {
        const pop = $('icon-pop');
        if (pop.classList.contains('hidden')) return;
        const trigger = $('icon-trigger').getBoundingClientRect();
        const box = pop.getBoundingClientRect();
        let left = trigger.left;
        let top = trigger.bottom + 10;
        if (left + box.width > window.innerWidth - 16) left = window.innerWidth - box.width - 16;
        if (top + box.height > window.innerHeight - 16) top = trigger.top - box.height - 10;
        pop.style.left = Math.max(16, Math.round(left)) + 'px';
        pop.style.top = Math.max(16, Math.round(top)) + 'px';
    }

    function openIconPop() {
        const pop = $('icon-pop');
        const item = current();
        const isUrl = item && isIconUrl(item.icon);
        pop.classList.remove('hidden');
        $('icon-search').value = '';
        renderIconGroups('');
        $('icon-url-input').value = isUrl ? item.icon : '';
        previewIconUrl($('icon-url-input').value);
        switchIconTab(isUrl ? 'url' : 'builtin');
    }

    function closeIconPop() {
        const pop = $('icon-pop');
        pop.classList.add('hidden');
        pop.style.left = '';
        pop.style.top = '';
    }

    // ------------------------------------------------------------ 悬浮说明
    //
    // 指针一离开有说明的地方、或者移到没有说明的地方，都必须把上一条收掉。
    // 只靠 mouseout 不够：列表和表单会整块重渲染，鼠标下的元素被替换掉时
    // 浏览器不一定派发 mouseout，旧提示就会挂在屏幕上跟着鼠标走，
    // 看起来像「随便指哪个字都在弹说明」。

    function initTips() {
        const tip = $('tip');
        let timer = null;
        let shownNode = null;

        function place(node) {
            const anchor = node.getBoundingClientRect();
            const box = tip.getBoundingClientRect();
            let left = anchor.left;
            let top = anchor.top - box.height - 8;
            if (top < 12) top = anchor.bottom + 10;
            if (left + box.width > window.innerWidth - 12) left = window.innerWidth - box.width - 12;
            tip.style.left = Math.max(12, Math.round(left)) + 'px';
            tip.style.top = Math.max(12, Math.round(top)) + 'px';
        }

        function hide() {
            clearTimeout(timer);
            timer = null;
            shownNode = null;
            tip.classList.remove('show');
            tip.textContent = '';
        }

        document.addEventListener('mouseover', (event) => {
            const node = event.target.closest('[data-help]');
            const text = node ? String(node.dataset.help || '').trim() : '';
            if (!text) {
                if (shownNode !== null || timer !== null) hide();
                return;
            }
            // 同一块说明内部移动（图标 ↔ 文字）不重置，否则框会闪一下再出来
            if (node === shownNode) return;
            clearTimeout(timer);
            timer = setTimeout(() => {
                timer = null;
                shownNode = node;
                tip.textContent = text;
                tip.classList.add('show');
                place(node);
            }, 260);
        });

        document.addEventListener('mouseout', (event) => {
            const node = event.target.closest('[data-help]');
            if (!node) return;
            const next = event.relatedTarget;
            if (next && next.nodeType === 1 && node.contains(next)) return;
            if (shownNode === node || timer !== null) hide();
        });

        window.addEventListener('scroll', hide, true);
        window.addEventListener('resize', hide);
    }

    // ------------------------------------------------------------ 事件绑定

    /** 文本输入：拼音还在组合时一个字都不动，等 compositionend 再收口。
        在组合态里改 value 会把挂在上面的拼音整段打断——表现就是「拼音没落地，
        前面已经打好的字也被吃掉」。HTML 的 maxlength 有同样毛病，所以输入框上不挂它。 */
    function bindTextInput(inputId, field) {
        const input = $(inputId);
        const commit = (node) => {
            const item = current();
            if (!item) return;
            // 只守 DEFENSE 那道防线；建议值只喂给计数器，不拿来截字。
            const value = clampText(node.value, DEFENSE[field]);
            if (value !== node.value) node.value = value;
            item[field] = value;
            paintCount(inputId, suggestOf(item)[field]);
            markDirty(true);
            renderList();
            renderPreview();
        };
        input.addEventListener('input', (event) => {
            if (event.isComposing) return;
            commit(event.target);
        });
        input.addEventListener('compositionend', (event) => commit(event.target));
    }

    function bindForm() {
        bindTextInput('f-title', 'title');
        bindTextInput('f-subtitle', 'subtitle');

        // 颜色卡片：预设、自定义滑块、手输色值都会派 color-change
        const colorPicker = document.querySelector('[data-color-picker]');
        if (colorPicker) {
            colorPicker.addEventListener('color-change', (event) => {
                const item = current();
                if (!item) return;
                item.accent = event.detail.color;
                markDirty(true);
                applyAccent(item);
                renderList();
                renderPreview();
            });
        }

        $('f-type').addEventListener('click', (event) => {
            const button = event.target.closest('button[data-value]');
            const item = current();
            if (!button || !item) return;
            const next = button.dataset.value;
            if (next === item.type) return;

            item.type = next;
            if (next !== 'button') {
                // 手机端只在按钮卡上弹确认，开关和滑块带着这个标记会点了没反应
                item.require_confirm = false;
                item.confirm_msg = '';
            }
            if (next === 'slider') {
                if (item.span !== 2) item.span = 2;
                if (typeof item.value !== 'number') item.value = 50;
            }
            if (next === 'toggle' && typeof item.value !== 'boolean') item.value = false;

            markDirty(true);
            renderList();
            renderForm();
            renderPreview();
        });

        $('f-width').addEventListener('click', (event) => {
            const button = event.target.closest('button[data-value]');
            const item = current();
            if (!button || !item) return;
            item.span = button.dataset.value === '2' ? 2 : 1;
            markDirty(true);
            paintSegmented('f-width', item.span);
            // 建议值跟着宽度走：半宽 15/34，整行 30/68。已有文字不砍，只刷新计数器。
            const tips = suggestOf(item);
            paintCount('f-title', tips.title);
            paintCount('f-subtitle', tips.subtitle);
            renderPreview();
        });

        // 执行区是整块重绘的，用事件委托接住里面所有交互
        const exec = $('exec-body');

        exec.addEventListener('input', (event) => {
            const item = current();
            if (!item) return;

            const textarea = event.target.closest('textarea.cmd');
            if (textarea) {
                const map = { exec: '_exec', on: '_exec_on', off: '_exec_off' };
                item[map[textarea.dataset.key]] = textarea.value;
                markDirty(true);
                return;
            }

            if (event.target.id === 'f-confirm-msg') {
                item.confirm_msg = event.target.value;
                markDirty(true);
                return;
            }

            const field = event.target.closest('[data-field]');
            if (field) {
                const key = field.dataset.field;
                if (key === 'unit') {
                    item.unit = field.value;
                } else {
                    item[key] = num(field.value, item[key]);
                }
                markDirty(true);
                renderPreview();
                renderList();
            }
        });

        exec.addEventListener('click', (event) => {
            const test = event.target.closest('[data-test]');
            if (test) {
                runTest(test);
                return;
            }

            const item = current();
            if (!item) return;

            if (event.target.closest('#f-value')) {
                item.value = !item.value;
                markDirty(true);
                renderExec(item);
                renderList();
                renderPreview();
                return;
            }

            const confirmSwitch = event.target.closest('#f-confirm');
            if (confirmSwitch) {
                item.require_confirm = !item.require_confirm;
                confirmSwitch.setAttribute('aria-checked', item.require_confirm ? 'true' : 'false');
                $('confirm-msg-item').classList.toggle('hidden', !item.require_confirm);
                markDirty(true);
                renderSafety(item);
                renderList();
                renderPreview();
                return;
            }

            const receiptSwitch = event.target.closest('#f-receipt');
            if (receiptSwitch) {
                if (receiptSwitch.disabled || !item._wait) return;
                item._receipt = !item._receipt;
                receiptSwitch.setAttribute('aria-checked', item._receipt ? 'true' : 'false');
                markDirty(true);
                paintReceiptNote(item);
                return;
            }

            const segment = event.target.closest('.segmented button[data-value]');
            if (!segment) return;
            const group = segment.parentElement;
            const value = segment.dataset.value;

            if (group.id === 'f-shell') {
                item._shell = value;
            } else if (group.id === 'f-mode') {
                item._wait = value === 'wait';
                paintReceiptState(item);
                // 运行方式决定卡片有没有右下角那个箭头，预览必须跟着重画。
                renderPreview();
            } else if (group.id === 'f-window') {
                item._hidden = value !== 'normal';
            } else {
                return;
            }
            markDirty(true);
            paintSegmented(group.id, value);
        });

        // 图标
        $('icon-trigger').addEventListener('click', openIconPop);
        $('icon-search').addEventListener('input', (event) => renderIconGroups(event.target.value));
        $('icon-pop-tabs').addEventListener('click', (event) => {
            const btn = event.target.closest('button[data-value]');
            if (btn) switchIconTab(btn.dataset.value);
        });
        let iconUrlTimer = null;
        $('icon-url-input').addEventListener('input', (event) => {
            clearTimeout(iconUrlTimer);
            const value = event.target.value;
            iconUrlTimer = setTimeout(() => previewIconUrl(value), 220);
        });
        $('icon-url-input').addEventListener('keydown', (event) => {
            if (event.key === 'Enter') {
                event.preventDefault();
                applyIconUrl();
            }
        });
        $('icon-url-apply').addEventListener('click', applyIconUrl);
        window.addEventListener('scroll', (event) => {
            const pop = $('icon-pop');
            if (pop.classList.contains('hidden')) return;
            // 弹窗内部滚动（滚轮或拖动滚动条）不能关掉弹窗
            if (event.target === pop || (event.target instanceof Node && pop.contains(event.target))) return;
            closeIconPop();
        }, true);
        window.addEventListener('resize', closeIconPop);
        document.addEventListener('click', (event) => {
            const pop = $('icon-pop');
            if (pop.classList.contains('hidden')) return;
            if (pop.contains(event.target) || $('icon-trigger').contains(event.target)) return;
            closeIconPop();
        });

        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') closeIconPop();
            if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
                event.preventDefault();
                if (state.dirty) save();
            }
        });

        $('btn-add').addEventListener('click', addItem);
        $('btn-delete').addEventListener('click', deleteItem);
        $('btn-save').addEventListener('click', save);
    }

    function paintStatic() {
        $('name-pencil').innerHTML = icon('pencil');
        $('btn-save-icon').innerHTML = icon('check');
        $('btn-add-icon').innerHTML = icon('plus');
        $('btn-delete-icon').innerHTML = icon('trash-2');
        $('btn-import-icon').innerHTML = icon('download');
        $('btn-export-icon').innerHTML = icon('upload');
        $('btn-community-icon').innerHTML = icon('globe');
        $('btn-community-top-icon').innerHTML = icon('globe');
        $('btn-paste-icon').innerHTML = icon('clipboard');
        $('btn-close-import').innerHTML = icon('x');
        $('btn-devices-icon').innerHTML = icon('shield-check');
        $('btn-close-devices').innerHTML = icon('x');
        $('btn-ai-prompt-icon').innerHTML = icon('sparkles');
        $('btn-copy-ai-prompt-icon').innerHTML = icon('clipboard');
        $('btn-close-ai-prompt').innerHTML = icon('x');
    }

    // ------------------------------------------------------------ 已配对设备

    function deviceTime(iso) {
        const match = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
        if (!match) return '';
        return match[2] + '-' + match[3] + ' ' + match[4] + ':' + match[5];
    }

    function disarm(button) {
        clearTimeout(button.armTimer);
        delete button.dataset.armed;
        button.classList.remove('armed');
        button.disabled = false;
        button.textContent = T('移除');
    }

    async function removeDevice(button, device) {
        button.disabled = true;
        button.textContent = T('移除中…');
        try {
            const response = await fetch(API.devices + '/' + encodeURIComponent(device.device_id), {
                method: 'DELETE',
                headers: { 'X-HanDeck-Editor': '1' },
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(data.detail || 'HTTP ' + response.status);
            renderDevices(data.devices || []);
            toast(T('已移除「{name}」', { name: device.name }));
        } catch (error) {
            disarm(button);
            toast(T('移除失败：{error}', { error: error.message || error }));
        }
    }

    /** 第一次点换成「确定移除」，三秒不动就退回原样，省掉一层弹窗。 */
    function onRemoveClick(button, device) {
        if (button.dataset.armed === '1') {
            removeDevice(button, device);
            return;
        }
        button.dataset.armed = '1';
        button.classList.add('armed');
        button.textContent = T('确定移除');
        button.armTimer = setTimeout(() => disarm(button), 3000);
    }

    function renderDevices(devices) {
        const list = $('device-list');
        list.innerHTML = '';
        if (!devices.length) {
            list.innerHTML = '<div class="empty">' + T('还没有手机配对过') + '</div>';
            return;
        }

        devices.forEach((device) => {
            const seen = deviceTime(device.last_seen);
            const row = document.createElement('div');
            row.className = 'device-row';
            row.innerHTML =
                '<div class="device-info">' +
                '<div class="device-name"></div>' +
                '<div class="device-meta">' +
                esc(seen ? T('最近连接 {time}', { time: seen }) : T('还没有连过')) +
                '</div></div>' +
                '<span class="device-badge' + (device.online ? ' online' : '') + '">' +
                (device.online ? T('在线') : T('离线')) +
                '</span>' +
                '<button class="device-remove" type="button">' + T('移除') + '</button>';
            row.querySelector('.device-name').textContent = device.name || T('未命名设备');
            row.querySelector('.device-remove').addEventListener('click', (event) => {
                onRemoveClick(event.currentTarget, device);
            });
            list.appendChild(row);
        });
    }

    async function openDevices() {
        $('devices-modal').classList.remove('hidden');
        $('device-list').innerHTML = '<div class="empty">' + T('正在读取…') + '</div>';
        try {
            const response = await fetch(API.devices);
            const data = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(data.detail || 'HTTP ' + response.status);
            renderDevices(data.devices || []);
        } catch (error) {
            $('device-list').innerHTML =
                '<div class="empty">' +
                T('读取设备列表失败：{error}', { error: error.message || error }) +
                '</div>';
        }
    }

    function closeDevices() {
        $('devices-modal').classList.add('hidden');
    }

    function bindDevices() {
        $('btn-devices').addEventListener('click', openDevices);
        $('btn-close-devices').addEventListener('click', closeDevices);
        $('devices-modal').addEventListener('click', (event) => {
            if (event.target === $('devices-modal')) closeDevices();
        });
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') closeDevices();
        });
    }

    // ------------------------------------------------------------ 设备名

    // 服务端改名要重播 mDNS，回执可能几百毫秒才到；界面先按用户敲的名字上屏，拿到回执再对齐。
    // confirmedName 是服务端确实收下的那个名字，改名失败时拿它回退。
    let confirmedName = '';
    // 手快的用户可能连着改两次：只认最后一次请求的结果，别让先跑的旧回执盖掉新输入。
    let nameSaveToken = 0;

    function showName(text) {
        $('brand-name').textContent = text || T('本机');
    }

    async function saveName(name) {
        $('name-input').classList.add('hidden');
        $('name-btn').classList.remove('hidden');

        if (!name || name === state.serverName) {
            showName(state.serverName || confirmedName);
            return;
        }

        state.serverName = name;
        showName(name);
        renderPreview();

        const token = ++nameSaveToken;
        try {
            const response = await fetch(API.identity, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json', 'X-HanDeck-Editor': '1' },
                body: JSON.stringify({ name: name }),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
            // 服务端已经改完了，这个事实与「界面该不该用它」无关，先在令牌判断之前记下来。
            confirmedName = data.name;
            if (token !== nameSaveToken) return;
            state.serverName = data.name;
            showName(data.name);
            renderPreview();
            toast(T('设备名改成「{name}」', { name: data.name }));
        } catch (error) {
            if (token !== nameSaveToken) return;
            state.serverName = confirmedName;
            showName(confirmedName);
            renderPreview();
            toast(T('改名失败：{error}', { error: error.message || error }));
        }
    }

    function bindNameEdit() {
        const button = $('name-btn');
        const input = $('name-input');

        button.addEventListener('click', () => {
            input.value = state.serverName || '';
            button.classList.add('hidden');
            input.classList.remove('hidden');
            input.focus();
            input.select();
        });

        input.addEventListener('keydown', (event) => {
            if (event.key === 'Enter') {
                event.preventDefault();
                input.blur();
            } else if (event.key === 'Escape') {
                input.dataset.cancel = '1';
                input.blur();
            }
        });

        input.addEventListener('blur', () => {
            if (input.classList.contains('hidden')) return;
            const cancelled = input.dataset.cancel === '1';
            delete input.dataset.cancel;
            if (cancelled) {
                input.classList.add('hidden');
                button.classList.remove('hidden');
                showName(state.serverName);
                return;
            }
            saveName(input.value.trim());
        });
    }

    // ------------------------------------------------------------ 启动

    async function boot() {
        paintStatic();
        initColorPicker();
        initTips();
        bindList();
        bindNameEdit();
        bindDevices();
        bindCommunity();
        bindAiPrompt();
        bindForm();
        markDirty(false);

        try {
            const response = await fetch(API.state);
            if (!response.ok) throw new Error('HTTP ' + response.status);
            const data = await response.json();
            state.platform = data.platform === 'linux' ? 'linux' : 'windows';
            if (Array.isArray(data.shells) && data.shells.length) {
                state.shells = data.shells.map((value) => String(value || '').toLowerCase()).filter(Boolean);
            } else {
                state.shells = state.platform === 'linux' ? ['sh', 'bash'] : ['cmd', 'powershell'];
            }
            const preferredShell = String(data.default_shell || '').toLowerCase();
            state.defaultShell = state.shells.indexOf(preferredShell) >= 0
                ? preferredShell
                : state.shells[0];
            document.documentElement.dataset.platform = state.platform;
            state.items = (data.items || []).map((item) => Object.assign({}, item));
            state.serverName = data.server_name || '';
            confirmedName = state.serverName;
            state.communityUrl = data.community_url || '';
            state.selectedId = state.items.length ? state.items[0].action_id : null;
            showName(state.serverName);
            $('brand-port').textContent = T('端口 {port}', { port: data.port });
        } catch (error) {
            showName(T('读取配置失败'));
            $('brand-port').textContent = String(error.message || error);
        }

        renderList();
        renderForm();
        renderPreview();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
})();
