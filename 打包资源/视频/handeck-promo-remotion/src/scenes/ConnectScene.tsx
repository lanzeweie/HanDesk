import React from "react";
import { AbsoluteFill, Img, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { PhoneFrame, SceneHeader, TapCursor } from "../components/SharedUI";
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

/**
 * Segment 2 (00:13 – 00:21, 240 frames @ 30fps)
 * Connection: Minimal system tray -> QR Scan pairing (+ 6-digit PIN companion card)
 * -> Mobile "Add PC" -> Connected green dot & multi-PC capsule switch
 */
export const ConnectScene: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps; // 0 .. 8.0s

  const enter = easeOutExpo(seg(t, 0, 0.55));
  const exit = easeInOutCubic(seg(t, 7.55, 8.0));
  const masterOp = 1 - exit;

  // 0.0 – 4.0s: Tray menu -> click "配对新手机（扫码）" -> QR card pops out + PIN card peeks
  const trayIn = easeOutExpo(seg(t, 0.15, 0.75));
  const cursorTrayIn = easeOutCubic(seg(t, 0.7, 1.15));
  const cursorTrayClick = seg(t, 1.35, 1.75);
  const qrIn = easeOutBack(seg(t, 1.55, 2.25));
  const pinIn = easeOutExpo(seg(t, 2.35, 3.05));
  const scanProgress = ((((t - 2.2) % 1.4) + 1.4) % 1.4) / 1.4;

  // 4.0 – 8.0s: Right phone slides in -> beam connects -> connected multi-PC switch
  const phoneIn = easeOutExpo(seg(t, 3.8, 4.55));
  const beamProgress = easeInOutCubic(seg(t, 4.5, 5.25));
  const connectedSwap = easeInOutCubic(seg(t, 5.25, 5.75));
  const switchTap = seg(t, 6.25, 6.65);
  const activePc = t >= 6.4 ? 1 : 0;

  // Cursor position across the 8s scene
  let curX = 320;
  let curY = 445;
  let curOp = 0;
  let curRip = 0;
  if (t < 3.4) {
    curOp = cursorTrayIn * (1 - easeOutCubic(seg(t, 2.0, 2.35)));
    curX = lerp(180, 310, easeOutCubic(seg(t, 0.7, 1.25)));
    curY = lerp(590, 446, easeOutCubic(seg(t, 0.7, 1.25)));
    curRip = cursorTrayClick;
  } else if (t >= 5.75 && t < 7.4) {
    curOp =
      easeOutCubic(seg(t, 5.75, 6.05)) * (1 - easeOutCubic(seg(t, 7.0, 7.35)));
    curX = lerp(1570, 1715, easeInOutCubic(seg(t, 5.9, 6.35)));
    curY = lerp(355, 296, easeInOutCubic(seg(t, 5.9, 6.35)));
    curRip = switchTap;
  }

  return (
    <AbsoluteFill
      style={{
        fontFamily: FONT_SANS,
        opacity: masterOp,
        transform: `scale(${lerp(1, 0.96, exit).toFixed(4)})`,
      }}
    >
      <SceneHeader
        badge="连接配对"
        title="安静常驻托盘 · 扫码一次配对"
        pills={["免注册账号", "支持 6 位口令配对", "多台电脑一键切换"]}
        enterProgress={enter}
      />

      {/* Main Content Area (y: 190 .. 940) */}
      <div
        style={{
          position: "absolute",
          top: 195,
          left: 88,
          right: 88,
          height: 750,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        }}
      >
        {/* LEFT: Tray Menu */}
        <div
          style={{
            position: "relative",
            width: 360,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            opacity: trayIn,
            transform: `translate3d(${lerp(-40, 0, trayIn).toFixed(1)}px, 0, 0)`,
          }}
        >
          <div
            style={{
              ...GLASS_CARD,
              padding: 16,
              borderRadius: 26,
              position: "relative",
            }}
          >
            <Img
              src={staticFile("assets/tray-menu.png")}
              style={{
                width: 320,
                height: "auto",
                borderRadius: 16,
                display: "block",
              }}
            />
            {/* Subtle highlight around "配对新手机（扫码）" */}
            {t >= 1.25 && (
              <div
                style={{
                  position: "absolute",
                  top: 109,
                  left: 24,
                  right: 24,
                  height: 31,
                  borderRadius: 9,
                  border: `2.5px solid ${COLORS.brandBlue}`,
                  background: "rgba(2, 132, 199, 0.08)",
                  opacity: clamp01((t - 1.25) * 4),
                }}
              />
            )}
          </div>
          <div
            style={{
              marginTop: 18,
              fontSize: 21,
              fontWeight: 600,
              color: COLORS.textSecondary,
            }}
          >
            Windows 系统托盘右键
          </div>
        </div>

        {/* CENTER: QR Pairing Card + 6-digit PIN companion card */}
        <div
          style={{
            position: "relative",
            width: 470,
            height: 620,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          {/* Companion 6-digit PIN Card peeking behind right */}
          <div
            style={{
              position: "absolute",
              right: -28,
              top: 58,
              width: 280,
              borderRadius: 24,
              overflow: "hidden",
              background: "#FFFFFF",
              border: `1.5px solid ${COLORS.cardStroke}`,
              boxShadow: "0 20px 50px -15px rgba(15, 23, 42, 0.14)",
              opacity: pinIn * 0.92,
              transform: `translate3d(${lerp(-40, 0, pinIn).toFixed(1)}px, 0, 0) rotate(5deg)`,
            }}
          >
            <Img
              src={staticFile("assets/pair-pin.png")}
              style={{ width: "100%", height: "auto", display: "block" }}
            />
          </div>

          {/* Main QR Pairing Card */}
          <div
            style={{
              position: "relative",
              zIndex: 4,
              width: 350,
              borderRadius: 28,
              overflow: "hidden",
              background: "#FFFFFF",
              border: `1.5px solid rgba(2, 132, 199, 0.18)`,
              boxShadow:
                "0 30px 70px -16px rgba(15, 23, 42, 0.18), 0 8px 24px -8px rgba(2, 132, 199, 0.16)",
              opacity: clamp01(qrIn * 1.4),
              transform: `scale(${lerp(0.84, 1, qrIn).toFixed(4)}) translate3d(-32px, 0, 0)`,
            }}
          >
            <Img
              src={staticFile("assets/pair-qr.png")}
              style={{ width: "100%", height: "auto", display: "block" }}
            />
            {/* Animated Blue Scan Line over QR */}
            {t >= 2.2 && t < 5.6 && (
              <div
                style={{
                  position: "absolute",
                  left: 48,
                  right: 48,
                  top: lerp(185, 405, scanProgress),
                  height: 3,
                  background:
                    "linear-gradient(90deg, transparent, #0D84FF, #38BDF8, #0D84FF, transparent)",
                  boxShadow: "0 0 14px 3px rgba(56, 189, 248, 0.7)",
                }}
              />
            )}
          </div>
        </div>

        {/* Animated LAN Beam from QR to Phone */}
        <svg
          width="170"
          height="120"
          viewBox="0 0 170 120"
          fill="none"
          style={{
            flexShrink: 0,
            opacity: clamp01(beamProgress * 2),
          }}
        >
          <line
            x1="8"
            y1="60"
            x2="162"
            y2="60"
            stroke="rgba(2, 132, 199, 0.25)"
            strokeWidth="4"
            strokeDasharray="8 8"
            strokeLinecap="round"
          />
          <line
            x1="8"
            y1="60"
            x2={lerp(8, 162, beamProgress)}
            y2="60"
            stroke="#0284C7"
            strokeWidth="5"
            strokeLinecap="round"
          />
          <circle
            cx={lerp(8, 162, beamProgress)}
            cy="60"
            r="8"
            fill="#38BDF8"
          />
        </svg>

        {/* RIGHT: Mobile Add PC -> Connected Multi-Device Switch */}
        <div
          style={{
            position: "relative",
            width: 390,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            opacity: phoneIn,
            transform: `translate3d(${lerp(60, 0, phoneIn).toFixed(1)}px, 0, 0)`,
          }}
        >
          <PhoneFrame width={366} height={730}>
            {/* Layer 1: Add PC Screen */}
            <div
              style={{
                position: "absolute",
                inset: 0,
                background: "#F5F6F8",
                display: "flex",
                flexDirection: "column",
                justifyContent: "center",
                padding: 12,
                opacity: 1 - connectedSwap,
              }}
            >
              <Img
                src={staticFile("assets/client-add-pc.png")}
                style={{
                  width: "100%",
                  height: "auto",
                  borderRadius: 24,
                  boxShadow: "0 12px 32px rgba(15, 23, 42, 0.08)",
                }}
              />
            </div>

            {/* Layer 2: Connected Home Screen + Multi-PC Capsule Highlight */}
            <div
              style={{
                position: "absolute",
                inset: 0,
                opacity: connectedSwap,
              }}
            >
              <Img
                src={staticFile("assets/client-home-light.png")}
                style={{ width: "100%", height: "100%", objectFit: "cover" }}
              />

              {/* Interactive Top Multi-PC Capsule Bar Overlay */}
              <div
                style={{
                  position: "absolute",
                  top: 66,
                  left: 14,
                  right: 14,
                  display: "flex",
                  gap: 8,
                  padding: "6px 6px",
                  borderRadius: 999,
                  background: "rgba(245, 246, 248, 0.96)",
                  boxShadow: "0 10px 26px rgba(2, 132, 199, 0.16)",
                  border: "1.5px solid rgba(2, 132, 199, 0.25)",
                }}
              >
                {[
                  { name: "床上电脑", online: true },
                  { name: "书房主机", online: true },
                ].map((pc, idx) => {
                  const isActive = activePc === idx;
                  return (
                    <div
                      key={pc.name}
                      style={{
                        flex: 1,
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        gap: 8,
                        padding: "9px 12px",
                        borderRadius: 999,
                        background: isActive ? "#191B1F" : "#FFFFFF",
                        color: isActive ? "#FFFFFF" : "#475569",
                        fontSize: 15,
                        fontWeight: 700,
                        border: isActive ? "none" : "1px solid #EAECEF",
                      }}
                    >
                      <span
                        style={{
                          width: 8,
                          height: 8,
                          borderRadius: "50%",
                          background: isActive ? "#00B578" : "#34D399",
                          boxShadow: isActive ? "0 0 8px #00B578" : "none",
                        }}
                      />
                      <span>{pc.name}</span>
                    </div>
                  );
                })}
              </div>

              {/* Connected Toast Pill */}
              <div
                style={{
                  position: "absolute",
                  top: 132,
                  left: "50%",
                  transform: "translateX(-50%)",
                  padding: "7px 16px",
                  borderRadius: 999,
                  background: "#E5F7F3",
                  border: "1px solid rgba(0, 181, 120, 0.3)",
                  color: "#00875A",
                  fontSize: 13,
                  fontWeight: 700,
                  whiteSpace: "nowrap",
                  opacity: easeOutExpo(seg(t, 5.4, 5.8)),
                }}
              >
                ● 已连接 {activePc === 0 ? "床上电脑" : "书房主机"} · 局域网直连
              </div>
            </div>
          </PhoneFrame>
        </div>
      </div>

      {/* Glowing Tap Cursor */}
      <TapCursor x={curX} y={curY} opacity={curOp} ripple={curRip} />
    </AbsoluteFill>
  );
};
