package com.hanhan.irscan;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * 遥控面板：按标签自动生成按钮。点按发一次；按住后以 110ms 为周期连发同一命令的完整 NEC 帧
 * （完整帧约 68ms，110ms 周期内发得完）。
 */
public final class PanelPage extends ScrollView implements Page {

    private static final long REPEAT_MS = 110;

    private final Context ctx;
    private final MapStore map;
    private final IrCore ir;
    private final Handler tx;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable onGoMap;
    private final TextView tvSub;
    private final LinearLayout content;

    /** 以下三个字段只在发射线程上读写。 */
    private int repeatCmd = -1;
    private long nextAt;

    private final Runnable repeatTick = this::repeatTick;

    public PanelPage(Context ctx, MapStore map, IrCore ir, Runnable onGoMap) {
        super(ctx);
        this.ctx = ctx;
        this.map = map;
        this.ir = ir;
        this.tx = ir.handler();
        this.onGoMap = onGoMap;
        setBackgroundColor(Ui.BG);
        setFillViewport(true);

        LinearLayout root = Ui.col(ctx);
        int p = Ui.dp(ctx, 16);
        root.setPadding(p, Ui.dp(ctx, 14), p, Ui.dp(ctx, 24));
        addView(root, new LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT));
        root.addView(Ui.pageTitle(ctx, "遥控面板"), Ui.lp(Ui.MATCH, Ui.WRAP));
        tvSub = Ui.tv(ctx, "", 12, Ui.SUB, false);
        root.addView(tvSub, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 6));
        content = Ui.col(ctx);
        root.addView(content, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 2));
    }

    // ---- 面板生成 ----

    @Override
    public void onShown() {
        buildPanel();
    }

    @Override
    public void onHidden() {
        stopRepeat();
    }

    /** 离开页面/App 退后台时停掉长按连发。 */
    public void stopRepeat() {
        tx.post(() -> {
            repeatCmd = -1;
            tx.removeCallbacks(repeatTick);
        });
    }

    private void buildPanel() {
        content.removeAllViews();
        if (!map.isLocked()) {
            tvSub.setText("还没有锁定地址");
            content.addView(stateCard("还没有可用的遥控面板",
                    "先在「扫码」页锁定地址，再到「映射」页给命令打标签，面板会按标签自动生成。"));
            return;
        }
        Map<Integer, MapStore.Entry> all = map.entries();
        List<Integer> power = pick(all, Label.POWER);
        List<Integer> auto = pick(all, Label.AUTO);
        List<Integer> mPlus = pick(all, Label.M_PLUS);
        List<Integer> mMinus = pick(all, Label.M_MINUS);
        List<Integer> sPlus = pick(all, Label.S_PLUS);
        List<Integer> sMinus = pick(all, Label.S_MINUS);
        List<Integer> briPlus = pick(all, Label.BRI_PLUS);
        List<Integer> briMinus = pick(all, Label.BRI_MINUS);
        List<Integer> colors = pick(all, Label.COLOR);
        int usable = power.size() + auto.size() + mPlus.size() + mMinus.size() + sPlus.size()
                + sMinus.size() + briPlus.size() + briMinus.size() + colors.size();
        tvSub.setText("地址 " + Ui.addrText(map.variant(), map.address()) + " · "
                + (map.variant() == IrCore.VARIANT_EXT16 ? "NEC 扩展" : "标准 NEC") + " · " + usable + " 个按键");
        if (usable == 0) {
            content.addView(stateCard("面板还是空的",
                    "把有反应的命令标成开关、AUTO、M±、S±、亮度或颜色，这里会自动出现对应按钮。"));
            return;
        }
        for (int cmd : power) {
            content.addView(actionButton(cmd, "开关", cmdText(cmd), 88, 20), Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.dp(ctx, 88)), 10));
        }
        for (int cmd : auto) {
            content.addView(actionButton(cmd, "AUTO", cmdText(cmd), 72, 18), Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.dp(ctx, 72)), 10));
        }
        addPairGroup("M+", mPlus, "M-", mMinus, 88, 20);
        addPairGroup("S+", sPlus, "S-", sMinus, 88, 20);
        addPairGroup("亮度+", briPlus, "亮度-", briMinus, 88, 20);
        if (!colors.isEmpty()) {
            for (int start = 0; start < colors.size(); start += 3) {
                LinearLayout row = Ui.row(ctx);
                for (int k = 0; k < 3; k++) {
                    int idx = start + k;
                    View child;
                    if (idx < colors.size()) {
                        int cmd = colors.get(idx);
                        MapStore.Entry e = all.get(cmd);
                        String title = e.note.isEmpty() ? "颜色" : e.note;
                        child = actionButton(cmd, title, cmdText(cmd), 62, 15);
                    } else {
                        child = new View(ctx);
                    }
                    LinearLayout.LayoutParams lp = Ui.lp(0, Ui.dp(ctx, 62), 1);
                    if (k > 0) {
                        lp.leftMargin = Ui.dp(ctx, 10);
                    }
                    row.addView(child, lp);
                }
                content.addView(row, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 10));
            }
        }
    }

    private static List<Integer> pick(Map<Integer, MapStore.Entry> all, Label label) {
        List<Integer> out = new ArrayList<>();
        for (Map.Entry<Integer, MapStore.Entry> item : all.entrySet()) {
            if (item.getValue().label == label) {
                out.add(item.getKey());
            }
        }
        return out;
    }

    private static String cmdText(int cmd) {
        return "命令 " + Ui.hex2(cmd);
    }

    private void addPairGroup(String leftTitle, List<Integer> leftCmds, String rightTitle,
                              List<Integer> rightCmds, int heightDp, float titleSp) {
        int rows = Math.max(leftCmds.size(), rightCmds.size());
        for (int i = 0; i < rows; i++) {
            LinearLayout row = Ui.row(ctx);
            View left;
            if (i < leftCmds.size()) {
                int cmd = leftCmds.get(i);
                left = actionButton(cmd, leftTitle, cmdText(cmd), heightDp, titleSp);
            } else {
                left = new View(ctx);
            }
            View right;
            if (i < rightCmds.size()) {
                int cmd = rightCmds.get(i);
                right = actionButton(cmd, rightTitle, cmdText(cmd), heightDp, titleSp);
            } else {
                right = new View(ctx);
            }
            row.addView(left, Ui.right(ctx, Ui.lp(0, Ui.dp(ctx, heightDp), 1), 5));
            row.addView(right, Ui.left(ctx, Ui.lp(0, Ui.dp(ctx, heightDp), 1), 5));
            content.addView(row, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 10));
        }
    }

    private View stateCard(String title, String body) {
        LinearLayout card = Ui.card(ctx);
        card.addView(Ui.tv(ctx, title, 15, Ui.MAIN, true), Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 8));
        TextView b = Ui.tv(ctx, body, 13, Ui.SUB, false);
        b.setLineSpacing(Ui.dp(ctx, 4), 1f);
        card.addView(b);
        TextView btn = Ui.button(ctx, "去命令映射", Ui.BLUE, 0xFFFFFFFF, 48);
        btn.setOnClickListener(v -> onGoMap.run());
        card.addView(btn, Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 12));
        card.setLayoutParams(Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 10));
        return card;
    }

    private View actionButton(final int cmd, String title, String sub, int heightDp, float titleSp) {
        LinearLayout btn = Ui.col(ctx);
        btn.setGravity(Gravity.CENTER);
        int pad = Ui.dp(ctx, 10);
        btn.setPadding(pad, 0, pad, 0);
        btn.setBackground(Ui.pressable(ctx, Ui.CARD, Ui.BORDER, Ui.BLUE_BG, Ui.BLUE, 22));
        TextView t = Ui.tv(ctx, title, titleSp, Ui.MAIN, true);
        t.setGravity(Gravity.CENTER);
        t.setMaxLines(2);
        btn.addView(t);
        TextView s = Ui.mono(ctx, sub, 10, Ui.SUB, false);
        s.setGravity(Gravity.CENTER);
        btn.addView(s, Ui.top(ctx, Ui.lp(Ui.WRAP, Ui.WRAP), 5));
        btn.setOnTouchListener(new ButtonTouch(cmd));
        return btn;
    }

    // ---- 按下即发、按住连发 ----

    private final class ButtonTouch implements View.OnTouchListener {
        private final int cmd;

        ButtonTouch(int cmd) {
            this.cmd = cmd;
        }

        @Override
        public boolean onTouch(View v, MotionEvent event) {
            switch (event.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    v.setPressed(true);
                    final int c = cmd;
                    tx.post(() -> {
                        tx.removeCallbacks(repeatTick);
                        repeatCmd = c;
                        nextAt = SystemClock.uptimeMillis();
                        tx.post(repeatTick);
                    });
                    return true;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    v.setPressed(false);
                    final int c2 = cmd;
                    tx.post(() -> {
                        if (repeatCmd == c2) {
                            repeatCmd = -1;
                            tx.removeCallbacks(repeatTick);
                        }
                    });
                    return true;
                default:
                    return false;
            }
        }
    }

    private void repeatTick() {
        int cmd = repeatCmd;
        if (cmd < 0) {
            return;
        }
        int variant = map.variant();
        int address = map.address();
        try {
            ir.transmit(variant, address, cmd);
        } catch (Exception e) {
            repeatCmd = -1;
            final String reason = IrCore.describe(e);
            main.post(() -> Ui.toast(ctx, "发射失败：" + reason));
            return;
        }
        if (repeatCmd != cmd) {
            return;
        }
        nextAt += REPEAT_MS;
        long now = SystemClock.uptimeMillis();
        long wait = nextAt - now;
        if (wait < 0) {
            nextAt = now;
            wait = 0;
        }
        tx.postDelayed(repeatTick, wait);
    }
}
