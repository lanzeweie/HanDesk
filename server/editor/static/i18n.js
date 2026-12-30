/* 编辑器页面的双语：中文原文就是 key，英文查表，查不到退回中文。
   语言由服务端渲染页面时注入到 <html data-lang>（托盘里切的就是这个），
   所以首帧就是对的，不会先闪一屏中文。
   静态文案用 data-i18n / data-i18n-help / data-i18n-placeholder / data-i18n-title
   / data-i18n-aria 标记；动态文案在 app.js 里写 T('原文', { 变量 })。 */
(function (global) {
    'use strict';

    const EN = {
        // ---------------- 顶栏 ----------------
        'HanDeck 编辑器': 'HanDeck editor',
        '改这台电脑在手机上的名字': 'Rename this computer on your phone',
        '正在读取配置': 'Loading…',
        '这台电脑的名字': 'Computer name',
        '在浏览器里打开命令社区': 'Open the command hub in your browser',
        '命令社区': 'Command hub',
        '设备': 'Devices',
        '已保存': 'Saved',
        '未保存': 'Unsaved',
        '保存': 'Save',
        // ---------------- 列表 ----------------
        '指令': 'Commands',
        '手机主界面上，这些卡片从上到下就是这个顺序。按住一条拖动，可以换位置。':
            'On the phone these cards appear top to bottom in this order. Drag a row to reorder.',
        '从命令社区复制一段 JSON，粘进来就多一条一样的指令。':
            'Copy a JSON snippet from the command hub and paste it here to add the same command.',
        '导入': 'Import',
        '新建': 'New',
        '还没有指令。<br />点右上角「新建」加一条。':
            'No commands yet.<br />Tap “New” in the top right to add one.',
        '未命名': 'Untitled',
        '没有说明': 'No description',
        // ---------------- 表单 ----------------
        '未选择指令': 'No command selected',
        '卡片': 'Card',
        '手机上这张卡片长什么样：标题、说明、图标、颜色。':
            'How this card looks on the phone: title, description, icon, colour.',
        '把这张卡片复制成一段 JSON，贴到命令社区里别人就能用。':
            'Copy this card as JSON so others can use it from the command hub.',
        '导出': 'Export',
        '让 AI 生成卡片提示词': 'Generate a card prompt with AI',
        '复制一段写给 AI 的提示词，说清你要什么，它会生成能直接导入的卡片。':
            'Copy a prompt for an AI: describe what you want and it writes a card you can import directly.',
        '把这段交给 AI，说清你要什么，它写出的 JSON 直接从「导入」粘进来就能用。':
            'Hand this to an AI, describe what you want, then paste its JSON into “Import”.',
        '复制提示词': 'Copy prompt',
        '已复制提示词，粘给 AI 就行': 'Prompt copied — paste it into your AI',
        '提示词还没读出来': 'The prompt has not loaded yet',
        '读不到提示词，重开一次编辑器再试':
            'Could not load the prompt — reopen the editor and try again.',
        '删除': 'Delete',
        '标题': 'Title',
        '卡片上最显眼的一行字，四个到八个字最好认。建议半宽 15 个字、整行 30 个字，写长了卡上直接省略。':
            'The most visible line on the card. Four to eight characters read best; 15 on a half-width card, 30 on a full row, and anything longer is clipped on the card.',
        '一键锁屏': 'Lock screen',
        '说明': 'Description',
        '标题下面的一行小字，写清什么时候用它。建议半宽 34 个字、整行 68 个字，写长了卡上直接省略。':
            'A short line under the title: when should you use this? 34 characters on a half-width card, 68 on a full row; anything longer is clipped.',
        '离开座位时快速锁定': 'Lock it when you step away',
        '图标': 'Icon',
        '手机上显示的图标，点开可以按分组找，也能搜名字。':
            'The icon shown on the phone. Browse by group or search by name.',
        '闪电': 'Bolt',
        '换一个': 'Change',
        '内置图标': 'Built-in',
        '图片链接': 'Image URL',
        '自定义图片': 'Custom image',
        '输入 http(s) 图片或 SVG 链接，自带色彩不叠加底色':
            'Enter an http(s) image or SVG URL. Shown in original colours without a tint background.',
        '使用这个图标': 'Use this icon',
        '请输入有效的 http:// 或 https:// 图片链接':
            'Enter a valid http:// or https:// image URL',
        '图片加载失败，请检查链接是否可访问':
            'Failed to load image. Check if the URL is accessible.',
        '图片可用': 'Image ready',
        '正在加载预览…': 'Loading preview…',
        '颜色': 'Colour',
        '图标底色，手机卡片的整体色调跟着它走。从预设里挑一个，或者切到自定义调色相和亮度。':
            'Icon background — the whole card picks up this tint. Pick a preset, or switch to custom and adjust hue and lightness.',
        '预设': 'Presets',
        '自定义': 'Custom',
        '活力': 'Vivid',
        '柔和': 'Soft',
        '色相': 'Hue',
        '亮度': 'Lightness',
        '复制色值': 'Copy colour',
        '蓝': 'Blue',
        '橙': 'Orange',
        '绿': 'Green',
        '红': 'Red',
        // ---------------- 操作 ----------------
        '操作': 'Behaviour',
        '点按或拖动时的执行方式。': 'What happens when you tap or drag.',
        '类型': 'Type',
        '按一次执行一次，不留状态。适合锁屏、关机、打开程序。':
            'Runs once per tap, no state. Good for lock, shutdown, launching apps.',
        '按钮': 'Button',
        '记住开和关两种状态，开的时候跑一条命令，关的时候跑另一条。':
            'Keeps an on/off state: one command for on, another for off.',
        '开关': 'Toggle',
        '拖出一个数值，每拖一次跑一次命令，命令里的 {value} 换成当前数值。':
            'Drags out a number. Every change runs the command with {value} replaced by the current number.',
        '滑块': 'Slider',
        '宽度': 'Width',
        '半宽两条并排，整行独占一行。': 'Half width fits two per row; full width takes the row.',
        '半宽': 'Half',
        '整行': 'Full',
        // ---------------- 执行 ----------------
        '执行': 'Command',
        '手机上按下去以后，这台电脑执行的命令。':
            'What this computer runs when you press it on the phone.',
        '当前状态': 'Current state',
        '每执行一次自动翻转，记在这台电脑上，手机重连后照样对得上。':
            'Flips on every run and is stored on this computer, so the phone stays in sync after reconnecting.',
        '已开启': 'On',
        '已关闭': 'Off',
        '运行环境': 'Shell',
        'cmd 适合一行系统命令；PowerShell 适合要多步处理的脚本。':
            'cmd suits one-line system commands; PowerShell suits multi-step scripts.',
        'sh 适合一行系统命令；bash 适合要多步处理的脚本。':
            'sh suits one-line system commands; bash suits multi-step scripts.',
        '运行方式': 'Run mode',
        '启动即走：命令发出就结束，适合打开程序。等待完成：等它真的跑完并拿到退出码，适合关机、脚本这类要确认结果的命令；连续 60 秒没有任何输出会当成卡住停掉。':
            'Launch and go: fire and forget, good for opening apps. Wait for it: waits for the exit code, good for shutdown and scripts; 60 seconds without output counts as stuck and stops it.',
        '启动即走': 'Launch and go',
        '等待完成': 'Wait for it',
        '终端窗口': 'Console window',
        '隐藏：不闪黑窗口。显示：命令自己弹窗，调试时能看清报错。':
            'Hidden: no black window. Visible: the command opens its own window so you can read errors while debugging.',
        '隐藏': 'Hidden',
        '显示': 'Visible',
        '显示回执': 'Show output',
        '仅在「等待完成」下可用。打开后，手机端实时显示命令输出、退出码和耗时。':
            'Available only in “Wait for it” mode. Streams live output, exit code and duration to the phone.',
        '安全确认': 'Confirm first',
        '打开后，手机上执行前先弹一次确认框，点「确定」才执行。':
            'When on, the phone asks for confirmation before running.',
        '确认文案': 'Confirm text',
        '确定要关机吗？': 'Shut down now?',
        '命令要自己退出才有回执。连续 60 秒没有任何输出会当成卡住停掉；任务管理器这类一直不关的程序会跑满 5 分钟被强制结束。':
            'A command must exit to produce output. 60 seconds without output counts as stuck; programs that never close (like Task Manager) are stopped at 5 minutes.',
        '命令要自己退出才有回执。连续 60 秒没有任何输出会当成卡住停掉；一直不退出又不输出内容的程序会跑满 5 分钟被强制结束。':
            'A command must exit to produce output. 60 seconds without output counts as stuck; programs that stay open without output are stopped at 5 minutes.',
        '打开时执行': 'Command on',
        '开关从「关」拨到「开」时，电脑跑的这条命令。':
            'Runs on this computer when the toggle goes from off to on.',
        '关闭时执行': 'Command off',
        '开关从「开」拨到「关」时，电脑跑的这条命令。':
            'Runs on this computer when the toggle goes from on to off.',
        '命令': 'Command',
        '拖动滑块时电脑跑这条命令。写 {value} 的位置会换成当前数值。':
            'Runs while the slider moves. {value} is replaced by the current number.',
        '手机按下按钮后，电脑跑的这条命令。':
            'Runs on this computer after the button is pressed on the phone.',
        '测试': 'Test',
        '停止': 'Stop',
        '先写命令，再点测试': 'Write a command first, then test it',
        '正在执行': 'Running',
        '已经停掉': 'Stopped',
        '没跑起来': 'Did not start',
        '命令跑完了，没有输出。': 'Finished with no output.',
        '还没有输出。': 'No output yet.',
        '连不上本机服务：HanDeck 可能已经退出。重新启动后再点测试。':
            'Cannot reach the local service — HanDeck may have quit. Restart it and test again.',
        '测试没有跑完': 'The test did not finish',
        '跑通了': 'Passed',
        '命令返回了错误': 'The command returned an error',
        '退出码': 'exit code',
        '毫秒': 'ms',
        '最小值': 'Min',
        '滑块最左端是多少。': 'Value at the left end of the slider.',
        '最大值': 'Max',
        '滑块最右端是多少。': 'Value at the right end of the slider.',
        '步长': 'Step',
        '每拖一格跳多少。1 最顺，10 最省事。':
            'How much one notch moves. 1 is smoothest, 10 is simplest.',
        '单位': 'Unit',
        '数值后面跟的单位，比如 % 或 dB，可以不填。':
            'Suffix after the number, such as % or dB. Optional.',
        '当前数值': 'Current value',
        '测试命令时用的数值，也决定手机第一次显示多少。':
            'Value used when testing, and the first value the phone shows.',
        '滑块每松开一次就执行一次命令，手机上不会先弹确认。':
            'Each release of the slider runs the command; the phone never asks first.',
        // ---------------- 预览 ----------------
        '预览': 'Preview',
        '手机上自定指令页的样子，改哪一项这里都跟着变。':
            'How the custom-command page looks on the phone; every field updates here.',
        '这里会出现你的指令': 'Your commands show up here',
        '我的电脑': 'My computer',
        '需确认': 'Confirm',
        // ---------------- 图标选择 ----------------
        '搜图标：锁、音量、显示器': 'Search icons: lock, volume, display',
        '没有叫这个名字的图标': 'No icon by that name',
        '未选择': 'None',
        // ---------------- 导入 ----------------
        '导入指令': 'Import command',
        '在命令社区里复制一条指令的 JSON，粘到下面的框里。':
            'Copy a command’s JSON from the command hub and paste it below.',
        '打开命令社区': 'Open command hub',
        '读剪贴板': 'From clipboard',
        '还没有粘内容': 'Nothing pasted yet',
        '这段内容不是有效的 JSON，检查一下是不是复制完整了':
            'That is not valid JSON — check that the copy is complete.',
        '这段内容里没有能用的指令': 'No usable command in that text',
        '剪贴板是空的': 'The clipboard is empty',
        '读不到剪贴板，在输入框里按 Ctrl+V': 'Could not read the clipboard — press Ctrl+V in the box',
        '复制失败，浏览器不让写剪贴板': 'Copy failed — the browser blocked clipboard access',
        '还没有配社区地址': 'No command hub URL configured',
        // ---------------- 设备 ----------------
        '已配对设备': 'Paired devices',
        '移出后这台手机要重新扫码才能连上。':
            'After removing, this phone must scan again to reconnect.',
        '关闭': 'Close',
        '移除': 'Remove',
        '移除中…': 'Removing…',
        '确定移除': 'Remove it',
        '还没有手机配对过': 'No phone has paired yet',
        '还没有连过': 'Never connected',
        '在线': 'online',
        '离线': 'offline',
        '未命名设备': 'Unnamed device',
        '正在读取…': 'Loading…',
        '本机': 'This computer',
        '读取配置失败': 'Could not load the configuration',
        // ---------------- 保存 / 校验 ----------------
        '新指令': 'New command',
        '有一条指令还没有标题': 'One command has no title',
        '已保存，手机上会立刻换成新的': 'Saved — the phone picks it up right away',
        '设备名改成「{name}」': 'Renamed to “{name}”',
        // ---------------- 带变量的整句 ----------------
        '{count} 条': '{count}',
        '最近连接 {time}': 'Last seen {time}',
        '端口 {port}': 'Port {port}',
        '· 退出码 {code} · {ms} 毫秒': ' · exit code {code} · {ms}ms',
        '删除「{name}」？手机上的这张卡片会一起消失。':
            'Delete “{name}”? The card disappears from the phone too.',
        '确定要执行「{name}」吗？': 'Run “{name}”?',
        '「{name}」还没写命令': '“{name}” has no command yet',
        '「{name}」的最大值要比最小值大': '“{name}”: max must be greater than min',
        '保存失败：{error}': 'Save failed: {error}',
        '已复制「{name}」，粘到命令社区就行': 'Copied “{name}” — paste it into the command hub',
        '已导入 {ok} 条，手机上已经能用': 'Imported {ok} — the phone can use them now',
        '已导入 {ok} 条，另有 {bad} 条认不出来':
            'Imported {ok}; {bad} could not be recognised',
        '已移除「{name}」': 'Removed “{name}”',
        '移除失败：{error}': 'Remove failed: {error}',
        '改名失败：{error}': 'Rename failed: {error}',
        '读取设备列表失败：{error}': 'Could not load the device list: {error}',
        '{seconds} 秒没有任何输出，已经停掉': 'No output for {seconds}s — stopped',
        '跑满 {seconds} 秒，已经停掉': 'Hit the {seconds}s limit — stopped',
        '命令可能卡在等输入，或者它自己不会退出。要看到这条命令的真实结果，改用带输出的循环再试。':
            'The command may be waiting for input, or it never exits. To see a real result, use a loop that prints output.',
        '这么大的活建议写成脚本，勾上「显示回执」，在手机上边跑边看。':
            'Work this big belongs in a script — turn on “Show output” and watch it run on the phone.',
        '{value} 换成 {min}–{max} 之间的数值':
            '{value} is replaced by a number between {min} and {max}',
        '还没有指令。': 'No commands yet.',
    };

    const root = document.documentElement;
    const lang = String(root.dataset.lang || 'zh').toLowerCase() === 'en' ? 'en' : 'zh';

    /** 取译文。查不到就返回中文原文。 */
    function T(text, vars) {
        let out = lang === 'en' && EN[text] ? EN[text] : text;
        if (vars) {
            out = String(out).replace(/\{(\w+)\}/g, (whole, name) =>
                Object.prototype.hasOwnProperty.call(vars, name) ? String(vars[name]) : whole
            );
        }
        return out;
    }

    function applyText(scope) {
        scope.querySelectorAll('[data-i18n]').forEach((node) => {
            if (node.dataset.i18nKey === undefined) {
                node.dataset.i18nKey = node.dataset.i18n || node.textContent.trim();
            }
            node.textContent = T(node.dataset.i18nKey);
        });
    }

    function applyAttr(scope, attr, datasetKey, setter) {
        scope.querySelectorAll(`[data-i18n-${attr}]`).forEach((node) => {
            if (node.dataset[datasetKey] === undefined) {
                node.dataset[datasetKey] = node.getAttribute(attr) || '';
            }
            setter(node, T(node.dataset[datasetKey]));
        });
    }

    /** 静态文案上语言。HTML 里写 data-i18n（空值取 textContent）或 data-i18n="原文"。 */
    function apply(rootNode) {
        const scope = rootNode || document;
        applyText(scope);
        applyAttr(scope, 'placeholder', 'i18nPhKey', (node, text) => node.setAttribute('placeholder', text));
        applyAttr(scope, 'title', 'i18nTitleKey', (node, text) => node.setAttribute('title', text));
        applyAttr(scope, 'aria', 'i18nAriaKey', (node, text) => node.setAttribute('aria-label', text));
        applyAttr(scope, 'help', 'i18nHelpKey', (node, text) => node.setAttribute('data-help', text));
        root.lang = lang === 'en' ? 'en' : 'zh-CN';
    }

    global.HD_I18N = { T, apply, lang };

    // 脚本在 body 末尾，DOM 已经解析完：这里直接刷一遍静态文案，
    // 不用等 app.js 启动。
    apply();
})(window);
