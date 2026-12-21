package com.hanhan.irscan;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/** 单 Activity 四页：首页 / 扫码 / 映射 / 面板。 */
public final class MainActivity extends Activity {

    private static final int TAB_HOME = 0;
    private static final int TAB_SCAN = 1;
    private static final int TAB_MAP = 2;
    private static final int TAB_PANEL = 3;
    private static final String[] TAB_TITLES = {"首页", "扫码", "映射", "面板"};

    private IrCore ir;
    private ScanEngine scan;
    private MapStore map;
    private MapPage mapPage;
    private PanelPage panelPage;
    private final View[] pages = new View[4];
    private final TextView[] tabViews = new TextView[4];
    private int currentTab = -1;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (!IrCore.hasEmitter(this)) {
            new AlertDialog.Builder(this)
                    .setTitle("无法使用")
                    .setMessage("这台手机没有红外发射器，不能用红外控制设备。")
                    .setCancelable(false)
                    .setPositiveButton("退出", (d, w) -> finish())
                    .show();
            return;
        }
        ir = new IrCore(this);
        scan = new ScanEngine(ir, this);
        map = new MapStore(this);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Ui.BG);

        FrameLayout content = new FrameLayout(this);
        root.addView(content, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1));

        pages[TAB_HOME] = new HomePage(this, scan, map);
        pages[TAB_SCAN] = new ScanPage(this, scan, map, () -> selectTab(TAB_MAP));
        mapPage = new MapPage(this, map, ir);
        pages[TAB_MAP] = mapPage;
        panelPage = new PanelPage(this, map, ir, () -> selectTab(TAB_MAP));
        pages[TAB_PANEL] = panelPage;
        for (View page : pages) {
            content.addView(page, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.MATCH_PARENT));
        }

        View line = new View(this);
        line.setBackgroundColor(Ui.BORDER);
        root.addView(line, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,
                Math.max(1, Ui.dp(this, 1))));

        LinearLayout nav = new LinearLayout(this);
        nav.setOrientation(LinearLayout.HORIZONTAL);
        nav.setGravity(Gravity.CENTER_VERTICAL);
        nav.setBackgroundColor(Ui.CARD);
        int navHeight = Ui.dp(this, 58);
        for (int i = 0; i < 4; i++) {
            final int index = i;
            TextView tab = Ui.tv(this, TAB_TITLES[i], 13, Ui.SUB, true);
            tab.setGravity(Gravity.CENTER);
            tab.setClickable(true);
            tab.setOnClickListener(v -> selectTab(index));
            LinearLayout.LayoutParams tp = new LinearLayout.LayoutParams(0, Ui.dp(this, 40), 1);
            tp.leftMargin = Ui.dp(this, 8);
            tp.rightMargin = Ui.dp(this, 8);
            nav.addView(tab, tp);
            tabViews[i] = tab;
        }
        root.addView(nav, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, navHeight));

        setContentView(root);
        selectTab(TAB_HOME);
    }

    private void selectTab(int tab) {
        if (pages[tab] == null || tab == currentTab) {
            return;
        }
        if (currentTab >= 0) {
            ((Page) pages[currentTab]).onHidden();
            if (currentTab == TAB_SCAN) {
                // 离开扫码页立即暂停，避免与映射/面板的发射抢同一个通道。
                scan.pause();
            }
        }
        currentTab = tab;
        for (int i = 0; i < pages.length; i++) {
            pages[i].setVisibility(i == tab ? View.VISIBLE : View.GONE);
        }
        for (int i = 0; i < tabViews.length; i++) {
            boolean on = i == tab;
            TextView tv = tabViews[i];
            tv.setTextColor(on ? Ui.BLUE : Ui.SUB);
            tv.setBackground(on ? Ui.fill(this, Ui.BLUE_BG, 20) : null);
        }
        if (tab == TAB_SCAN || tab == TAB_PANEL) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        } else {
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        }
        ((Page) pages[tab]).onShown();
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (scan != null) {
            scan.pause();
        }
        if (panelPage != null) {
            panelPage.stopRepeat();
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (mapPage != null) {
            mapPage.handleActivityResult(requestCode, resultCode, data);
        }
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        if (scan != null) {
            scan.setListener(null);
            scan.pause();
        }
        if (ir != null) {
            ir.release();
        }
    }
}
