package com.hanhan.irscan;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.text.InputFilter;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.GridLayout;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.Map;

/** 命令映射页：锁定地址的 16×16 命令网格，点格发送，底部打标签，JSON 导出/导入。 */
public final class MapPage extends LinearLayout implements Page {

    public static final int REQ_EXPORT = 301;
    public static final int REQ_IMPORT = 302;

    private final Activity activity;
    private final MapStore map;
    private final IrCore ir;

    private final TextView tvAddrLine;
    private final TextView tvCount;
    private final TextView btnImport;
    private final TextView btnExport;
    private final FrameLayout area;
    private final HorizontalScrollView hsv;
    private final GridLayout grid;
    private final LinearLayout emptyCard;
    private final LinearLayout editCard;
    private final TextView tvSel;
    private final TextView[] chips = new TextView[Label.values().length];
    private final LinearLayout noteRow;
    private final EditText noteEdit;

    private final TextView[] cells = new TextView[256];
    private int gridVariant = -1;
    private int gridAddress = -1;
    private int selectedCmd = -1;

    public MapPage(Activity activity, MapStore map, IrCore ir) {
        super(activity);
        this.activity = activity;
        this.map = map;
        this.ir = ir;
        setOrientation(VERTICAL);
        setBackgroundColor(Ui.BG);
        int p = Ui.dp(activity, 16);
        setPadding(p, Ui.dp(activity, 14), p, Ui.dp(activity, 14));

        // ---- 顶部信息 + 导入导出 ----
        LinearLayout header = Ui.card(activity);
        LinearLayout headerRow = Ui.row(activity);
        LinearLayout info = Ui.col(activity);
        tvAddrLine = Ui.tv(activity, "未锁定地址", 18, Ui.MAIN, true);
        tvCount = Ui.tv(activity, "", 11, Ui.SUB, false);
        info.addView(tvAddrLine);
        info.addView(tvCount, Ui.top(activity, Ui.lp(Ui.MATCH, Ui.WRAP), 5));
        headerRow.addView(info, Ui.lp(0, Ui.WRAP, 1));
        btnImport = Ui.outlineButton(activity, "导入", 40);
        btnImport.setTextSize(13);
        btnImport.setPadding(Ui.dp(activity, 12), 0, Ui.dp(activity, 12), 0);
        btnExport = Ui.outlineButton(activity, "导出", 40);
        btnExport.setTextSize(13);
        btnExport.setPadding(Ui.dp(activity, 12), 0, Ui.dp(activity, 12), 0);
        btnImport.setOnClickListener(v -> startImport());
        btnExport.setOnClickListener(v -> startExport());
        headerRow.addView(btnImport, Ui.left(activity, Ui.lp(Ui.WRAP, Ui.WRAP), 8));
        headerRow.addView(btnExport, Ui.left(activity, Ui.lp(Ui.WRAP, Ui.WRAP), 8));
        header.addView(headerRow, Ui.lp(Ui.MATCH, Ui.WRAP));
        addView(header, Ui.lp(Ui.MATCH, Ui.WRAP));

        // ---- 网格 / 空状态 ----
        area = new FrameLayout(activity);
        addView(area, Ui.top(activity, Ui.lp(Ui.MATCH, 0, 1), 12));

        hsv = new HorizontalScrollView(activity);
        GradientDrawable box = Ui.stroke(activity, Ui.CARD, Ui.BORDER, 22);
        hsv.setBackground(box);
        hsv.setClipToOutline(true);
        ScrollView vsv = new ScrollView(activity);
        grid = new GridLayout(activity);
        grid.setColumnCount(16);
        int gp = Ui.dp(activity, 6);
        grid.setPadding(gp, gp, gp, gp);
        vsv.addView(grid, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        hsv.addView(vsv, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.MATCH_PARENT));
        area.addView(hsv, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        emptyCard = Ui.card(activity);
        emptyCard.addView(Ui.tv(activity, "还没有锁定地址", 15, Ui.MAIN, true), Ui.bottom(activity, Ui.lp(Ui.MATCH, Ui.WRAP), 8));
        TextView emptyBody = Ui.tv(activity,
                "在「扫码」页找到有反应的地址后，点「锁定此地址，去命令映射」，这里会出现 16×16 的命令网格。\n\n也可以点右上角「导入」，读取之前导出的映射 JSON。",
                13, Ui.SUB, false);
        emptyBody.setLineSpacing(Ui.dp(activity, 4), 1f);
        emptyCard.addView(emptyBody);
        FrameLayout.LayoutParams emptyLp = new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        emptyLp.gravity = Gravity.TOP;
        area.addView(emptyCard, emptyLp);

        // ---- 底部编辑面板 ----
        editCard = Ui.card(activity);
        tvSel = Ui.tv(activity, "点任意格发送命令，再选标签", 14, Ui.MAIN, true);
        editCard.addView(tvSel, Ui.bottom(activity, Ui.lp(Ui.MATCH, Ui.WRAP), 10));
        FlowLayout flow = new FlowLayout(activity, Ui.dp(activity, 8), Ui.dp(activity, 8));
        for (Label label : Label.values()) {
            TextView chip = makeChip(activity, label);
            chips[label.ordinal()] = chip;
            flow.addView(chip);
        }
        editCard.addView(flow, Ui.lp(Ui.MATCH, Ui.WRAP));

        noteRow = Ui.row(activity);
        noteEdit = new EditText(activity);
        noteEdit.setHint("颜色名，如：红");
        noteEdit.setHintTextColor(Ui.SUB);
        noteEdit.setTextColor(Ui.MAIN);
        noteEdit.setTextSize(14);
        noteEdit.setSingleLine(true);
        noteEdit.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        noteEdit.setFilters(new InputFilter[]{new InputFilter.LengthFilter(24)});
        noteEdit.setImeOptions(EditorInfo.IME_ACTION_DONE);
        noteEdit.setBackground(Ui.fill(activity, Ui.GREY_BG, 14));
        noteEdit.setPadding(Ui.dp(activity, 12), 0, Ui.dp(activity, 12), 0);
        noteEdit.setOnEditorActionListener((v, actionId, event) -> {
            saveNote();
            return true;
        });
        TextView btnSaveNote = Ui.button(activity, "保存", Ui.BLUE, 0xFFFFFFFF, 44);
        btnSaveNote.setTextSize(13);
        btnSaveNote.setOnClickListener(v -> saveNote());
        noteRow.addView(noteEdit, Ui.right(activity, Ui.lp(0, Ui.dp(activity, 44), 1), 8));
        noteRow.addView(btnSaveNote, Ui.lp(Ui.WRAP, Ui.dp(activity, 44)));
        editCard.addView(noteRow, Ui.top(activity, Ui.lp(Ui.MATCH, Ui.WRAP), 10));
        addView(editCard, Ui.top(activity, Ui.lp(Ui.MATCH, Ui.WRAP), 12));

        onShown();
    }

    private TextView makeChip(Context ctx, Label label) {
        TextView chip = Ui.tv(ctx, label.title, 13, Ui.MAIN, false);
        chip.setGravity(Gravity.CENTER);
        chip.setMinHeight(Ui.dp(ctx, 36));
        chip.setPadding(Ui.dp(ctx, 12), 0, Ui.dp(ctx, 12), 0);
        chip.setClickable(true);
        chip.setOnClickListener(v -> onLabelClick(label));
        return chip;
    }

    // ---- 数据刷新 ----

    @Override
    public void onShown() {
        refreshHeader();
        boolean locked = map.isLocked();
        editCard.setVisibility(locked ? VISIBLE : GONE);
        hsv.setVisibility(locked ? VISIBLE : GONE);
        emptyCard.setVisibility(locked ? GONE : VISIBLE);
        if (!locked) {
            return;
        }
        if (gridVariant != map.variant() || gridAddress != map.address()) {
            buildGrid();
            gridVariant = map.variant();
            gridAddress = map.address();
            selectedCmd = -1;
        }
        refreshAllCells();
        renderEditor();
    }

    @Override
    public void onHidden() {
    }

    private void refreshHeader() {
        if (map.isLocked()) {
            tvAddrLine.setText("地址 " + Ui.addrText(map.variant(), map.address()));
            tvAddrLine.setTextColor(Ui.MAIN);
            tvCount.setText((map.variant() == IrCore.VARIANT_EXT16 ? "NEC 扩展" : "标准 NEC") + " · 已标注 " + map.count() + " 个命令");
            btnExport.setEnabled(true);
            btnExport.setAlpha(1f);
            btnExport.setClickable(true);
        } else {
            tvAddrLine.setText("未锁定地址");
            tvAddrLine.setTextColor(Ui.SUB);
            tvCount.setText("从扫码页锁定地址，或导入映射 JSON");
            btnExport.setEnabled(false);
            btnExport.setAlpha(0.4f);
            btnExport.setClickable(false);
        }
    }

    private void buildGrid() {
        grid.removeAllViews();
        Context ctx = getContext();
        int cell = Ui.dp(ctx, 40);
        int m = Ui.dp(ctx, 2);
        for (int cmd = 0; cmd < 256; cmd++) {
            final int c = cmd;
            TextView v = Ui.mono(ctx, String.format(Locale.ROOT, "%02X", cmd), 12, Ui.SUB, false);
            v.setGravity(Gravity.CENTER);
            v.setClickable(true);
            v.setOnClickListener(view -> onCellClick(c));
            GridLayout.LayoutParams lp = new GridLayout.LayoutParams();
            lp.width = cell;
            lp.height = cell;
            lp.setMargins(m, m, m, m);
            grid.addView(v, lp);
            cells[cmd] = v;
        }
    }

    private void refreshAllCells() {
        for (int cmd = 0; cmd < 256; cmd++) {
            refreshCell(cmd);
        }
    }

    private void refreshCell(int cmd) {
        TextView v = cells[cmd];
        if (v == null) {
            return;
        }
        Context ctx = getContext();
        MapStore.Entry e = map.get(cmd);
        boolean sel = cmd == selectedCmd;
        int fill;
        int text;
        int stroke;
        if (e == null) {
            fill = Ui.CARD;
            stroke = sel ? Ui.BLUE : Ui.BORDER;
            text = Ui.SUB;
        } else {
            int[] colors = labelColors(e.label);
            fill = colors[0];
            text = colors[1];
            stroke = sel ? Ui.BLUE : fill;
        }
        GradientDrawable bg = Ui.stroke(ctx, fill, stroke, 10);
        if (sel) {
            bg.setStroke(Ui.dp(ctx, 2), Ui.BLUE);
        }
        v.setBackground(bg);
        v.setTextColor(text);
        v.setTypeface(Typeface.MONOSPACE, e != null ? Typeface.BOLD : Typeface.NORMAL);
        v.setAlpha(e != null && e.label == Label.NONE ? 0.55f : 1f);
    }

    private static int[] labelColors(Label label) {
        switch (label) {
            case POWER:
                return new int[]{Ui.BLUE_BG, Ui.BLUE};
            case AUTO:
                return new int[]{Ui.GREEN_BG, Ui.GREEN};
            case M_PLUS:
            case M_MINUS:
            case S_PLUS:
            case S_MINUS:
            case BRI_PLUS:
            case BRI_MINUS:
            case COLOR:
                return new int[]{Ui.ORANGE_BG, Ui.ORANGE};
            default:
                return new int[]{Ui.GREY_BG, Ui.SUB};
        }
    }

    private String labelText(MapStore.Entry e) {
        String base = e.label.title;
        if (e.label == Label.COLOR && !e.note.isEmpty()) {
            return base + " · " + e.note;
        }
        return base;
    }

    private void renderEditor() {
        Context ctx = getContext();
        MapStore.Entry e = selectedCmd >= 0 ? map.get(selectedCmd) : null;
        if (selectedCmd < 0) {
            tvSel.setText("点任意格发送命令，再选标签");
        } else {
            tvSel.setText("命令 " + Ui.hex2(selectedCmd) + " · " + (e == null ? "未标注" : labelText(e)));
        }
        for (Label label : Label.values()) {
            TextView chip = chips[label.ordinal()];
            boolean on = e != null && e.label == label;
            if (on) {
                GradientDrawable d = Ui.fill(ctx, Ui.BLUE_BG, 18);
                d.setStroke(Ui.dp(ctx, 1), Ui.BLUE);
                chip.setBackground(d);
                chip.setTextColor(Ui.BLUE);
            } else {
                chip.setBackground(Ui.pressable(ctx, Ui.CARD, Ui.BORDER, Ui.GREY_BG, Ui.BORDER, 18));
                chip.setTextColor(Ui.MAIN);
            }
        }
        boolean color = e != null && e.label == Label.COLOR;
        noteRow.setVisibility(color ? VISIBLE : GONE);
        if (!color && noteEdit.hasFocus()) {
            noteEdit.clearFocus();
        }
        if (color && !noteEdit.hasFocus()) {
            String want = e.note;
            if (!want.contentEquals(noteEdit.getText())) {
                noteEdit.setText(want);
            }
        }
    }

    // ---- 交互 ----

    private void onCellClick(int cmd) {
        if (!map.isLocked()) {
            return;
        }
        int prev = selectedCmd;
        selectedCmd = cmd;
        if (prev >= 0 && prev != cmd) {
            refreshCell(prev);
        }
        refreshCell(cmd);
        renderEditor();
        sendCmd(cmd);
    }

    private void onLabelClick(Label label) {
        if (selectedCmd < 0) {
            return;
        }
        MapStore.Entry cur = map.get(selectedCmd);
        if (cur != null && cur.label == label) {
            map.set(selectedCmd, null, "");
        } else {
            String note = label == Label.COLOR && cur != null && cur.label == Label.COLOR ? cur.note : "";
            map.set(selectedCmd, label, note);
        }
        refreshCell(selectedCmd);
        renderEditor();
        refreshHeader();
    }

    private void saveNote() {
        if (selectedCmd < 0) {
            return;
        }
        MapStore.Entry e = map.get(selectedCmd);
        if (e == null || e.label != Label.COLOR) {
            return;
        }
        map.set(selectedCmd, Label.COLOR, noteEdit.getText().toString());
        noteEdit.clearFocus();
        Ui.hideKeyboard(noteEdit);
        refreshCell(selectedCmd);
        renderEditor();
        refreshHeader();
    }

    private void sendCmd(int cmd) {
        final int variant = map.variant();
        final int address = map.address();
        ir.send(variant, address, cmd, reason -> Ui.toast(getContext(), "发射失败：" + reason));
    }

    // ---- JSON 文件导出 / 导入 ----

    private void startExport() {
        if (!map.isLocked()) {
            return;
        }
        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("application/json");
        String name = "ir-map-" + (map.variant() == IrCore.VARIANT_EXT16 ? "ext16" : "standard")
                + "-" + String.format(Locale.ROOT, "%02X", map.address()) + ".json";
        intent.putExtra(Intent.EXTRA_TITLE, name);
        activity.startActivityForResult(intent, REQ_EXPORT);
    }

    private void startImport() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("*/*");
        activity.startActivityForResult(intent, REQ_IMPORT);
    }

