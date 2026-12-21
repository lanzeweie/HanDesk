package com.hanhan.irscan;

import android.content.Context;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** 首页：操作提示、使用流程、当前状态。 */
public final class HomePage extends ScrollView implements Page {

    private final ScanEngine scan;
    private final MapStore map;
    private final TextView tvScan;
    private final TextView tvMap;

    public HomePage(Context ctx, ScanEngine scan, MapStore map) {
        super(ctx);
        this.scan = scan;
        this.map = map;
        setBackgroundColor(Ui.BG);
        setFillViewport(true);

        LinearLayout root = Ui.col(ctx);
        int p = Ui.dp(ctx, 16);
        root.setPadding(p, Ui.dp(ctx, 14), p, Ui.dp(ctx, 24));
        addView(root, new LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT));

        root.addView(Ui.pageTitle(ctx, "红外扫码"), Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 6));
        root.addView(Ui.tv(ctx, "NEC 38kHz 红外遥控学习 · 给丢失遥控器的设备重新配一个面板", 12, Ui.SUB, false),
                Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 14));

        // ---- 操作提示（必须写在首页） ----
        LinearLayout tips = Ui.card(ctx);
        tips.addView(Ui.tv(ctx, "操作提示", 15, Ui.MAIN, true), Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 10));
        tips.addView(paragraph(ctx, "扫码时手机顶部对准控制器接收窗，距离 1 米内，机箱侧板先打开，接收窗别被线材挡住。"));
        tips.addView(paragraph(ctx, "风扇灯效变化就是命中信号，注意有些命令是关灯/变暗，也算命中。"),
                Ui.top(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 8));
        root.addView(tips, Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 12));

        // ---- 使用流程 ----
        LinearLayout flow = Ui.card(ctx);
        flow.addView(Ui.tv(ctx, "使用流程", 15, Ui.MAIN, true), Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 10));
        addStep(ctx, flow, "地址扫码",
                "逐地址逐命令发送，盯住灯效。有反应立刻暂停，点「上一个」逐帧重发，往回调几步就能找出真正触发的那一码。");
        addStep(ctx, flow, "命令映射",
                "锁定地址后进入 16×16 命令网格，点格即发送。给有反应的命令打标签，映射可以导出成 JSON，也能再次导入。");
        addStep(ctx, flow, "遥控面板", "按标签自动生成按钮。点按发一次，长按连发。");
        root.addView(flow, Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 12));

        // ---- 当前状态 ----
        LinearLayout state = Ui.card(ctx);
        state.addView(Ui.tv(ctx, "当前状态", 15, Ui.MAIN, true), Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 10));
        tvScan = Ui.tv(ctx, "", 13, Ui.MAIN, false);
        tvScan.setLineSpacing(Ui.dp(ctx, 3), 1f);
        tvMap = Ui.tv(ctx, "", 13, Ui.MAIN, false);
        tvMap.setLineSpacing(Ui.dp(ctx, 3), 1f);
        state.addView(tvScan, Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 6));
        state.addView(tvMap, Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 8));
        state.addView(Ui.tv(ctx, "扫码进度每发出一帧就写盘，杀掉 App 重开可以接着扫。", 11, Ui.SUB, false));
        root.addView(state, Ui.lp(Ui.MATCH, Ui.WRAP));
    }

    private TextView paragraph(Context ctx, String text) {
        TextView v = Ui.tv(ctx, text, 14, Ui.MAIN, false);
        v.setLineSpacing(Ui.dp(ctx, 4), 1f);
        return v;
    }

    private void addStep(Context ctx, LinearLayout parent, String title, String body) {
        TextView t = Ui.tv(ctx, title, 14, Ui.BLUE, true);
        TextView b = Ui.tv(ctx, body, 12, Ui.SUB, false);
        b.setLineSpacing(Ui.dp(ctx, 3), 1f);
        LinearLayout block = Ui.col(ctx);
        block.addView(t, Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 4));
        block.addView(b);
        parent.addView(block, Ui.bottom(ctx, Ui.lp(Ui.MATCH, Ui.WRAP), 10));
    }

    private static String variantName(int variant) {
        return variant == IrCore.VARIANT_EXT16 ? "NEC 扩展" : "标准 NEC";
    }

    @Override
    public void onShown() {
        Context ctx = getContext();
        String err = scan.error();
        int last = scan.lastSent();
        if (err != null) {
            tvScan.setText("扫描：" + variantName(scan.variant()) + " · 发射失败：" + err);
        } else if (last < 0) {
            tvScan.setText("扫描：" + variantName(scan.variant()) + " · 尚未开始");
        } else {
            int addr = ScanEngine.addressAt(last >> 8);
            int cmd = last & 0xFF;
            tvScan.setText("扫描：" + variantName(scan.variant()) + " · 已发到 " + Ui.hex2(addr) + " / " + Ui.hex2(cmd)
                    + "（第 " + ((last >> 8) + 1) + " / 256 个地址）");
        }
        if (map.isLocked()) {
            tvMap.setText("映射：" + Ui.addrText(map.variant(), map.address()) + " · "
                    + variantName(map.variant()) + " · 已标注 " + map.count() + " 个命令");
        } else {
            tvMap.setText("映射：还没有锁定地址");
        }
    }

    @Override
    public void onHidden() {
    }
}
