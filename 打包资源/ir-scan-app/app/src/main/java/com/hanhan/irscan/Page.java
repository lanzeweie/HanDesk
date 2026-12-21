package com.hanhan.irscan;

/** 四个页面共用的生命周期钩子，由 MainActivity 在切页时调用。 */
public interface Page {
    void onShown();

    void onHidden();
}
