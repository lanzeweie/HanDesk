import React from "react";
import { AbsoluteFill, Img, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { PhoneFrame, SceneHeader, TapCursor, WindowFrame } from "../components/SharedUI";
import {
  COLORS,
  FONT_SANS,
  clamp01,
  easeInOutCubic,
  easeOutBack,
  easeOutCubic,
  easeOutExpo,
  lerp,
  seg,
} from "../theme";

/**
 * Segment 4 (00:36 – 00:47, 330 frames @ 30fps)
 * Custom Commands:
 * 0–6s: 3-column local Web Editor with sequential focus highlights (List -> Config & Test -> Live Preview) + Paired Devices card
 * 6–11s: Right-side real mobile Custom Commands page + red "需确认" safety highlight + bottom security badge
 */
export const CustomEditorScene: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps; // 0 .. 11.0s

  const enter = easeOutExpo(seg(t, 0, 0.55));
  const exit = easeInOutCubic(seg(t, 10.55, 11.0));

  // Editor glides slightly left when real phone enters at 5.8s
  const phoneStage = easeInOutCubic(seg(t, 5.8, 6.65));
  const editorWidth = lerp(1320, 1180, phoneStage);
  const editorHeight = lerp(742, 664, phoneStage);

  // Sequential 3-column spotlight inside editor (0.6–5.6s)
  const focusCol =
    t >= 0.8 && t < 2.2 ? 0 : t >= 2.2 && t < 4.1 ? 1 : t >= 4.1 && t < 5.7 ? 2 : -1;

  // Companion Paired Devices floating card (4.5–6.2s)
  const devCardIn =
    easeOutExpo(seg(t, 4.4, 5.0)) * (1 - easeOutCubic(seg(t, 5.9, 6.35)));

  // Safety highlight on phone "需确认" badge (7.4–10.5s)
  const dangerRingIn = easeOutBack(seg(t, 7.3, 7.9));
  const secFooterIn = easeOutExpo(seg(t, 7.8, 8.5));

  // Cursor clicks "测试" button in center column around 3.2s
  const curOp =
    easeOutCubic(seg(t, 2.5, 2.8)) * (1 - easeOutCubic(seg(t, 3.85, 4.15)));
  const curX = lerp(920, 1110, easeInOutCubic(seg(t, 2.6, 3.15)));
  const curY = lerp(520, 650, easeInOutCubic(seg(t, 2.6, 3.15)));
  const curRip = seg(t, 3.2, 3.65);

  return (
    <AbsoluteFill
      style={{
        fontFamily: FONT_SANS,
        opacity: 1 - exit,
        transform: `scale(${lerp(1, 0.96, exit).toFixed(4)})`,
      }}
    >
      <SceneHeader
        badge="自定指令"
        title="本机可视化编辑器 · 实时预览即改即用"
        pills={["按钮 / 开关 / 滑块", "高危动作二次确认"]}
        enterProgress={enter}
      />

      {/* Main Stage */}
      <div
        style={{
          position: "absolute",
          top: 178,
          left: 88,
          right: 88,
          height: 750,
          display: "flex",
          alignItems: "center",
          justifyContent: phoneStage > 0.01 ? "space-between" : "center",
        }}
      >
        {/* Desktop Web Editor Window */}
        <div
          style={{
            position: "relative",
            opacity: enter,
            transform: `translate3d(${lerp(0, -10, phoneStage).toFixed(1)}px, ${lerp(28, 0, enter).toFixed(1)}px, 0)`,
          }}
        >
          <WindowFrame
            width={editorWidth}
            height={editorHeight}
            title="HanDeck 本机配置编辑器 · http://127.0.0.1:5202/editor"
          >
            <Img
              src={staticFile("assets/editor-home.png")}
              style={{
                width: "100%",
                height: "100%",
                objectFit: "contain",
                backgroundColor: "#F8FAFC",
              }}
            />

            {/* Column 1 Focus: Left Card List */}
            {focusCol === 0 && (
              <div
                style={{
                  position: "absolute",
                  top: 52,
                  left: 12,
                  width: "16.5%",
                  bottom: 16,
                  borderRadius: 16,
                  border: `3px solid ${COLORS.miBlue}`,
                  background: "rgba(13, 132, 255, 0.06)",
                  boxShadow: "0 0 28px rgba(13, 132, 255, 0.25)",
                }}
              />
            )}

            {/* Column 2 Focus: Center Config & Test Button */}
            {focusCol === 1 && (
              <div
                style={{
                  position: "absolute",
                  top: 52,
                  left: "18.2%",
                  width: "56.5%",
                  bottom: 16,
                  borderRadius: 16,
                  border: `3px solid ${COLORS.miBlue}`,
                  background: "rgba(13, 132, 255, 0.04)",
                  boxShadow: "0 0 28px rgba(13, 132, 255, 0.25)",
                }}
              />
            )}

            {/* Column 3 Focus: Right Live Preview */}
            {focusCol === 2 && (
              <div
                style={{
                  position: "absolute",
                  top: 52,
                  right: 12,
                  width: "24%",
                  bottom: 16,
                  borderRadius: 16,
                  border: `3px solid ${COLORS.miGreen}`,
                  background: "rgba(0, 181, 120, 0.05)",
                  boxShadow: "0 0 28px rgba(0, 181, 120, 0.25)",
                }}
              />
            )}
          </WindowFrame>

          {/* Companion Floating Card: Paired Devices Management */}
          {devCardIn > 0.01 && (
            <div
              style={{
                position: "absolute",
                right: 26,
                bottom: 24,
                width: 390,
                borderRadius: 20,
                overflow: "hidden",
                background: "#FFFFFF",
                border: "1.5px solid rgba(15, 23, 42, 0.1)",
                boxShadow: "0 24px 54px rgba(15, 23, 42, 0.22)",
                opacity: devCardIn,
                transform: `translate3d(0, ${lerp(24, 0, devCardIn).toFixed(1)}px, 0)`,
              }}
            >
              <Img
                src={staticFile("assets/editor-devices.png")}
                style={{ width: "100%", height: "auto", display: "block" }}
              />
            </div>
          )}
        </div>

        {/* Right: Real Phone Custom Commands Page */}
        {phoneStage > 0.01 && (
          <div
            style={{
              position: "relative",
              opacity: phoneStage,
              transform: `translate3d(${lerp(80, 0, phoneStage).toFixed(1)}px, 0, 0)`,
            }}
          >
            <PhoneFrame width={366} height={730}>
              <Img
                src={staticFile("assets/client-custom.png")}
                style={{ width: "100%", height: "100%", objectFit: "cover" }}
              />

              {/* Red Highlight Ring around 高危动作「需确认」badges */}
              {t >= 7.25 && (
                <div
                  style={{
                    position: "absolute",
                    top: 196,
                    left: 16,
                    width: 152,
                    height: 112,
                    borderRadius: 20,
                    border: `3px solid ${COLORS.dangerRed}`,
                    boxShadow: "0 0 24px rgba(239, 68, 68, 0.38)",
                    opacity: clamp01(dangerRingIn),
                    transform: `scale(${lerp(0.92, 1, dangerRingIn).toFixed(3)})`,
                  }}
                />
              )}
              {t >= 7.45 && (
                <div
                  style={{
                    position: "absolute",
                    top: 192,
                    right: 14,
                    padding: "6px 14px",
                    borderRadius: 999,
                    background: COLORS.dangerRed,
                    color: "#FFFFFF",
                    fontSize: 13,
                    fontWeight: 700,
                    boxShadow: "0 8px 20px rgba(239, 68, 68, 0.4)",
                    opacity: clamp01(dangerRingIn),
                  }}
                >
                  高危防误触 · 二次确认
                </div>
              )}
            </PhoneFrame>
          </div>
        )}
      </div>

      {/* Bottom Security Protocol Pill (above subtitle bar) */}
      {t >= 7.75 && (
        <div
          style={{
            position: "absolute",
            bottom: 92,
            left: 88,
            display: "flex",
            alignItems: "center",
            gap: 12,
            padding: "12px 26px",
            borderRadius: 999,
            background: COLORS.shieldBg,
            border: `1.5px solid ${COLORS.shieldBorder}`,
            color: COLORS.shieldText,
            fontSize: 21,
            fontWeight: 700,
            boxShadow: "0 10px 26px -6px rgba(2, 132, 199, 0.18)",
            opacity: secFooterIn,
            transform: `translate3d(0, ${lerp(14, 0, secFooterIn).toFixed(1)}px, 0)`,
          }}
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
            <polyline points="9 12 11 14 15 10" />
          </svg>
          <span>网络仅传指令代号 · 底层命令留在本机</span>
        </div>
      )}

      <TapCursor x={curX} y={curY} opacity={curOp} ripple={curRip} />
    </AbsoluteFill>
  );
};
