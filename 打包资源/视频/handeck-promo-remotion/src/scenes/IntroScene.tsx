import React from "react";
import { AbsoluteFill, Img, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import {
  COLORS,
  FONT_SANS,
  GLASS_CARD,
  clamp01,
  easeInOutCubic,
  easeOutBack,
  easeOutCubic,
  easeOutExpo,
  lerp,
  seg,
} from "../theme";

const PILLS = [
  {
    label: "调音量",
    icon: (
      <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
        <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
        <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
      </svg>
    ),
  },
  {
    label: "切歌",
    icon: (
      <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <polygon points="5 4 15 12 5 20 5 4" />
        <line x1="19" y1="5" x2="19" y2="19" />
      </svg>
    ),
  },
  {
    label: "关显示器",
    icon: (
      <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <rect x="2" y="3" width="20" height="14" rx="2" ry="2" />
        <line x1="8" y1="21" x2="16" y2="21" />
        <line x1="12" y1="17" x2="12" y2="21" />
      </svg>
    ),
  },
  {
    label: "锁屏",
    icon: (
      <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <rect x="3" y="11" width="18" height="11" rx="2" ry="2" />
        <path d="M7 11V7a5 5 0 0 1 10 0v4" />
      </svg>
    ),
  },
  {
    label: "关机",
    icon: (
      <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M18.36 6.64a9 9 0 1 1-12.73 0" />
        <line x1="12" y1="2" x2="12" y2="12" />
      </svg>
    ),
  },
];

const PILL_CENTERS = [110, 342, 588, 830, 1048];

/**
 * Segment 1 (00:00 – 00:13, 390 frames @ 30fps)
 * Faithful Remotion port of handeck_16_9.html + all 3 mandatory calibrations:
 * 1. Real icons (icon-host.png, icon-client.png, icon-community.png) in Act 2
 * 2. Act 3 dark capsule: "全新架构 · 开箱即用" + NEW
 * 3. Act 3 store badge: "Microsoft Store" / "搜索「涵涵轻控」"
 */
export const IntroScene: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = (frame / fps) * 1000; // ms from 0 to 13000

  // --- ACT 1 (0 – 3500ms) ---
  const showAct1 = t < 3600;
  const s1Exit = easeInOutCubic(seg(t, 3100, 3500));
  const pKicker = easeOutExpo(seg(t, 50, 750));
  const pTitle = easeOutExpo(seg(t, 350, 1100));
  const pCursorIn = easeOutCubic(seg(t, 1420, 1600));
  const pCursorOut = easeOutCubic(seg(t, 2900, 3100));
  const cursorOp = pCursorIn * (1 - pCursorOut);
  const cursorTrack = clamp01((t - 1600) / (4 * 260));
  const cx = lerp(PILL_CENTERS[0], PILL_CENTERS[4], cursorTrack);
  const cy = 58 + Math.sin(cursorTrack * Math.PI * 4) * 6;
  let activeIdx = -1;
  for (let i = 0; i < 5; i++) {
    const triggerStart = 1600 + i * 260;
    if (t >= triggerStart && t < triggerStart + 260) activeIdx = i;
  }

  // --- ACT 2 (3500 – 8200ms) ---
  const showAct2 = t >= 3400 && t < 8350;
  const s2Enter = easeOutExpo(seg(t, 3500, 4100));
  const s2Exit = easeInOutCubic(seg(t, 7750, 8200));
  const pCards = easeOutExpo(seg(t, 3550, 4350));
  const pConn = easeOutCubic(seg(t, 4050, 4650));
  const flow1 = ((((t - 4000) % 1300) + 1300) % 1300) / 1300;
  const flow2 = ((((t - 4000 + 650) % 1300) + 1300) % 1300) / 1300;
  const wifiCycle = ((((t - 4000) % 1200) + 1200) % 1200) / 1200;
  const pShield = easeOutBack(seg(t, 4850, 5500));
  const pShimmer = easeInOutCubic(seg(t, 5450, 6250));
  const pVLine = easeOutCubic(seg(t, 5600, 6200));
  const pComm = easeOutExpo(seg(t, 6000, 6700));

  // --- ACT 3 (8200 – 13000ms) ---
  const showAct3 = t >= 8100;
  const s3PushOut = easeInOutCubic(seg(t, 12500, 13000));
  const pS3Title = easeOutExpo(seg(t, 8200, 9100));
  const pS3Sub = easeOutExpo(seg(t, 8500, 9400));
  const pS3Desc = easeOutCubic(seg(t, 8850, 9600));
  const pCap = easeOutExpo(seg(t, 9250, 10150));
  const pulseNew = 0.5 + 0.5 * Math.sin(t * 0.0035);
  const pFoot = easeOutCubic(seg(t, 9900, 10750));

  return (
    <AbsoluteFill style={{ fontFamily: FONT_SANS }}>
      {/* ACT 1: Pain Point & Action Pills */}
      {showAct1 && (
        <AbsoluteFill
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            opacity: 1 - s1Exit,
            transform: `scale(${lerp(1, 0.92, s1Exit).toFixed(4)}) translate3d(0, ${lerp(0, -28, s1Exit).toFixed(1)}px, 0)`,
          }}
        >
          <div style={{ textAlign: "center", marginBottom: 76 }}>
            <div
              style={{
                fontSize: 38,
                fontWeight: 500,
                color: COLORS.textSecondary,
                letterSpacing: "0.04em",
                marginBottom: 22,
                opacity: pKicker,
                transform: `translate3d(0, ${lerp(36, 0, pKicker).toFixed(1)}px, 0)`,
              }}
            >
              躺平在沙发或床上？
            </div>
            <h1
              style={{
                margin: 0,
                fontSize: 86,
                fontWeight: 800,
                color: COLORS.textPrimary,
                letterSpacing: "-0.02em",
                lineHeight: 1.15,
                opacity: pTitle,
                transform: `translate3d(0, ${lerp(48, 0, pTitle).toFixed(1)}px, 0)`,
              }}
            >
              无需起身，
              <span
                style={{
                  background: COLORS.brandGradient,
                  WebkitBackgroundClip: "text",
                  WebkitTextFillColor: "transparent",
                }}
              >
                一键轻控电脑
              </span>
            </h1>
          </div>

          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              gap: 28,
              position: "relative",
              padding: 20,
            }}
          >
            {/* Glowing Tap Cursor */}
            <div
              style={{
                position: "absolute",
                width: 48,
                height: 48,
                borderRadius: "50%",
                background:
                  "radial-gradient(circle, rgba(56, 189, 248, 0.95) 0%, rgba(37, 99, 235, 0.45) 55%, transparent 75%)",
                boxShadow: "0 0 28px rgba(56, 189, 248, 0.85)",
                top: 0,
                left: 0,
                zIndex: 20,
                opacity: cursorOp,
                transform: `translate3d(${cx.toFixed(1)}px, ${cy.toFixed(1)}px, 0) scale(${activeIdx >= 0 ? 1.12 : 0.9})`,
              }}
            >
              <div
                style={{
                  position: "absolute",
                  inset: 14,
                  borderRadius: "50%",
                  background: "#FFFFFF",
                  boxShadow: "0 0 12px #FFFFFF",
                }}
              />
            </div>

            {PILLS.map((pill, i) => {
              const pIn = easeOutBack(seg(t, 850 + i * 110, 1450 + i * 110));
              const triggerStart = 1600 + i * 260;
              const triggerEnd = triggerStart + 240;
              const isTriggered = t >= triggerStart && t < triggerEnd + 180;
              const pressScale =
                t >= triggerStart && t < triggerStart + 120
                  ? lerp(1, 0.94, Math.sin(seg(t, triggerStart, triggerStart + 120) * Math.PI))
                  : 1;
              const pRip = seg(t, triggerStart, triggerStart + 420);

              return (
                <div
                  key={pill.label}
                  style={{
                    position: "relative",
                    display: "flex",
                    alignItems: "center",
                    gap: 16,
                    padding: "24px 38px",
                    borderRadius: 999,
                    background: isTriggered ? COLORS.brandGradient : COLORS.pillBg,
                    border: `2px solid ${
                      isTriggered ? "rgba(255, 255, 255, 0.35)" : COLORS.pillBorder
                    }`,
                    boxShadow: isTriggered
                      ? "0 20px 44px -8px rgba(37, 99, 235, 0.45), 0 0 0 6px rgba(56, 189, 248, 0.22)"
                      : COLORS.pillShadow,
                    color: isTriggered ? "#FFFFFF" : COLORS.textPrimary,
                    fontSize: 30,
                    fontWeight: 600,
                    opacity: clamp01(pIn * 1.4),
                    transform: `translate3d(0, ${lerp(44, 0, pIn).toFixed(1)}px, 0) scale(${(
                      lerp(0.86, 1, pIn) * pressScale
                    ).toFixed(4)})`,
                  }}
                >
                  {pRip > 0 && pRip < 1 && (
                    <div
                      style={{
                        position: "absolute",
                        inset: -6,
                        borderRadius: 999,
                        border: `3px solid ${COLORS.brandBlue}`,
                        opacity: 1 - easeOutCubic(pRip),
                        transform: `scale(${lerp(1, 1.24, easeOutCubic(pRip)).toFixed(3)})`,
                      }}
                    />
                  )}
                  <span
                    style={{
                      display: "flex",
                      color: isTriggered ? "#FFFFFF" : COLORS.brandBlue,
                      transform: isTriggered ? "scale(1.1)" : "scale(1)",
                    }}
                  >
                    {pill.icon}
                  </span>
                  <span>{pill.label}</span>
                </div>
              );
            })}
          </div>
        </AbsoluteFill>
      )}

      {/* ACT 2: LAN Architecture & Security Ecosystem (with Real Icons) */}
      {showAct2 && (
        <AbsoluteFill
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            opacity: s2Enter * (1 - s2Exit),
            transform: `scale(${lerp(1, 1.07, s2Exit).toFixed(4)})`,
          }}
        >
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              width: 1520,
              position: "relative",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                width: "100%",
                zIndex: 2,
              }}
            >
              {/* Left Card: HanDeck (Windows) */}
              <div
                style={{
                  ...GLASS_CARD,
                  width: 460,
                  padding: "44px 40px",
                  borderRadius: 36,
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  textAlign: "center",
                  opacity: pCards,
                  transform: `translate3d(${lerp(-90, 0, pCards).toFixed(1)}px, 0, 0)`,
                }}
              >
                <div
                  style={{
                    width: 140,
                    height: 140,
                    marginBottom: 26,
                    borderRadius: 32,
                    overflow: "hidden",
                    boxShadow: "0 16px 36px -10px rgba(15, 23, 42, 0.22)",
                  }}
                >
                  <Img
                    src={staticFile("assets/icon-host.png")}
                    style={{ width: "100%", height: "100%", objectFit: "cover" }}
                  />
                </div>
                <div
                  style={{
                    fontSize: 42,
                    fontWeight: 800,
                    color: COLORS.textPrimary,
                    letterSpacing: "-0.02em",
                    marginBottom: 8,
                  }}
                >
                  HanDeck
                </div>
                <div
                  style={{
                    fontSize: 28,
                    fontWeight: 600,
                    color: COLORS.textSecondary,
                    marginBottom: 14,
                  }}
                >
                  Windows
                </div>
                <div
                  style={{
                    fontSize: 18,
                    fontWeight: 500,
                    color: COLORS.textMuted,
                    background: "rgba(148, 163, 184, 0.12)",
                    padding: "8px 18px",
                    borderRadius: 999,
                    whiteSpace: "nowrap",
                  }}
                >
                  未来支持 Linux · macOS · Android TV
                </div>
              </div>

              {/* Center: LAN Direct Connection */}
              <div
                style={{
                  flex: 1,
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  justifyContent: "center",
                  padding: "0 24px",
                  opacity: pConn,
                  transform: `scale(${lerp(0.9, 1, pConn).toFixed(4)})`,
                }}
              >
                <svg width="480" height="160" viewBox="0 0 480 160" fill="none" style={{ overflow: "visible" }}>
                  <line
                    x1="20"
                    y1="88"
                    x2="460"
                    y2="88"
                    stroke="rgba(2, 132, 199, 0.22)"
                    strokeWidth="4"
                    strokeDasharray="10 10"
                    strokeLinecap="round"
                  />
                  <circle cx={lerp(20, 460, flow1)} cy="88" r="7" fill="#0284C7" />
                  <circle cx={lerp(20, 460, flow2)} cy="88" r="5" fill="#38BDF8" />
                  <circle cx={lerp(460, 20, flow1)} cy="88" r="7" fill="#2563EB" />
                  <g transform="translate(240, 88)">
                    <circle cx="0" cy="0" r="10" fill="#0284C7" />
                    {[
                      { d: "M -22 -18 A 28 28 0 0 1 22 -18", stroke: "#0284C7", w: 6 },
                      { d: "M -40 -34 A 52 52 0 0 1 40 -34", stroke: "#38BDF8", w: 6 },
                      { d: "M -58 -50 A 76 76 0 0 1 58 -50", stroke: "#7DD3FC", w: 5.5 },
                    ].map((arc, idx) => {
                      const wave = Math.sin(
                        clamp01((wifiCycle - idx * 0.16) * 1.8) * Math.PI
                      );
                      return (
                        <path
                          key={idx}
                          d={arc.d}
                          stroke={arc.stroke}
                          strokeWidth={arc.w}
                          strokeLinecap="round"
                          fill="none"
                          opacity={0.25 + 0.75 * wave}
                        />
                      );
                    })}
                  </g>
                </svg>
                <div
                  style={{
                    marginTop: 8,
                    fontSize: 30,
                    fontWeight: 700,
                    color: COLORS.brandBlue,
                    letterSpacing: "0.08em",
                  }}
                >
                  局域网直连
                </div>
              </div>

              {/* Right Card: HanDeck-client (Android) */}
              <div
                style={{
                  ...GLASS_CARD,
                  width: 460,
                  padding: "44px 40px",
                  borderRadius: 36,
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  textAlign: "center",
                  opacity: pCards,
                  transform: `translate3d(${lerp(90, 0, pCards).toFixed(1)}px, 0, 0)`,
                }}
              >
                <div
                  style={{
                    width: 140,
                    height: 140,
                    marginBottom: 26,
                    borderRadius: 32,
                    overflow: "hidden",
                    boxShadow: "0 16px 36px -10px rgba(37, 99, 235, 0.24)",
                  }}
                >
                  <Img
                    src={staticFile("assets/icon-client.png")}
                    style={{ width: "100%", height: "100%", objectFit: "cover" }}
                  />
                </div>
                <div
                  style={{
                    fontSize: 42,
                    fontWeight: 800,
                    color: COLORS.textPrimary,
                    letterSpacing: "-0.02em",
                    marginBottom: 8,
                  }}
                >
                  HanDeck-client
                </div>
                <div
                  style={{
                    fontSize: 28,
                    fontWeight: 600,
                    color: COLORS.textSecondary,
                    marginBottom: 14,
                  }}
                >
                  Android
                </div>
                <div
                  style={{
                    fontSize: 20,
                    fontWeight: 500,
                    color: COLORS.textMuted,
                    background: "rgba(148, 163, 184, 0.12)",
                    padding: "8px 18px",
                    borderRadius: 999,
                  }}
                >
                  低延迟 · 零公网依赖
                </div>
              </div>
            </div>

            {/* Security Protocol Badge */}
            <div
              style={{
                marginTop: 46,
                zIndex: 3,
                opacity: clamp01(pShield * 1.3),
                transform: `translate3d(0, ${lerp(28, 0, pShield).toFixed(1)}px, 0) scale(${lerp(0.92, 1, pShield).toFixed(4)})`,
              }}
            >
              <div
                style={{
                  position: "relative",
                  overflow: "hidden",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 14,
                  padding: "18px 40px",
                  borderRadius: 999,
                  background: COLORS.shieldBg,
                  border: `1.5px solid ${COLORS.shieldBorder}`,
                  color: COLORS.shieldText,
                  fontSize: 26,
                  fontWeight: 700,
                  letterSpacing: "0.02em",
                  boxShadow: "0 12px 32px -8px rgba(2, 132, 199, 0.2)",
                }}
              >
                <div
                  style={{
                    position: "absolute",
                    top: 0,
                    left: "-100%",
                    width: "60%",
                    height: "100%",
                    background:
                      "linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.72), transparent)",
                    transform: `translate3d(${lerp(0, 340, pShimmer).toFixed(1)}%, 0, 0) skewX(-24deg)`,
                  }}
                />
                <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                  <polyline points="9 12 11 14 15 10" />
                </svg>
                <span>采用 PBKDF2 + HMAC-SHA256 安全协议</span>
              </div>
            </div>

            {/* Vertical Dashed Line */}
            <div
              style={{
                height: 76,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
              }}
            >
              <svg width="12" height="76" viewBox="0 0 12 76" fill="none">
                <line
                  x1="6"
                  y1="0"
                  x2="6"
                  y2="76"
                  stroke="#38BDF8"
                  strokeWidth="4"
                  strokeDasharray="8 8"
                  strokeLinecap="round"
                  strokeDashoffset={lerp(76, 0, pVLine)}
                  opacity={pVLine > 0 ? 1 : 0}
                />
              </svg>
            </div>

            {/* Community Bottom Node (with Real Icon) */}
            <div
              style={{
                ...GLASS_CARD,
                display: "flex",
                alignItems: "center",
                gap: 28,
                padding: "24px 44px",
                borderRadius: 28,
                opacity: pComm,
                transform: `translate3d(0, ${lerp(36, 0, pComm).toFixed(1)}px, 0)`,
              }}
            >
              <div
                style={{
                  width: 78,
                  height: 78,
                  borderRadius: 20,
                  overflow: "hidden",
                  boxShadow: "0 10px 24px -6px rgba(15, 23, 42, 0.2)",
                  flexShrink: 0,
                }}
              >
                <Img
                  src={staticFile("assets/icon-community.png")}
                  style={{ width: "100%", height: "100%", objectFit: "cover" }}
                />
              </div>
              <div>
                <div
                  style={{
                    fontSize: 32,
                    fontWeight: 800,
                    color: COLORS.textPrimary,
                    marginBottom: 4,
                  }}
                >
                  HanDeck 社区
                </div>
                <div
                  style={{
                    fontSize: 23,
                    fontWeight: 500,
                    color: COLORS.textSecondary,
                  }}
                >
                  用户分享自己的命令
                </div>
              </div>
            </div>
          </div>
        </AbsoluteFill>
      )}

      {/* ACT 3: Brand Hero Lockup (Calibrated Copy) */}
      {showAct3 && (
        <AbsoluteFill
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            opacity: 1 - s3PushOut,
            transform: `scale(${lerp(1, 1.06, s3PushOut).toFixed(4)})`,
          }}
        >
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              textAlign: "center",
              width: 1480,
            }}
          >
            <h1
              style={{
                margin: 0,
                fontSize: 148,
                fontWeight: 900,
                color: COLORS.textPrimary,
                letterSpacing: "0.04em",
                lineHeight: 1.08,
                marginBottom: 18,
                opacity: pS3Title,
                transform: `translate3d(0, ${lerp(56, 0, pS3Title).toFixed(1)}px, 0) scale(${lerp(0.94, 1, pS3Title).toFixed(4)})`,
              }}
            >
              涵涵轻控
            </h1>

            <div
              style={{
                fontSize: 62,
                fontWeight: 800,
                background: COLORS.brandGradient,
                WebkitBackgroundClip: "text",
                WebkitTextFillColor: "transparent",
                marginBottom: 34,
                opacity: pS3Sub,
                letterSpacing: `${lerp(0.28, 0.04, pS3Sub).toFixed(3)}em`,
                transform: `translate3d(0, ${lerp(24, 0, pS3Sub).toFixed(1)}px, 0)`,
              }}
            >
              HanDeck
            </div>

            <p
              style={{
                margin: 0,
                fontSize: 34,
                fontWeight: 500,
                color: COLORS.textSecondary,
                letterSpacing: "0.03em",
                marginBottom: 70,
                opacity: pS3Desc,
                transform: `translate3d(0, ${lerp(20, 0, pS3Desc).toFixed(1)}px, 0)`,
              }}
            >
              一套局域网内的桌面控制工具 · 预置快捷操作
            </p>

            {/* Calibrated Dark Capsule Banner */}
            <div
              style={{
                width: 920,
                padding: "28px 44px",
                borderRadius: 999,
                background: COLORS.capsuleBg,
                border: `1.5px solid ${COLORS.capsuleBorder}`,
                boxShadow: COLORS.capsuleShadow,
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                marginBottom: 62,
                opacity: pCap,
                transform: `translate3d(0, ${lerp(42, 0, pCap).toFixed(1)}px, 0)`,
              }}
            >
              <span
                style={{
                  fontSize: 38,
                  fontWeight: 700,
                  color: "#F8FAFC",
                  letterSpacing: "0.04em",
                }}
              >
                全新架构 · 开箱即用
              </span>
              <span
                style={{
                  padding: "10px 28px",
                  borderRadius: 999,
                  fontSize: 24,
                  fontWeight: 800,
                  letterSpacing: "0.12em",
                  color: "#38BDF8",
                  background: "rgba(56, 189, 248, 0.14)",
                  border: "1.5px solid rgba(56, 189, 248, 0.55)",
                  boxShadow: `0 0 ${lerp(16, 34, pulseNew).toFixed(1)}px rgba(56, 189, 248, ${lerp(0.28, 0.62, pulseNew).toFixed(2)})`,
                }}
              >
                NEW
              </span>
            </div>

            {/* Calibrated Footer Store Badges */}
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                gap: 32,
                opacity: pFoot,
                transform: `translate3d(0, ${lerp(24, 0, pFoot).toFixed(1)}px, 0)`,
              }}
            >
              {/* GitHub */}
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 18,
                  padding: "18px 34px",
                  borderRadius: 22,
                  background: COLORS.footerBg,
                  border: `1.5px solid ${COLORS.footerBorder}`,
                  boxShadow: "0 12px 28px -8px rgba(15, 23, 42, 0.08)",
                }}
              >
                <svg width="40" height="40" viewBox="0 0 24 24" fill={COLORS.textPrimary}>
                  <path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0 0 24 12c0-6.63-5.37-12-12-12z" />
                </svg>
                <div style={{ textAlign: "left" }}>
                  <div style={{ fontSize: 24, fontWeight: 700, color: COLORS.textPrimary, lineHeight: 1.2 }}>
                    GitHub
                  </div>
                  <div style={{ fontSize: 19, fontWeight: 500, color: COLORS.textMuted, marginTop: 2 }}>
                    github.com/lanzeweie/HanDesk
                  </div>
                </div>
              </div>

              {/* Microsoft Store */}
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 18,
                  padding: "18px 34px",
                  borderRadius: 22,
                  background: COLORS.footerBg,
                  border: `1.5px solid ${COLORS.footerBorder}`,
                  boxShadow: "0 12px 28px -8px rgba(15, 23, 42, 0.08)",
                }}
              >
                <svg width="38" height="38" viewBox="0 0 24 24" fill="none">
                  <rect x="1" y="1" width="10" height="10" rx="1.5" fill="#F25022" />
                  <rect x="13" y="1" width="10" height="10" rx="1.5" fill="#7FBA00" />
                  <rect x="1" y="13" width="10" height="10" rx="1.5" fill="#00A4EF" />
                  <rect x="13" y="13" width="10" height="10" rx="1.5" fill="#FFB900" />
                </svg>
                <div style={{ textAlign: "left" }}>
                  <div style={{ fontSize: 24, fontWeight: 700, color: COLORS.textPrimary, lineHeight: 1.2 }}>
                    Microsoft Store
                  </div>
                  <div style={{ fontSize: 19, fontWeight: 500, color: COLORS.textMuted, marginTop: 2 }}>
                    搜索「涵涵轻控」
                  </div>
                </div>
              </div>
            </div>
          </div>
        </AbsoluteFill>
      )}
    </AbsoluteFill>
  );
};
