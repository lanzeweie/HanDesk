import React from "react";
import { AbsoluteFill, Img, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { PhoneFrame, SceneHeader, TapCursor } from "../components/SharedUI";
import {
  COLORS,
  FONT_SANS,
  GLASS_CARD,
  clamp01,
  easeInOutCubic,
  easeOutCubic,
  easeOutExpo,
  lerp,
  seg,
} from "../theme";

/**
 * Segment 3 (00:21 – 00:36, 450 frames @ 30fps)
 * Built-in Commands in 3 clean 5-second beats:
 * Beat 1 (0–5s): Sliders (volume/brightness direct drag) + CPU/MEM/GPU status + Light↔Dark wipe
 * Beat 2 (5–10s): Large glass trackpad cursor trail -> tap "快捷键" -> 24-key D-pad remote
 * Beat 3 (10–15s): Media playback control + Clipboard instant push to PC
 */
export const BuiltinScene: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps; // 0 .. 15.0s

  const enter = easeOutExpo(seg(t, 0, 0.5));
  const exit = easeInOutCubic(seg(t, 14.55, 15.0));

  // Dynamic beat header (synced to vo_3.mp3 pauses: 8.2s & 11.5s)
  const BEAT2_START = 8.2;
  const BEAT3_START = 11.5;

  let headerTitle = "整卡直滑 · 双向实时同步";
  let headerSub = "CPU / 内存 / GPU 状态监控 · 支持深色模式";
  let headerPills = ["音量 / 亮度一体卡", "深浅外观自适应"];
  if (t >= BEAT2_START && t < BEAT3_START) {
    headerTitle = "大面积触控板 + 24 键快捷遥控";
    headerSub = "单指光标 · 双指滚轮 · 沙发客厅一键切遥控器";
    headerPills = ["丝滑手势触控", "四组 24 颗中文快捷键"];
  } else if (t >= BEAT3_START) {
    headerTitle = "媒体切歌 · 手机文字直发电脑剪贴板";
    headerSub = "正在播放曲目一目了然 · 链接与文本一键推向电脑";
    headerPills = ["媒体播放控制", "跨端剪贴板快传"];
  }

  // Beat 1 values (0 – 8.2s)
  const volDrag = easeInOutCubic(seg(t, 1.8, 3.6));
  const volPct = Math.round(lerp(42, 86, volDrag));
  const briDrag = easeInOutCubic(seg(t, 3.85, 5.1));
  const briPct = Math.round(lerp(35, 74, briDrag));
  const darkWipe = easeInOutCubic(seg(t, 5.65, 6.85));

  // Beat 2 values (8.2 – 11.5s)
  const isBeat2 = t >= BEAT2_START && t < BEAT3_START;
  const trackT = seg(t, 8.35, 9.5);
  const remoteSwap = easeInOutCubic(seg(t, 9.9, 10.35));

  // Beat 3 values (11.5 – 15.0s)
  const isBeat3 = t >= BEAT3_START;
  const mediaTap = seg(t, 12.1, 12.5);
  const clipSendProgress = easeOutExpo(seg(t, 13.0, 13.75));

  // Phone zoom/focus transform to spotlight active area cleanly
  const phoneScale =
    t < BEAT2_START
      ? 1.04
      : t < BEAT3_START
      ? lerp(1.04, 1.0, seg(t, BEAT2_START, BEAT2_START + 0.35))
      : lerp(1.0, 1.04, seg(t, BEAT3_START, BEAT3_START + 0.35));

  // Cursor choreography across all 3 beats
  let curX = 0;
  let curY = 0;
  let curOp = 0;
  let curRip = 0;

  if (t >= 1.55 && t < 5.45) {
    // Dragging Volume card then Brightness card inside the left phone (phone center x ≈ 400)
    curOp =
      easeOutCubic(seg(t, 1.55, 1.8)) * (1 - easeOutCubic(seg(t, 5.2, 5.45)));
    if (t < 3.7) {
      curX = lerp(276, 368, volDrag);
      curY = 365;
    } else {
      curX = lerp(436, 518, briDrag);
      curY = 365;
    }
  } else if (t >= 8.25 && t < 10.15) {
    // Tracing trackpad curve then tapping "快捷键" button
    curOp =
      easeOutCubic(seg(t, 8.25, 8.45)) * (1 - easeOutCubic(seg(t, 9.95, 10.15)));
    if (t < 9.5) {
      curX = 400 + Math.sin(trackT * Math.PI * 2) * 84;
      curY = 585 + Math.sin(trackT * Math.PI * 4) * 42;
    } else {
      const pTap = easeInOutCubic(seg(t, 9.5, 9.8));
      curX = lerp(400, 492, pTap);
      curY = lerp(585, 444, pTap);
      curRip = seg(t, 9.78, 10.1);
    }
  } else if (t >= 11.8 && t < 13.45) {
    curOp =
      easeOutCubic(seg(t, 11.8, 12.0)) *
      (1 - easeOutCubic(seg(t, 13.2, 13.45)));
    if (t < 12.6) {
      curX = 528;
      curY = 782;
      curRip = mediaTap;
    } else {
      const pClip = easeInOutCubic(seg(t, 12.6, 12.95));
      curX = lerp(528, 534, pClip);
      curY = lerp(782, 832, pClip);
      curRip = seg(t, 12.95, 13.35);
    }
  }

  return (
    <AbsoluteFill
      style={{
        fontFamily: FONT_SANS,
        opacity: 1 - exit,
        transform: `scale(${lerp(1, 0.96, exit).toFixed(4)})`,
      }}
    >
      <SceneHeader
        badge="内置命令"
        title={headerTitle}
        subtitle={headerSub}
        pills={headerPills}
        enterProgress={enter}
      />

      {/* Main Split Stage: Left Phone Mockup + Right Dynamic Feature Callout Cards */}
      <div
        style={{
          position: "absolute",
          top: 190,
          left: 110,
          right: 110,
          height: 760,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 72,
        }}
      >
        {/* LEFT: Studio Phone Mockup */}
        <div
          style={{
            width: 580,
            display: "flex",
            justifyContent: "center",
            alignItems: "center",
            opacity: enter,
            transform: `translate3d(0, ${lerp(30, 0, enter).toFixed(1)}px, 0) scale(${phoneScale.toFixed(4)})`,
          }}
        >
          <PhoneFrame width={376} height={756} dark={t >= 6.2 && t < BEAT2_START}>
            {/* Base Light Home UI */}
            <Img
              src={staticFile("assets/client-home.png")}
              style={{
                position: "absolute",
                inset: 0,
                width: "100%",
                height: "100%",
                objectFit: "cover",
                opacity: isBeat2 ? 1 - remoteSwap : 1,
              }}
            />

            {/* Beat 1 Live Slider Overlay (Volume & Brightness moving smoothly with tabular-nums) */}
            {t < BEAT2_START - 0.05 && (
              <div
                style={{
                  position: "absolute",
                  top: 132,
                  left: 14,
                  right: 14,
                  display: "flex",
                  gap: 10,
                  opacity: 1 - clamp01((darkWipe - 0.15) * 3),
                }}
              >
                {/* Volume Card */}
                <div
                  style={{
                    flex: 1,
                    height: 74,
                    borderRadius: 18,
                    background: "#FFFFFF",
                    border: "1px solid #EAECEF",
                    position: "relative",
                    overflow: "hidden",
                    boxShadow: "0 4px 16px rgba(0,0,0,0.04)",
                  }}
                >
                  <div
                    style={{
                      position: "absolute",
                      inset: "0 auto 0 0",
                      width: `${volPct}%`,
                      background: "#E8F3FF",
                    }}
                  >
                    <div
                      style={{
                        position: "absolute",
                        inset: "0 0 0 auto",
                        width: 2.5,
                        background: COLORS.miBlue,
                      }}
                    />
                  </div>
                  <div
                    style={{
                      position: "relative",
                      zIndex: 2,
                      height: "100%",
                      padding: "10px 12px",
                      display: "flex",
                      flexDirection: "column",
                      justifyContent: "space-between",
                    }}
                  >
                    <span style={{ fontSize: 13, fontWeight: 700, color: COLORS.miBlue }}>
                      音量
                    </span>
                    <span
                      style={{
                        fontSize: 22,
                        fontWeight: 800,
                        color: "#191B1F",
                        fontVariantNumeric: "tabular-nums",
                        alignSelf: "flex-end",
                        lineHeight: 1,
                      }}
                    >
                      {volPct}%
                    </span>
                  </div>
                </div>

                {/* Brightness Card */}
                <div
                  style={{
                    flex: 1,
                    height: 74,
                    borderRadius: 18,
                    background: "#FFFFFF",
                    border: "1px solid #EAECEF",
                    position: "relative",
                    overflow: "hidden",
                    boxShadow: "0 4px 16px rgba(0,0,0,0.04)",
                  }}
                >
                  <div
                    style={{
                      position: "absolute",
                      inset: "0 auto 0 0",
                      width: `${briPct}%`,
                      background: "#FFF3E6",
                    }}
                  >
                    <div
                      style={{
                        position: "absolute",
                        inset: "0 0 0 auto",
                        width: 2.5,
                        background: COLORS.miOrange,
                      }}
                    />
                  </div>
                  <div
                    style={{
                      position: "relative",
                      zIndex: 2,
                      height: "100%",
                      padding: "10px 12px",
                      display: "flex",
                      flexDirection: "column",
                      justifyContent: "space-between",
                    }}
                  >
                    <span style={{ fontSize: 13, fontWeight: 700, color: COLORS.miOrange }}>
                      亮度
                    </span>
                    <span
                      style={{
                        fontSize: 22,
                        fontWeight: 800,
                        color: "#191B1F",
                        fontVariantNumeric: "tabular-nums",
                        alignSelf: "flex-end",
                        lineHeight: 1,
                      }}
                    >
                      {briPct}%
                    </span>
                  </div>
                </div>
              </div>
            )}

            {/* Beat 1 Dark Mode Wipe Reveal */}
            {t >= 5.6 && t < BEAT2_START && (
              <div
                style={{
                  position: "absolute",
                  inset: 0,
                  clipPath: `inset(0 ${((1 - darkWipe) * 100).toFixed(1)}% 0 0)`,
                }}
              >
                <Img
                  src={staticFile("assets/client-home-dark.png")}
                  style={{ width: "100%", height: "100%", objectFit: "cover" }}
                />
              </div>
            )}

            {/* Beat 2 Fullscreen 24-Key Remote Screen */}
            {isBeat2 && (
              <div
                style={{
                  position: "absolute",
                  inset: 0,
                  opacity: remoteSwap,
                  transform: `translate3d(${lerp(24, 0, remoteSwap).toFixed(1)}px, 0, 0)`,
                }}
              >
                <Img
                  src={staticFile("assets/client-remote-24.png")}
                  style={{ width: "100%", height: "100%", objectFit: "cover" }}
                />
              </div>
            )}

            {/* Beat 3 Highlight Ring on Media & Clipboard Bottom Card */}
            {isBeat3 && (
              <div
                style={{
                  position: "absolute",
                  bottom: 84,
                  left: 12,
                  right: 12,
                  height: 128,
                  borderRadius: 22,
                  border: `3px solid ${COLORS.miBlue}`,
                  boxShadow: "0 0 28px rgba(13, 132, 255, 0.35)",
                  pointerEvents: "none",
                }}
              />
            )}
          </PhoneFrame>
        </div>

        {/* RIGHT: Synchronized Feature Spotlight Cards */}
        <div
          style={{
            flex: 1,
            display: "flex",
            flexDirection: "column",
            gap: 24,
          }}
        >
          {[
            {
              step: "01",
              title: "整卡直滑 · 硬件状态实时同步",
              desc: "CPU / 内存 / GPU 实时监测，整张音量与亮度卡直接滑动调节；电脑端按键调整时手机端同步联动，并支持浅色 / 深色外观。",
              accent: COLORS.miBlue,
              active: t < BEAT2_START,
              liveTag: t < BEAT2_START ? `音量 ${volPct}% · 亮度 ${briPct}%` : "双向同步",
            },
            {
              step: "02",
              title: "玻璃触控板 + 24 键快捷遥控",
              desc: "单指移动光标、双指滚轮与右键；右上角一键切入全屏遥控板，方向盘搭配「看片 / 翻页 / 窗口 / 微调」四组 24 颗中文气泡键。",
              accent: COLORS.brandBlue2,
              active: isBeat2,
              liveTag: t >= 9.9 && isBeat2 ? "已切入 24 键遥控" : "手势 / 遥控双模式",
            },
            {
              step: "03",
              title: "媒体切歌 + 跨端剪贴板快传",
              desc: "底部媒体卡直控暂停与切歌；手机复制的网址或文本一键直发电脑剪贴板，躺着也能给电脑传内容。",
              accent: COLORS.miGreen,
              active: isBeat3,
              liveTag:
                clipSendProgress > 0.3
                  ? "✓ 已推送至电脑剪贴板"
                  : "即发即用",
            },
          ].map((item) => (
            <div
              key={item.step}
              style={{
                ...GLASS_CARD,
                padding: "28px 34px",
                borderRadius: 28,
                border: item.active
                  ? `2px solid ${item.accent}`
                  : `1.5px solid ${COLORS.cardStroke}`,
                boxShadow: item.active
                  ? `0 24px 54px -14px rgba(2, 132, 199, 0.22)`
                  : COLORS.cardShadow,
                opacity: item.active ? 1 : 0.48,
                transform: `scale(${item.active ? 1.02 : 0.98})`,
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  marginBottom: 12,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
                  <span
                    style={{
                      width: 38,
                      height: 38,
                      borderRadius: 12,
                      background: item.active
                        ? item.accent
                        : "rgba(148, 163, 184, 0.16)",
                      color: item.active ? "#FFFFFF" : COLORS.textMuted,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      fontSize: 18,
                      fontWeight: 800,
                      fontVariantNumeric: "tabular-nums",
                    }}
                  >
                    {item.step}
                  </span>
                  <span
                    style={{
                      fontSize: 28,
                      fontWeight: 800,
                      color: COLORS.textPrimary,
                    }}
                  >
                    {item.title}
                  </span>
                </div>
                <span
                  style={{
                    padding: "6px 14px",
                    borderRadius: 999,
                    background: item.active
                      ? "rgba(2, 132, 199, 0.1)"
                      : "rgba(148, 163, 184, 0.1)",
                    color: item.active ? item.accent : COLORS.textMuted,
                    fontSize: 16,
                    fontWeight: 700,
                    fontVariantNumeric: "tabular-nums",
                    whiteSpace: "nowrap",
                  }}
                >
                  {item.liveTag}
                </span>
              </div>
              <div
                style={{
                  fontSize: 20,
                  fontWeight: 500,
                  color: COLORS.textSecondary,
                  lineHeight: 1.55,
                  paddingLeft: 52,
                }}
              >
                {item.desc}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Glowing Tap Cursor */}
      <TapCursor x={curX} y={curY} opacity={curOp} ripple={curRip} />
    </AbsoluteFill>
  );
};
