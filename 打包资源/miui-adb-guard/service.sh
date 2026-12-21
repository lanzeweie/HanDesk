#!/system/bin/sh
# Magisk late_start service. Runs as root after boot.
# Keeps MIUI's adb switches forced on and pins adbd to TCP 5555.

MODDIR=${0%/*}
XML_FILE=/data/data/com.miui.securitycenter/shared_prefs/remote_provider_preferences.xml
PORT=5555

until [ "$(getprop sys.boot_completed)" = "1" ]; do sleep 5; done

prop_set() {
    [ "$(getprop "$1")" = "$2" ] && return 0
    setprop "$1" "$2" 2>/dev/null
    [ "$(getprop "$1")" = "$2" ] && return 0
    resetprop "$1" "$2" 2>/dev/null
    [ "$(getprop "$1")" = "$2" ] && return 0
    /product/bin/resetprop "$1" "$2" 2>/dev/null
}

xml_set_bool() {
    [ -f "$XML_FILE" ] || return 0
    grep -q "name=\"$1\" value=\"$2\"" "$XML_FILE" && return 0
    TMP="$XML_FILE.guard.tmp"
    if grep -q "name=\"$1\"" "$XML_FILE"; then
        sed "/name=\"$1\"/s/value=\"[a-z]*\"/value=\"$2\"/" "$XML_FILE" > "$TMP"
    else
        sed "s#</map>#    <boolean name=\"$1\" value=\"$2\" />\n</map>#" "$XML_FILE" > "$TMP"
    fi
    [ -s "$TMP" ] && cat "$TMP" > "$XML_FILE"
    rm -f "$TMP"
}

apply_props() {
    prop_set persist.security.adbinput 1
    prop_set persist.security.adbinstall 1
    prop_set persist.fastboot.enable 1
    case "$(settings get global adb_enabled 2>/dev/null)" in
        0) settings put global adb_enabled 1 ;;
    esac
}

apply_xml() {
    xml_set_bool security_adb_install_enable true
    xml_set_bool permcenter_install_intercept_enabled false
}

# Pause file: the toggle app creates it when you switch something off by hand,
# so the guard stops fighting you until you switch it back on.
PAUSE_FILE="$MODDIR/paused"

if [ ! -f "$PAUSE_FILE" ]; then
    apply_props
    apply_xml
fi

# Pin the port once; only touch adbd when the value is actually wrong.
if [ "$(getprop persist.adb.tcp.port)" != "$PORT" ]; then
    prop_set persist.adb.tcp.port "$PORT"
    setprop ctl.restart adbd
fi

# Guard loop. Props every 20s, CMS config every 5 min.
i=0
while true; do
    sleep 20
    if [ -f "$PAUSE_FILE" ]; then
        i=0
        continue
    fi
    apply_props
    i=$((i + 1))
    if [ $((i % 15)) -eq 0 ]; then
        apply_xml
    fi
done