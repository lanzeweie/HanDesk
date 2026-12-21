package com.hanhan.irscan;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;

/**
 * 地址扫码状态机。所有状态修改都在发射线程上串行执行，界面只读 volatile 快照：
 * sending 是正在发射的位置，lastSent 是最后完整发出的位置；界面显示 sending 优先，
 * 因此大字显示的码始终与实际发出的帧一致。
 *
 * 位置 pos ∈ [0, 65536)：地址序号 = pos >> 8，命令 = pos & 0xFF。
 */
public final class ScanEngine {

    public static final int TOTAL = 256 * 256;
    public static final int GAP_MIN = 30;
    public static final int GAP_MAX = 200;
    public static final int GAP_DEFAULT = 60;

    /** 优先地址：LED 控制器地址集中在 0x00 附近，先扫这些能把命中时间压到几分钟。 */
    private static final int[] PRIORITY = {0x00, 0xFF, 0xA0, 0x10, 0x20, 0x40, 0x80, 0x01, 0x02, 0x04};
    private static final int[] ORDER = buildOrder();

    public interface Listener {
        void onScanChanged();
    }

    private final IrCore ir;
    private final SharedPreferences prefs;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private Listener listener;

    private final Runnable uiNotify = () -> {
        if (listener != null) {
            listener.onScanChanged();
        }
    };

    private volatile int variant;
    private volatile int gapMs;
    private volatile int lastSent = -1;
    private volatile int sending = -1;
    private volatile boolean running;
    private volatile String error;

    private final Runnable tick = this::tick;

    public ScanEngine(IrCore ir, Context ctx) {
        this.ir = ir;
        prefs = ctx.getApplicationContext().getSharedPreferences(MapStore.PREFS, Context.MODE_PRIVATE);
        variant = prefs.getInt("variant", IrCore.VARIANT_STANDARD);
        gapMs = clampGap(prefs.getInt("gap_ms", GAP_DEFAULT));
        lastSent = loadPos(variant);
    }

    public static int addressAt(int addrIndex) {
        return ORDER[addrIndex & 0xFF];
    }

    public static int clampGap(int ms) {
        return Math.max(GAP_MIN, Math.min(GAP_MAX, ms));
    }

    public void setListener(Listener listener) {
        this.listener = listener;
    }

    public int variant() {
        return variant;
    }

    public int gapMs() {
        return gapMs;
    }

    /** 最后完整发出的位置；-1 表示还没发过。 */
    public int lastSent() {
        return lastSent;
    }

    /** 正在发射的位置；-1 表示当前不在发射。 */
    public int sending() {
        return sending;
    }

    public boolean isRunning() {
        return running;
    }

    public String error() {
        return error;
    }

    /** 界面应该显示的码的位置：正在发的优先，其次最后发出的，都没有则指向第一帧。 */
    public int shownPos() {
        int s = sending;
        if (s >= 0) {
            return s;
        }
        int l = lastSent;
        return l >= 0 ? l : 0;
    }

    // ---- 控制（全部排到发射线程） ----

    public void resume() {
        ir.post(() -> {
            if (running) {
                return;
            }
            error = null;
            if (lastSent >= TOTAL - 1) {
                lastSent = -1;
                prefs.edit().putInt(posKey(variant), -1).apply();
            }
            running = true;
            ir.remove(tick);
            notifyUi();
            tick();
        });
    }

    public void pause() {
        ir.post(() -> {
            running = false;
            ir.remove(tick);
            notifyUi();
        });
    }

    /** 回退/前进一帧并重发；delta = -1 是上一个，+1 是下一个。会停掉连续扫描。 */
    public void step(int delta) {
        ir.post(() -> {
            running = false;
            ir.remove(tick);
            int base = lastSent < 0 ? 0 : lastSent + delta;
            sendSingle(Math.max(0, Math.min(TOTAL - 1, base)));
        });
    }

    /** 跳到某个 8 位地址的命令 0x00 并重发。 */
    public void jumpToAddress(int addr8) {
        final int addr = addr8 & 0xFF;
        ir.post(() -> {
            running = false;
            ir.remove(tick);
            int idx = 0;
            while (ORDER[idx] != addr) {
                idx++;
            }
            sendSingle(idx * 256);
        });
    }

    public void setVariant(int newVariant) {
        final int v = newVariant == IrCore.VARIANT_EXT16 ? IrCore.VARIANT_EXT16 : IrCore.VARIANT_STANDARD;
        ir.post(() -> {
            if (variant == v) {
                return;
            }
            running = false;
            ir.remove(tick);
            sending = -1;
            error = null;
            variant = v;
            lastSent = loadPos(v);
            prefs.edit().putInt("variant", v).apply();
            notifyUi();
        });
    }

    public void setGap(int ms) {
        final int g = clampGap(ms);
        ir.post(() -> {
            gapMs = g;
            prefs.edit().putInt("gap_ms", g).apply();
            notifyUi();
        });
    }

    // ---- 发射线程内部 ----

    private void tick() {
        if (!running) {
            return;
        }
        final int v = variant;
        int pos = lastSent + 1;
        if (pos >= TOTAL) {
            running = false;
            notifyUi();
            return;
        }
        sending = pos;
        notifyUi();
        try {
            ir.transmit(v, addressAt(pos >> 8), pos & 0xFF);
        } catch (Exception e) {
            sending = -1;
            running = false;
            error = IrCore.describe(e);
            notifyUi();
            return;
        }
        sending = -1;
        lastSent = pos;
        prefs.edit().putInt(posKey(v), pos).apply();
        notifyUi();
        if (pos + 1 >= TOTAL) {
            running = false;
            notifyUi();
            return;
        }
        if (running) {
            ir.postDelayed(tick, gapMs);
        }
    }

    private void sendSingle(int pos) {
        final int v = variant;
        error = null;
        sending = pos;
        notifyUi();
        try {
            ir.transmit(v, addressAt(pos >> 8), pos & 0xFF);
        } catch (Exception e) {
            sending = -1;
            error = IrCore.describe(e);
            notifyUi();
            return;
        }
        sending = -1;
        lastSent = pos;
        prefs.edit().putInt(posKey(v), pos).apply();
        notifyUi();
    }

    private void notifyUi() {
        ui.removeCallbacks(uiNotify);
        ui.post(uiNotify);
    }

    private int loadPos(int v) {
        int saved = prefs.getInt(posKey(v), -1);
        return saved < 0 || saved >= TOTAL ? -1 : saved;
    }

    private static String posKey(int variant) {
        return variant == IrCore.VARIANT_EXT16 ? "pos_ext16" : "pos_standard";
    }

    private static int[] buildOrder() {
        boolean[] used = new boolean[256];
        int[] order = new int[256];
        int n = 0;
        for (int a : PRIORITY) {
            if (!used[a]) {
                used[a] = true;
                order[n++] = a;
            }
        }
        for (int a = 0; a < 256; a++) {
            if (!used[a]) {
                used[a] = true;
                order[n++] = a;
            }
        }
        return order;
    }
}
