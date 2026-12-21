package com.hanhan.irscan;

import android.content.Context;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

/** 浅色卡片风格的公共绘制与布局工具，所有颜色与圆角只从这里取。 */
public final class Ui {

    public static final int BG = 0xFFF5F6F8;
    public static final int CARD = 0xFFFFFFFF;
    public static final int BORDER = 0xFFEAECEF;
    public static final int MAIN = 0xFF191B1F;
    public static final int SUB = 0xFF868C98;
    public static final int BLUE = 0xFF0D84FF;
    public static final int BLUE_BG = 0xFFE8F3FF;
    public static final int ORANGE = 0xFFFF6900;
    public static final int ORANGE_BG = 0xFFFFF3E6;
    public static final int GREEN = 0xFF00B578;
    public static final int GREEN_BG = 0xFFE5F7F3;
    public static final int RED = 0xFFE5484D;
    public static final int RED_BG = 0xFFFDEDED;
    public static final int GREY_BG = 0xFFF1F2F5;

    public static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT;
    public static final int WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;

    private Ui() {
    }

    public static int dp(Context c, float v) {
        return Math.round(v * c.getResources().getDisplayMetrics().density);
    }

    public static GradientDrawable fill(Context c, int color, float radiusDp) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dp(c, radiusDp));
        return d;
    }

    public static GradientDrawable stroke(Context c, int fillColor, int strokeColor, float radiusDp) {
        GradientDrawable d = fill(c, fillColor, radiusDp);
        d.setStroke(Math.max(1, dp(c, 1)), strokeColor);
        return d;
    }

    /** 普通/按下两种状态；传相同的填充色时只改描边。 */
    public static StateListDrawable pressable(Context c, int normalFill, int normalStroke,
                                             int pressedFill, int pressedStroke, float radiusDp) {
        StateListDrawable d = new StateListDrawable();
        d.addState(new int[]{android.R.attr.state_pressed}, stroke(c, pressedFill, pressedStroke, radiusDp));
        d.addState(new int[]{}, stroke(c, normalFill, normalStroke, radiusDp));
        return d;
    }

    public static TextView tv(Context c, CharSequence text, float sp, int color, boolean bold) {
        TextView v = new TextView(c);
        v.setText(text);
        v.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        v.setTextColor(color);
        v.setTypeface(bold ? Typeface.DEFAULT_BOLD : Typeface.DEFAULT);
        v.setIncludeFontPadding(false);
        return v;
    }

    public static TextView mono(Context c, CharSequence text, float sp, int color, boolean bold) {
        TextView v = tv(c, text, sp, color, bold);
        v.setTypeface(Typeface.MONOSPACE, bold ? Typeface.BOLD : Typeface.NORMAL);
        v.setFontFeatureSettings("tnum");
        return v;
    }

    public static TextView button(Context c, String text, int fill, int textColor, float heightDp) {
        TextView v = tv(c, text, 15, textColor, true);
        v.setGravity(Gravity.CENTER);
        v.setMinHeight(dp(c, heightDp));
        v.setPadding(dp(c, 16), 0, dp(c, 16), 0);
        int pressed = darken(fill, 0.12f);
        v.setBackground(pressable(c, fill, fill, pressed, pressed, 16));
        v.setClickable(true);
        return v;
    }

    /** 白底描边按钮：次要操作。 */
    public static TextView outlineButton(Context c, String text, float heightDp) {
        TextView v = tv(c, text, 15, MAIN, true);
        v.setGravity(Gravity.CENTER);
        v.setMinHeight(dp(c, heightDp));
        v.setPadding(dp(c, 14), 0, dp(c, 14), 0);
        v.setBackground(pressable(c, CARD, BORDER, BLUE_BG, BLUE, 16));
        v.setClickable(true);
        return v;
    }

    private static int darken(int color, float factor) {
        int r = Math.round(((color >> 16) & 0xFF) * (1 - factor));
        int g = Math.round(((color >> 8) & 0xFF) * (1 - factor));
        int b = Math.round((color & 0xFF) * (1 - factor));
        return 0xFF000000 | (r << 16) | (g << 8) | b;
    }

    public static LinearLayout row(Context c) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(LinearLayout.HORIZONTAL);
        l.setGravity(Gravity.CENTER_VERTICAL);
        return l;
    }

    public static LinearLayout col(Context c) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }

    public static LinearLayout card(Context c) {
        LinearLayout l = col(c);
        l.setBackground(stroke(c, CARD, BORDER, 22));
        int p = dp(c, 14);
        l.setPadding(p, p, p, p);
        return l;
    }

    public static LinearLayout.LayoutParams lp(int w, int h) {
        return new LinearLayout.LayoutParams(w, h);
    }

    public static LinearLayout.LayoutParams lp(int w, int h, float weight) {
        return new LinearLayout.LayoutParams(w, h, weight);
    }

    public static LinearLayout.LayoutParams top(Context c, LinearLayout.LayoutParams p, float topDp) {
        p.topMargin = dp(c, topDp);
        return p;
    }

    public static LinearLayout.LayoutParams bottom(Context c, LinearLayout.LayoutParams p, float bottomDp) {
        p.bottomMargin = dp(c, bottomDp);
        return p;
    }

    public static LinearLayout.LayoutParams right(Context c, LinearLayout.LayoutParams p, float rightDp) {
        p.rightMargin = dp(c, rightDp);
        return p;
    }

    public static LinearLayout.LayoutParams left(Context c, LinearLayout.LayoutParams p, float leftDp) {
        p.leftMargin = dp(c, leftDp);
        return p;
    }

    /** 页面标题。 */
    public static TextView pageTitle(Context c, String text) {
        return tv(c, text, 22, MAIN, true);
    }

    public static void toast(Context c, String msg) {
        Toast.makeText(c.getApplicationContext(), msg, Toast.LENGTH_SHORT).show();
    }

    public static void hideKeyboard(android.view.View v) {
        android.view.inputmethod.InputMethodManager imm = (android.view.inputmethod.InputMethodManager)
                v.getContext().getSystemService(Context.INPUT_METHOD_SERVICE);
        if (imm != null) {
            imm.hideSoftInputFromWindow(v.getWindowToken(), 0);
        }
    }

    public static String hex2(int value) {
        return String.format("0x%02X", value & 0xFF);
    }

    public static String hex4(int value) {
        return String.format("0x%04X", value & 0xFFFF);
    }

    public static String addrText(int variant, int address) {
        return variant == IrCore.VARIANT_EXT16 ? hex4(address) : hex2(address);
    }
}
