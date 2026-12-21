package com.hanhan.irscan;

/**
 * NEC 红外帧时序（微秒，on/off 交替，38kHz 载波）。
 * 引导码 9000 on + 4500 off；逻辑 0 = 560 on + 560 off；逻辑 1 = 560 on + 1690 off；
 * 结尾 560 on；每个字节 LSB 先发，字节序：地址、地址反码、命令、命令反码。
 */
public final class NecEncoder {

    public static final int LEADER_ON = 9000;
    public static final int LEADER_OFF = 4500;
    public static final int BIT_ON = 560;
    public static final int ZERO_OFF = 560;
    public static final int ONE_OFF = 1690;
    public static final int STOP_ON = 560;

    private NecEncoder() {
    }

    /**
     * 生成一帧完整 NEC 时序。
     * 标准 NEC：地址 8 位，第二字节是地址反码。
     * EXT16：第二字节不取反，改为 16 位地址的高字节（低字节先发）。
     */
    public static int[] encode(boolean ext16, int address, int command) {
        int a1 = address & 0xFF;
        int a2 = ext16 ? ((address >> 8) & 0xFF) : ((~a1) & 0xFF);
        int c1 = command & 0xFF;
        int c2 = (~c1) & 0xFF;

        int[] pattern = new int[67];
        int i = 0;
        pattern[i++] = LEADER_ON;
        pattern[i++] = LEADER_OFF;
        i = putByte(pattern, i, a1);
        i = putByte(pattern, i, a2);
        i = putByte(pattern, i, c1);
        i = putByte(pattern, i, c2);
        pattern[i] = STOP_ON;
        return pattern;
    }

    private static int putByte(int[] pattern, int i, int value) {
        for (int bit = 0; bit < 8; bit++) {
            pattern[i++] = BIT_ON;
            pattern[i++] = ((value >> bit) & 1) != 0 ? ONE_OFF : ZERO_OFF;
        }
        return i;
    }
}
