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
 * Segment 5 (00:47 – 00:54, 210 frames @ 30fps)
 * Command Community Hub:
 * Left: Community homepage showing OS/env filters + ready-made cards
 * Cursor clicks blue "一键导入" -> glowing blue card beam arcs into right-side phone -> imported confirmation card appears
 */
export const CommunityScene: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps; // 0 .. 7.0s

  const enter = easeOutExpo(seg(t, 0, 0.55));
  const exit = easeInOutCubic(seg(t, 6.55, 7.0));

  // Cursor moves to "一键导入" button on first card ("一键清空回收站") at ~2.0–3.0s
  const curMove = easeInOutCubic(seg(t, 1.5, 2.75));
  const curOp =
    easeOutCubic(seg(t, 1.3, 1.6)) * (1 - easeOutCubic(seg(t, 3.6, 3.95)));
  const curX = lerp(420, 616, curMove);
  const curY = lerp(690, 588, curMove);
  const curRip = seg(t, 2.85, 3.35);

  // Blue light card flies from "一键导入" (616, 588) to Phone center (1550, 520)
  const flyP = easeInOutCubic(seg(t, 3.15, 4.15));
  const showFly = t >= 3.15 && t <= 4.35;
  const flyX = lerp(616, 1550, flyP);
  const flyY = lerp(588, 520, flyP) - Math.sin(flyP * Math.PI) * 140;

  // Imported card pops into phone at 4.15s
  const importedPop = easeOutBack(seg(t, 4.15, 4.85));

  return (
    <AbsoluteFill
      style={{
        fontFamily: FONT_SANS,
        opacity: 1 - exit,
        transform: `scale(${lerp(1, 0.96, exit).toFixed(4)})`,
      }}
    >
      <SceneHeader
        badge="命令社区"
        title="命令社区 · 现成卡片一键导入"
        pills={["免登录浏览", "按系统与环境筛选"]}
        enterProgress={enter}
      />

      <div
        style={{
          position: "absolute",
          top: 185,
          left: 88,
          right: 88,
          height: 745,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 44,
        }}
      >
        {/* LEFT: Community Hub Browser Window */}
        <div
          style={{
            opacity: enter,
            transform: `translate3d(${lerp(-30, 0, enter).toFixed(1)}px, 0, 0)`,
          }}
        >
          <WindowFrame
            width={1180}
            height={720}
            title="HanDeck 命令社区 · 现成指令广场"
          >
            <Img
              src={staticFile("assets/community-home.png")}
              style={{
                width: "100%",
                height: "100%",
                objectFit: "contain",
                backgroundColor: "#F8FAFC",
              }}
            />
          </WindowFrame>
        </div>

        {/* RIGHT: Phone receiving imported card */}
        <div
          style={{
            opacity: enter,
            transform: `translate3d(${lerp(40, 0, enter).toFixed(1)}px, 0, 0)`,
          }}
        >
          <PhoneFrame width={366} height={730}>
            <Img
              src={staticFile("assets/client-custom.png")}
              style={{ width: "100%", height: "100%", objectFit: "cover" }}
            />

            {/* Newly Imported Card appearing in slot 5 */}
            {t >= 4.1 && (
              <div
                style={{
                  position: "absolute",
                  top: 344,
                  left: 18,
                  width: 152,
                  height: 112,
                  borderRadius: 20,
                  background: "#E8F3FF",
                  border: `2px solid ${COLORS.miBlue}`,
                  boxShadow: "0 14px 32px rgba(13, 132, 255, 0.24)",
                  padding: "12px 14px",
                  display: "flex",
                  flexDirection: "column",
                  justifyContent: "space-between",
                  opacity: clamp01(importedPop * 1.4),
                  transform: `scale(${lerp(0.75, 1, importedPop).toFixed(3)})`,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                  }}
                >
                  <div
                    style={{
                      width: 30,
                      height: 30,
                      borderRadius: 10,
                      background: COLORS.miBlue,
                      color: "#FFFFFF",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      fontSize: 15,
                      fontWeight: 800,
                    }}
                  >
                    ✓
                  </div>
                  <span
                    style={{
                      fontSize: 11,
                      fontWeight: 700,
                      color: COLORS.miBlue,
                      background: "#FFFFFF",
                      padding: "2px 8px",
                      borderRadius: 999,
                    }}
                  >
                    新导入
                  </span>
                </div>
                <div>
                  <div
                    style={{
                      fontSize: 14,
                      fontWeight: 800,
                      color: "#191B1F",
                    }}
                  >
                    一键清空回收站
                  </div>
                  <div
                    style={{
                      fontSize: 11,
                      color: "#64748B",
                      marginTop: 2,
                    }}
                  >
                    来自命令社区
                  </div>
                </div>
              </div>
            )}
          </PhoneFrame>
        </div>
      </div>

      {/* Flying Blue Light Card Arc */}
      {showFly && (
        <div
          style={{
            position: "absolute",
            left: 0,
            top: 0,
            zIndex: 60,
            pointerEvents: "none",
            transform: `translate3d(${(flyX - 110).toFixed(1)}px, ${(flyY - 34).toFixed(1)}px, 0) scale(${lerp(1.05, 0.65, flyP).toFixed(3)})`,
            opacity: 1 - easeOutCubic(seg(t, 4.05, 4.35)),
          }}
        >
          <div
            style={{
              padding: "14px 26px",
              borderRadius: 999,
              background: COLORS.brandGradient,
              color: "#FFFFFF",
              fontSize: 22,
              fontWeight: 700,
              boxShadow:
                "0 16px 40px rgba(37, 99, 235, 0.55), 0 0 32px rgba(56, 189, 248, 0.8)",
              whiteSpace: "nowrap",
            }}
          >
            ✦ 一键清空回收站
          </div>
        </div>
      )}

      <TapCursor x={curX} y={curY} opacity={curOp} ripple={curRip} />
    </AbsoluteFill>
  );
};
