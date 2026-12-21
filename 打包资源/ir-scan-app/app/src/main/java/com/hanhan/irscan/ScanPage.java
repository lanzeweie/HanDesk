package com.hanhan.irscan;

import android.app.AlertDialog;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.text.InputFilter;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;

import java.util.Locale;

/** 地址扫码页：大字当前码、进度、暂停/继续、上一个/下一个、跳转、帧间隔、锁定地址。 */
public final class ScanPage extends ScrollView implements Page {

    private final ScanEngine scan;
    private final MapStore map;
    private final Runnable onLocked;

    private final TextView tvStd;
    private final TextView tvExt;
    private final TextView tvAddr;
    private final TextView tvCmd;
    private final TextView tvState;
    private final TextView tvAddrPos;
    private final TextView tvCmdPos;
    private final TextView tvTotal;
    private final RatioBar barAddr;
    private final RatioBar barCmd;
    private final TextView btnMain;
    private final TextView btnPrev;
    private final TextView btnNext;
    private final EditText etAddr;
    private final TextView btnJump;
    private final TextView btnLock;
    private final TextView tvGap;
    private final SeekBar seekGap;

    private boolean draggingGap;

    public ScanPage(Context ctx, ScanEngine scan, MapStore map, Runnable onLocked) {
        super(ctx);
        this.scan = scan;
        this.map = map;
        this.onLocked = onLocked;
        setBackgroundColor(Ui.BG);
        setFillViewport(true);

        LinearLayout root = Ui.col(ctx);
        int p = Ui.dp(ctx, 16);
        root.setPadding(p, Ui.dp(ctx, 14), p, Ui.dp(ctx, 24));
        addView(root, new LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT));