    public void handleActivityResult(int requestCode, int resultCode, Intent data) {
        if (resultCode != Activity.RESULT_OK || data == null || data.getData() == null) {
            return;
        }
        Uri uri = data.getData();
        if (requestCode == REQ_EXPORT) {
            exportTo(uri);
        } else if (requestCode == REQ_IMPORT) {
            importFrom(uri);
        }
    }

    private void exportTo(Uri uri) {
        try (OutputStream os = activity.getContentResolver().openOutputStream(uri)) {
            if (os == null) {
                throw new IOException("无法打开输出文件");
            }
            os.write(map.toJson().getBytes(StandardCharsets.UTF_8));
            os.flush();
            Ui.toast(getContext(), "已导出 " + map.count() + " 个命令映射");
        } catch (Exception e) {
            Ui.toast(getContext(), "导出失败：" + e.getMessage());
        }
    }

    private void importFrom(Uri uri) {
        try (InputStream is = activity.getContentResolver().openInputStream(uri)) {
            if (is == null) {
                throw new IOException("无法读取文件");
            }
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            int n;
            int total = 0;
            while ((n = is.read(buf)) > 0) {
                total += n;
                if (total > 1_000_000) {
                    throw new IOException("文件太大，不像是映射文件");
                }
                bos.write(buf, 0, n);
            }
            map.importJson(new String(bos.toByteArray(), StandardCharsets.UTF_8));
            selectedCmd = -1;
            onShown();
            Ui.toast(getContext(), "已导入 " + map.count() + " 个命令映射");
        } catch (Exception e) {
            String msg = e.getMessage();
            Ui.toast(getContext(), "导入失败：" + (msg == null ? e.getClass().getSimpleName() : msg));
        }
    }

