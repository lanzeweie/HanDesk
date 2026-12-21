package com.hanhan.irscan;

/** 命令标签。key 写进映射 JSON，改了会破坏已导出的文件。 */
public enum Label {
    POWER("power", "开关"),
    AUTO("auto", "AUTO"),
    M_PLUS("m_plus", "M+"),
    M_MINUS("m_minus", "M-"),
    S_PLUS("s_plus", "S+"),
    S_MINUS("s_minus", "S-"),
    BRI_PLUS("bright_plus", "亮度+"),
    BRI_MINUS("bright_minus", "亮度-"),
    COLOR("color", "颜色"),
    NONE("none", "无反应"),
    OTHER("other", "其他");

    public final String key;
    public final String title;

    Label(String key, String title) {
        this.key = key;
        this.title = title;
    }

    public static Label byKey(String key) {
        for (Label label : values()) {
            if (label.key.equals(key)) {
                return label;
            }
        }
        return null;
    }
}