        root.addView(Ui.pageTitle(ctx, "地址扫码"), Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 12));

        // ---- 协议变体 ----
        LinearLayout seg = Ui.row(ctx);
        seg.setBackground(Ui.stroke(ctx, Ui.CARD, Ui.BORDER, 22));
        int sp = Ui.dp(ctx, 4);
        seg.setPadding(sp, sp, sp, sp);
        tvStd = segment(ctx, "标准 NEC");
        tvExt = segment(ctx, "NEC 扩展");
        seg.addView(tvStd, Ui.lp(0, Ui.dp(ctx, 44), 1));
        seg.addView(tvExt, Ui.lp(0, Ui.dp(ctx, 44), 1));
        tvStd.setOnClickListener(v -> scan.setVariant(IrCore.VARIANT_STANDARD));
        tvExt.setOnClickListener(v -> scan.setVariant(IrCore.VARIANT_EXT16));
        root.addView(seg, Ui.lp(Ui.MATCH, Ui.WRAP));
        root.addView(Ui.tv(ctx, "扩展模式：第二字节不取反、地址按 16 位发（扫码时高字节为 00）。标准 NEC 扫不到再切过来。", 11, Ui.SUB, false),
                Ui.top(ctx, Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 12), 6));

        // ---- 大字当前码 ----
        LinearLayout big = Ui.card(ctx);
        big.setPadding(Ui.dp(ctx, 16), Ui.dp(ctx, 16), Ui.dp(ctx, 16), Ui.dp(ctx, 14));
        LinearLayout cols = Ui.row(ctx);
        cols.setGravity(Gravity.TOP);
        LinearLayout left = Ui.col(ctx);
        left.addView(Ui.tv(ctx, "地址", 12, Ui.SUB, true), Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 8));
        tvAddr = Ui.mono(ctx, "0x00", 46, Ui.MAIN, true);
        left.addView(tvAddr);
        LinearLayout right = Ui.col(ctx);
        right.addView(Ui.tv(ctx, "命令", 12, Ui.SUB, true), Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 8));
        tvCmd = Ui.mono(ctx, "0x00", 46, Ui.MAIN, true);
        right.addView(tvCmd);
        cols.addView(left, Ui.lp(0, Ui.WRAP, 1));
        cols.addView(right, Ui.lp(0, Ui.WRAP, 1));
        big.addView(cols, Ui.lp(Ui.MATCH, Ui.WRAP));
        tvState = Ui.tv(ctx, "● 待开始", 13, Ui.SUB, true);
        big.addView(tvState, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 14));
        root.addView(big, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 12));

        // ---- 进度 ----
        LinearLayout prog = Ui.card(ctx);
        LinearLayout rowA = Ui.row(ctx);
        rowA.addView(Ui.tv(ctx, "地址进度", 13, Ui.MAIN, true), Ui.lp(0, Ui.WRAP, 1));
        tvAddrPos = Ui.mono(ctx, "第 1 / 256 个", 13, Ui.MAIN, true);
        rowA.addView(tvAddrPos);
        prog.addView(rowA, Ui.lp(Ui.MATCH, Ui.WRAP));
        barAddr = new RatioBar(ctx, Ui.BLUE);
        prog.addView(barAddr, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.dp(ctx, 6)), 8));

        LinearLayout rowB = Ui.row(ctx);
        rowB.addView(Ui.tv(ctx, "命令进度", 13, Ui.MAIN, true), Ui.lp(0, Ui.WRAP, 1));
        tvCmdPos = Ui.mono(ctx, "第 1 / 256 个", 13, Ui.MAIN, true);
        rowB.addView(tvCmdPos);
        prog.addView(rowB, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 14));
        barCmd = new RatioBar(ctx, Ui.ORANGE);
        prog.addView(barCmd, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.dp(ctx, 6)), 8));

        tvTotal = Ui.mono(ctx, "已发出 0 / 65536 帧", 11, Ui.SUB, false);
        prog.addView(tvTotal, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 10));
        root.addView(prog, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 12));

        // ---- 控制 ----
        LinearLayout ctrl = Ui.card(ctx);
        btnMain = Ui.button(ctx, "开始扫码", Ui.BLUE, 0xFFFFFFFF, 56);
        btnMain.setTextSize(17);
        btnMain.setOnClickListener(v -> {
            if (scan.isRunning()) {
                scan.pause();
            } else {
                scan.resume();
            }
        });
        ctrl.addView(btnMain, Ui.lp(Ui.MATCH, Ui.WRAP));

        LinearLayout stepRow = Ui.row(ctx);
        btnPrev = Ui.outlineButton(ctx, "上一个", 48);
        btnNext = Ui.outlineButton(ctx, "下一个", 48);
        btnPrev.setOnClickListener(v -> scan.step(-1));
        btnNext.setOnClickListener(v -> scan.step(+1));
        stepRow.addView(btnPrev, Ui.right(ctx, Ui.lp(0, Ui.WRAP, 1), 10));
        stepRow.addView(btnNext, Ui.lp(0, Ui.WRAP, 1));
        ctrl.addView(stepRow, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 10));

        TextView hint = Ui.tv(ctx, "反应有延迟：暂停后点「上一个」逐帧往回调并重发，灯效跟着变的那一帧就是触发码。", 11, Ui.SUB, false);
        hint.setLineSpacing(Ui.dp(ctx, 2), 1f);
        ctrl.addView(hint, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 10));
        root.addView(ctrl, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 12));

        // ---- 手动跳转 ----
        LinearLayout jump = Ui.card(ctx);
        jump.addView(Ui.tv(ctx, "手动跳转地址", 13, Ui.MAIN, true), Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 8));
        LinearLayout jumpRow = Ui.row(ctx);
        etAddr = new EditText(ctx);
        etAddr.setHint("如 1A");
        etAddr.setHintTextColor(Ui.SUB);
        etAddr.setTextColor(Ui.MAIN);
        etAddr.setTextSize(15);
        etAddr.setTypeface(Typeface.MONOSPACE);
        etAddr.setSingleLine(true);
        etAddr.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        etAddr.setFilters(new InputFilter[]{new InputFilter.LengthFilter(5)});
        etAddr.setImeOptions(EditorInfo.IME_ACTION_DONE);
        etAddr.setBackground(Ui.fill(ctx, Ui.GREY_BG, 14));
        etAddr.setPadding(Ui.dp(ctx, 12), Ui.dp(ctx, 10), Ui.dp(ctx, 12), Ui.dp(ctx, 10));
        etAddr.setOnEditorActionListener((v, actionId, event) -> {
            submitJump();
            return true;
        });
        btnJump = Ui.button(ctx, "跳转", Ui.BLUE_BG, Ui.BLUE, 48);
        btnJump.setOnClickListener(v -> submitJump());
        jumpRow.addView(etAddr, Ui.lp(0, Ui.dp(ctx, 48), 1));
        jumpRow.addView(btnJump, Ui.left(ctx, Ui.lp(Ui.WRAP, Ui.dp(ctx, 48)), 10));
        jump.addView(jumpRow, Ui.lp(Ui.MATCH, Ui.WRAP));
        root.addView(jump, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 12));

        // ---- 锁定地址 ----
        btnLock = Ui.button(ctx, "锁定此地址，去命令映射", Ui.GREEN_BG, Ui.GREEN, 52);
        btnLock.setOnClickListener(v -> {
            scan.pause();
            int variant = scan.variant();
            int addr = ScanEngine.addressAt(scan.shownPos() >> 8);
            if (map.isLocked() && map.variant() == variant && map.address() == addr) {
                onLocked.run();
                return;
            }
            if (map.count() > 0) {
                new AlertDialog.Builder(ctx)
                        .setTitle("切换锁定地址")
                        .setMessage("当前 " + Ui.addrText(map.variant(), map.address()) + " 的 " + map.count()
                                + " 个标注会被清空，先导出映射才能保留。")
                        .setPositiveButton("切换", (d, w) -> lockTo(variant, addr))
                        .setNegativeButton("取消", null)
                        .show();
            } else {
                lockTo(variant, addr);
            }
        });
        root.addView(btnLock, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 12));

        // ---- 速度 ----
        LinearLayout speed = Ui.card(ctx);
        LinearLayout gapRow = Ui.row(ctx);
        gapRow.addView(Ui.tv(ctx, "帧间隔（每帧发完后等待）", 13, Ui.MAIN, true), Ui.lp(0, Ui.WRAP, 1));
        tvGap = Ui.mono(ctx, "60 ms", 15, Ui.BLUE, true);
        gapRow.addView(tvGap);
        speed.addView(gapRow, Ui.lp(Ui.MATCH, Ui.WRAP));
        seekGap = new SeekBar(ctx);
        seekGap.setMax(ScanEngine.GAP_MAX - ScanEngine.GAP_MIN);
        seekGap.setProgress(ScanEngine.GAP_DEFAULT - ScanEngine.GAP_MIN);
        seekGap.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar sb, int progress, boolean fromUser) {
                if (fromUser) {
                    tvGap.setText((ScanEngine.GAP_MIN + progress) + " ms");
                }
            }

            @Override
            public void onStartTrackingTouch(SeekBar sb) {
                draggingGap = true;
            }

            @Override
            public void onStopTrackingTouch(SeekBar sb) {
                draggingGap = false;
                scan.setGap(ScanEngine.GAP_MIN + sb.getProgress());
            }
        });
        speed.addView(seekGap, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 4));
        LinearLayout gapScale = Ui.row(ctx);
        gapScale.addView(Ui.tv(ctx, ScanEngine.GAP_MIN + " ms", 11, Ui.SUB, false), Ui.lp(0, Ui.WRAP, 1));
        TextView mid = Ui.tv(ctx, "30–200 ms 可调", 11, Ui.SUB, false);
        mid.setGravity(Gravity.CENTER);
        gapScale.addView(mid, Ui.lp(0, Ui.WRAP, 2));
        TextView max = Ui.tv(ctx, ScanEngine.GAP_MAX + " ms", 11, Ui.SUB, false);
        max.setGravity(Gravity.END);
        gapScale.addView(max, Ui.lp(0, Ui.WRAP, 1));
        speed.addView(gapScale, Ui.lp(Ui.MATCH, Ui.WRAP));
        root.addView(speed, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 12));

        scan.setListener(this::render);
        render();
    }

    private static TextView segment(Context ctx, String text) {
        TextView v = Ui.tv(ctx, text, 15, Ui.SUB, true);
        v.setGravity(Gravity.CENTER);
        return v;
    }

    private void lockTo(int variant, int addr) {
        map.lock(variant, addr);
        onLocked.run();
    }

    private void submitJump() {
        Context ctx = getContext();
        int addr = parseHexAddr(etAddr.getText().toString());
        if (addr < 0) {
            Ui.toast(ctx, "请输入 1–2 位十六进制地址，例如 1A");
            return;
        }
        etAddr.clearFocus();
        Ui.hideKeyboard(etAddr);
        scan.jumpToAddress(addr);
    }

    private static int parseHexAddr(String raw) {
        String s = raw.trim().toUpperCase(Locale.ROOT);
        if (s.startsWith("0X")) {
            s = s.substring(2);
        }
        if (s.isEmpty() || s.length() > 2) {
            return -1;
        }
        try {
            return Integer.parseInt(s, 16);
        } catch (NumberFormatException e) {
            return -1;
        }
    }

    private void styleSegment(TextView v, boolean selected) {
        Context ctx = getContext();
        v.setBackground(selected ? Ui.fill(ctx, Ui.BLUE_BG, 18) : Ui.fill(ctx, 0x00000000, 18));
        v.setTextColor(selected ? Ui.BLUE : Ui.SUB);
    }

    private void render() {
        int variant = scan.variant();
        boolean ext = variant == IrCore.VARIANT_EXT16;
        styleSegment(tvStd, !ext);
        styleSegment(tvExt, ext);

        int last = scan.lastSent();
        boolean sending = scan.sending() >= 0;
        int pos = scan.shownPos();
        int addr = ScanEngine.addressAt(pos >> 8);
        int cmd = pos & 0xFF;
        tvAddr.setText(Ui.hex2(addr));
        tvCmd.setText(Ui.hex2(cmd));

        boolean running = scan.isRunning();
        boolean done = last >= ScanEngine.TOTAL - 1;
        String err = scan.error();
        String state;
        int stateColor;
        if (err != null) {
            state = "发射失败：" + err;
            stateColor = Ui.RED;
        } else if (sending) {
            state = "正在发送";
            stateColor = Ui.BLUE;
        } else if (running) {
            state = "扫描中";
            stateColor = Ui.BLUE;
        } else if (done) {
            state = "全部扫完";
            stateColor = Ui.GREEN;
        } else if (last < 0) {
            state = "待开始";
            stateColor = Ui.SUB;
        } else {
            state = "已暂停";
            stateColor = Ui.ORANGE;
        }
        tvState.setText("● " + state);
        tvState.setTextColor(stateColor);

        int addrIdx = pos >> 8;
        tvAddrPos.setText("第 " + (addrIdx + 1) + " / 256 个");
        barAddr.setRatio((addrIdx + 1) / 256f);
        tvCmdPos.setText("第 " + (cmd + 1) + " / 256 个");
        barCmd.setRatio((cmd + 1) / 256f);
        tvTotal.setText("已发出 " + Math.max(0, last + 1) + " / 65536 帧");

        if (running) {
            btnMain.setText("暂停");
        } else if (done) {
            btnMain.setText("重新扫描");
        } else if (last < 0) {
            btnMain.setText("开始扫码");
        } else {
            btnMain.setText("继续扫描");
        }

        if (!draggingGap) {
            int gap = scan.gapMs();
            tvGap.setText(gap + " ms");
            int progress = gap - ScanEngine.GAP_MIN;
            if (seekGap.getProgress() != progress) {
                seekGap.setProgress(progress);
            }
        }
    }

    @Override
    public void onShown() {
        render();
    }

    @Override
    public void onHidden() {
    }

    /** 圆角细进度条，按比例填充。 */
    private static final class RatioBar extends View {
        private final Paint bg = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint fg = new Paint(Paint.ANTI_ALIAS_FLAG);
        private float ratio;

        RatioBar(Context ctx, int color) {
            super(ctx);
            bg.setColor(0xFFEEF0F3);
            fg.setColor(color);
        }

        void setRatio(float value) {
            float r = Math.max(0f, Math.min(1f, value));
            if (r != ratio) {
                ratio = r;
                invalidate();
            }
        }

        @Override
        protected void onDraw(Canvas canvas) {
            float w = getWidth();
            float h = getHeight();
            float rad = h / 2f;
            canvas.drawRoundRect(0, 0, w, h, rad, rad, bg);
            if (ratio > 0) {
                canvas.drawRoundRect(0, 0, Math.max(h, w * ratio), h, rad, rad, fg);
            }
        }
    }
}
