package com.hanhan.irscan;

import android.content.Context;
import android.hardware.ConsumerIrManager;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;

import java.util.function.Consumer;

/** 唯一发射通道：所有 NEC 帧都在同一个后台线程上串行发出。 */
public final class IrCore {

    public static final int CARRIER_KHZ = 38;
    public static final int VARIANT_STANDARD = 0;
    public static final int VARIANT_EXT16 = 1;

    private final ConsumerIrManager cim;
    private final HandlerThread thread;
    private final Handler tx;
    private final Handler main = new Handler(Looper.getMainLooper());

    public IrCore(Context ctx) {
        cim = (ConsumerIrManager) ctx.getApplicationContext().getSystemService(Context.CONSUMER_IR_SERVICE);
        thread = new HandlerThread("ir-tx");
        thread.start();
        tx = new Handler(thread.getLooper());
    }

    public static boolean hasEmitter(Context ctx) {
        ConsumerIrManager manager = (ConsumerIrManager) ctx.getApplicationContext()
                .getSystemService(Context.CONSUMER_IR_SERVICE);
        return manager != null && manager.hasIrEmitter();
    }

    /** 同步发送一帧；只能在发射线程上调用，失败时抛给调用方。 */
    public void transmit(int variant, int address, int command) {
        cim.transmit(CARRIER_KHZ, NecEncoder.encode(variant == VARIANT_EXT16, address, command));
    }

    public Handler handler() {
        return tx;
    }

    public void post(Runnable r) {
        tx.post(r);
    }

    public void postDelayed(Runnable r, long delayMs) {
        tx.postDelayed(r, delayMs);
    }

    public void remove(Runnable r) {
        tx.removeCallbacks(r);
    }

    /** 投递一次单发；失败时在调用线程上报中文原因。 */
    public void send(int variant, int address, int command, Consumer<String> onError) {
        tx.post(() -> {
            try {
                transmit(variant, address, command);
            } catch (Exception e) {
                String reason = describe(e);
                main.post(() -> onError.accept(reason));
            }
        });
    }

    public static String describe(Exception e) {
        if (e instanceof SecurityException) {
            return "没有红外发射权限";
        }
        if (e instanceof IllegalArgumentException) {
            return "设备不接受这组红外时序";
        }
        String msg = e.getMessage();
        return e.getClass().getSimpleName() + (msg == null ? "" : ": " + msg);
    }

    public void release() {
        thread.quitSafely();
    }
}
