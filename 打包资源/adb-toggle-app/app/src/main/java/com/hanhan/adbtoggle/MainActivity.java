package com.hanhan.adbtoggle;

import android.app.Activity;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.widget.Switch;
import android.widget.TextView;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 三个调试开关直连 MIUI 系统属性，关掉任意一项时会创建 paused 标记，
 * 让 MIUI ADB Guard 模块停止抢回；点「恢复自动守护」重新交还给守护。
 *
 * 「无线调试」开关控制的是系统 adb_wifi_enabled（TLS 模式，端口随机），
 * 底下那行展示模块固定的 5555 端口是否就绪，两个端口互不影响。
 */
public class MainActivity extends Activity {

    private static final String MODULE_DIR = "/data/adb/modules/miui_adb_guard";
    private static final String PAUSE_FILE = MODULE_DIR + "/paused";
    private static final String SU = "/system/bin/su";
    private static final Pattern IPV4 = Pattern.compile("inet (\\d{1,3}(?:\\.\\d{1,3}){3})");

    private Switch swInput;
    private Switch swInstall;
    private Switch swFastboot;
    private Switch swWifiAdb;
    private TextView tvGuard;
    private TextView tvNet;

    private boolean loading = true;
    private final Handler ui = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        swInput = findViewById(R.id.sw_adb_input);
        swInstall = findViewById(R.id.sw_adb_install);
        swFastboot = findViewById(R.id.sw_fastboot);
        swWifiAdb = findViewById(R.id.sw_wifi_adb);
        tvGuard = findViewById(R.id.tv_guard);
        tvNet = findViewById(R.id.tv_net);

        swInput.setOnCheckedChangeListener((button, checked) -> onToggle("persist.security.adbinput", checked));
        swInstall.setOnCheckedChangeListener((button, checked) -> onToggle("persist.security.adbinstall", checked));
        swFastboot.setOnCheckedChangeListener((button, checked) -> onToggle("persist.fastboot.enable", checked));
        swWifiAdb.setOnCheckedChangeListener((button, checked) -> onToggleWifiAdb(checked));

        findViewById(R.id.btn_restore).setOnClickListener(view -> restoreGuard());

        refresh();
    }

    @Override
    protected void onResume() {
        super.onResume();
        refresh();
    }

    private void onToggle(String prop, boolean enabled) {
        if (loading) {
            return;
        }
        new Thread(() -> {
            String cmd = (enabled ? "rm -f " + PAUSE_FILE : "touch " + PAUSE_FILE)
                    + "; setprop " + prop + " " + (enabled ? "1" : "0");
            su(cmd);
            ui.postDelayed(this::refresh, 250);
        }).start();
    }

    private void onToggleWifiAdb(boolean enabled) {
        if (loading) {
            return;
        }
        new Thread(() -> {
            su("settings put global adb_wifi_enabled " + (enabled ? "1" : "0"));
            ui.postDelayed(this::refresh, 600);
        }).start();
    }

    private void restoreGuard() {
        new Thread(() -> {
            su("rm -f " + PAUSE_FILE
                    + "; setprop persist.security.adbinput 1"
                    + "; setprop persist.security.adbinstall 1"
                    + "; setprop persist.fastboot.enable 1");
            ui.postDelayed(this::refresh, 250);
        }).start();
    }

    private void refresh() {
        new Thread(() -> {
            String id = su("id");
            boolean rootOk = id.contains("uid=0");
            String input = su("getprop persist.security.adbinput");
            String install = su("getprop persist.security.adbinstall");
            String fastboot = su("getprop persist.fastboot.enable");
            String wifiAdb = su("settings get global adb_wifi_enabled");
            boolean paused = su("test -f " + PAUSE_FILE + " && echo yes").contains("yes");

            String ipLine = su("ip addr show wlan0 2>/dev/null | grep 'inet '");
            Matcher matcher = IPV4.matcher(ipLine);
            String ip = matcher.find() ? matcher.group(1) : "";
            boolean portUp = su("ss -ltn 2>/dev/null | grep ':5555 '").contains("5555");

            ui.post(() -> {
                loading = true;
                swInput.setChecked("1".equals(input));
                swInstall.setChecked("1".equals(install));
                swFastboot.setChecked("1".equals(fastboot));
                swWifiAdb.setChecked("1".equals(wifiAdb));
                loading = false;

                if (!rootOk) {
                    tvGuard.setText("未获得 root 授权，请在 Magisk 里允许本应用");
                } else if (paused) {
                    tvGuard.setText("自动守护已暂停，设置不会被抢回");
                } else {
                    tvGuard.setText("自动守护中，每 20 秒检查一次");
                }

                if (ip.isEmpty()) {
                    tvNet.setText("未连接 WLAN");
                } else {
                    tvNet.setText(ip + " · 5555 " + (portUp ? "就绪" : "未监听"));
                }
            });
        }).start();
    }

    private static String su(String cmd) {
        StringBuilder output = new StringBuilder();
        try {
            ProcessBuilder builder = new ProcessBuilder(SU, "-c", cmd);
            builder.redirectErrorStream(true);
            Process p = builder.start();
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(p.getInputStream()))) {
                String line;
                while ((line = reader.readLine()) != null) {
                    output.append(line).append('\n');
                }
            }
            p.waitFor();
        } catch (Exception e) {
            return "ERR " + e.getClass().getSimpleName() + ": " + e.getMessage();
        }
        return output.toString().trim();
    }
}