    /** 自动换行的标签容器，子控件按自身宽度从左到右排列。 */
    private static final class FlowLayout extends ViewGroup {
        private final int hGap;
        private final int vGap;

        FlowLayout(Context ctx, int hGap, int vGap) {
            super(ctx);
            this.hGap = hGap;
            this.vGap = vGap;
        }

        @Override
        protected void onMeasure(int widthMeasureSpec, int heightMeasureSpec) {
            int width = MeasureSpec.getSize(widthMeasureSpec);
            int used = 0;
            int lineHeight = 0;
            int totalHeight = 0;
            int count = getChildCount();
            for (int i = 0; i < count; i++) {
                View child = getChildAt(i);
                if (child.getVisibility() == GONE) {
                    continue;
                }
                measureChild(child, widthMeasureSpec, heightMeasureSpec);
                int cw = child.getMeasuredWidth();
                int ch = child.getMeasuredHeight();
                if (used > 0 && used + hGap + cw > width) {
                    totalHeight += lineHeight + vGap;
                    used = 0;
                    lineHeight = 0;
                }
                used += (used > 0 ? hGap : 0) + cw;
                lineHeight = Math.max(lineHeight, ch);
            }
            totalHeight += lineHeight;
            setMeasuredDimension(width, totalHeight);
        }

        @Override
        protected void onLayout(boolean changed, int l, int t, int r, int b) {
            int width = r - l;
            int x = 0;
            int y = 0;
            int lineHeight = 0;
            int count = getChildCount();
            for (int i = 0; i < count; i++) {
                View child = getChildAt(i);
                if (child.getVisibility() == GONE) {
                    continue;
                }
                int cw = child.getMeasuredWidth();
                int ch = child.getMeasuredHeight();
                if (x > 0 && x + hGap + cw > width) {
                    x = 0;
                    y += lineHeight + vGap;
                    lineHeight = 0;
                }
                if (x > 0) {
                    x += hGap;
                }
                child.layout(x, y, x + cw, y + ch);
                x += cw;
                lineHeight = Math.max(lineHeight, ch);
            }
        }
    }
}
