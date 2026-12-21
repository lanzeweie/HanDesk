package com.hanhan.irscan;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.Map;
import java.util.TreeMap;

/**
 * 当前锁定的映射：一个协议变体 + 一个地址下的命令标签。
 * 每次改动都写入 SharedPreferences，导出/导入使用同一种 JSON。
 */
public final class MapStore {

    public static final String PREFS = "irscan";
    public static final String FORMAT = "irscan.map";
    public static final int VERSION = 1;
    private static final int MAX_NOTE = 24;

    public static final class Entry {
        public final Label label;
        public final String note;

        Entry(Label label, String note) {
            this.label = label;
            this.note = note;
        }
    }

    private final SharedPreferences prefs;
    private int variant = IrCore.VARIANT_STANDARD;
    private int address;
    private boolean locked;
    private final TreeMap<Integer, Entry> entries = new TreeMap<>();

    public MapStore(Context ctx) {
        prefs = ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String saved = prefs.getString("map_json", "");
        if (!saved.isEmpty()) {
            try {
                read(saved);
            } catch (IllegalArgumentException e) {
                resetMemory();
            }
        }
    }

    public boolean isLocked() {
        return locked;
    }

    public int variant() {
        return variant;
    }

    public int address() {
        return address;
    }

    public int count() {
        return entries.size();
    }

    /** 快照，供网格和面板遍历。 */
    public Map<Integer, Entry> entries() {
        return new TreeMap<>(entries);
    }

    public Entry get(int cmd) {
        return entries.get(cmd);
    }

    /** 锁定新的地址；地址/协议变了就换一份空白映射，相同则原样保留。 */
    public void lock(int newVariant, int newAddress) {
        if (locked && variant == newVariant && address == newAddress) {
            return;
        }
        variant = newVariant;
        address = newAddress;
        locked = true;
        entries.clear();
        save();
    }

    public void set(int cmd, Label label, String note) {
        if (label == null) {
            entries.remove(cmd);
        } else {
            String clean = note == null ? "" : note.trim();
            if (clean.length() > MAX_NOTE) {
                clean = clean.substring(0, MAX_NOTE);
            }
            entries.put(cmd, new Entry(label, label == Label.COLOR ? clean : ""));
        }
        save();
    }

    public String toJson() {
        try {
            JSONObject root = new JSONObject();
            JSONArray list = new JSONArray();
            for (Map.Entry<Integer, Entry> item : entries.entrySet()) {
                Entry entry = item.getValue();
                JSONObject o = new JSONObject();
                o.put("cmd", item.getKey());
                o.put("label", entry.label.key);
                if (!entry.note.isEmpty()) {
                    o.put("note", entry.note);
                }
                list.put(o);
            }
            root.put("format", FORMAT);
            root.put("version", VERSION);
            root.put("variant", variant == IrCore.VARIANT_EXT16 ? "ext16" : "standard");
            root.put("address", address);
            root.put("entries", list);
            return root.toString(2);
        } catch (JSONException e) {
            throw new IllegalStateException("映射序列化失败", e);
        }
    }

    /** 全量校验通过后才替换内存与持久化，坏文件不会污染已有映射。 */
    public void importJson(String text) {
        read(text);
        save();
    }

    private void read(String text) {
        int newVariant;
        int newAddress;
        TreeMap<Integer, Entry> parsed = new TreeMap<>();
        try {
            JSONObject root = new JSONObject(text);
            if (!FORMAT.equals(root.optString("format"))) {
                throw new IllegalArgumentException("不是红外扫码的映射文件");
            }
            int version = root.optInt("version", -1);
            if (version != VERSION) {
                throw new IllegalArgumentException("映射文件版本不支持：" + version);
            }
            String v = root.optString("variant");
            if ("standard".equals(v)) {
                newVariant = IrCore.VARIANT_STANDARD;
            } else if ("ext16".equals(v)) {
                newVariant = IrCore.VARIANT_EXT16;
            } else {
                throw new IllegalArgumentException("协议类型不认识：" + v);
            }
            int maxAddr = newVariant == IrCore.VARIANT_EXT16 ? 0xFFFF : 0xFF;
            newAddress = root.getInt("address");
            if (newAddress < 0 || newAddress > maxAddr) {
                throw new IllegalArgumentException("地址超出范围：" + newAddress);
            }
            JSONArray list = root.getJSONArray("entries");
            for (int i = 0; i < list.length(); i++) {
                JSONObject o = list.getJSONObject(i);
                int cmd = o.getInt("cmd");
                if (cmd < 0 || cmd > 0xFF) {
                    throw new IllegalArgumentException("命令超出 0x00–0xFF：" + cmd);
                }
                Label label = Label.byKey(o.getString("label"));
                if (label == null) {
                    throw new IllegalArgumentException("未知标签：" + o.optString("label"));
                }
                String note = o.optString("note", "").trim();
                if (note.length() > MAX_NOTE) {
                    throw new IllegalArgumentException("颜色备注太长（最多 " + MAX_NOTE + " 个字）");
                }
                parsed.put(cmd, new Entry(label, label == Label.COLOR ? note : ""));
            }
        } catch (JSONException e) {
            throw new IllegalArgumentException("JSON 格式不对：" + e.getMessage());
        }
        variant = newVariant;
        address = newAddress;
        locked = true;
        entries.clear();
        entries.putAll(parsed);
    }

    private void resetMemory() {
        variant = IrCore.VARIANT_STANDARD;
        address = 0;
        locked = false;
        entries.clear();
    }

    private void save() {
        prefs.edit().putString("map_json", locked ? toJson() : "").apply();
    }
}
