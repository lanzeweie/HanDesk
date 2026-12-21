import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { COLORS, FONT_SANS, easeOutCubic, easeOutExpo, lerp, seg } from "../theme";

/** Signature glowing touch cursor from handeck_16_9.html */
export const TapCursor: React.FC<{
  x: number;
  y: number;
  opacity?: number;
  scale?: number;
  ripple?: number; // 0..1 active tap ripple
}> = ({ x, y, opacity = 1, scale = 1, ripple = 0 }) => {
  if (opacity <= 0.005) return null;
  return (
    <div
      style={{
        position: "absolute",
        left: 0,
        top: 0,
        width: 48,
        height: 48,
        marginLeft: -24,
        marginTop: -24,
        pointerEvents: "none",
        zIndex: 50,
        opacity,
        transform: `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0) scale(${scale.toFixed(3)})`,
      }}
    >
      {ripple > 0 && ripple < 1 && (
        <div
          style={{
            position: "absolute",
            inset: -6,
            borderRadius: "50%",
            border: `3.5px solid ${COLORS.brandSky}`,
            opacity: 1 - easeOutCubic(ripple),
            transform: `scale(${lerp(0.85, 2.2, easeOutCubic(ripple)).toFixed(3)})`,
          }}
        />
      )}
      <div
        style={{
          position: "absolute",
          inset: 0,
          borderRadius: "50%",
          background:
            "radial-gradient(circle, rgba(56, 189, 248, 0.95) 0%, rgba(37, 99, 235, 0.45) 55%, transparent 75%)",
          boxShadow: "0 0 28px rgba(56, 189, 248, 0.85)",
        }}
      />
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
  );
};

/** Unified Top Header for Product Demo Scenes (Scenes 2–5) */
export const SceneHeader: React.FC<{
  badge: string;
  title: string;
  pills?: string[];
  subtitle?: string;
  enterProgress?: number;
}> = ({ badge, title, pills = [], subtitle, enterProgress = 1 }) => {
  const p = easeOutExpo(enterProgress);
  return (
    <div
      style={{
        position: "absolute",
        top: 46,
        left: 88,
        right: 88,
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        zIndex: 20,
        fontFamily: FONT_SANS,
        opacity: p,
        transform: `translate3d(0, ${lerp(24, 0, p).toFixed(1)}px, 0)`,
      }}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
          <span
            style={{
              padding: "6px 16px",
              borderRadius: 999,
              background: COLORS.brandGradient,
              color: "#FFFFFF",
              fontSize: 20,
              fontWeight: 700,
              letterSpacing: "0.04em",
              boxShadow: "0 8px 20px -6px rgba(2, 132, 199, 0.45)",
            }}
          >
            {badge}
          </span>
          <h2
            style={{
              margin: 0,
              fontSize: 44,
              fontWeight: 800,
              color: COLORS.textPrimary,
              letterSpacing: "-0.02em",
              lineHeight: 1.15,
            }}
          >
            {title}
          </h2>
        </div>
        {subtitle && (
          <div
            style={{
              fontSize: 22,
              fontWeight: 500,
              color: COLORS.textSecondary,
              paddingLeft: 4,
            }}
          >
            {subtitle}
          </div>
        )}
      </div>

      {pills.length > 0 && (
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          {pills.map((text, idx) => (
            <div
              key={idx}
              style={{
                padding: "10px 22px",
                borderRadius: 999,
                background: COLORS.pillBg,
                border: `1.5px solid ${COLORS.pillBorder}`,
                boxShadow: COLORS.pillShadow,
                fontSize: 21,
                fontWeight: 600,
                color: COLORS.textSecondary,
                whiteSpace: "nowrap",
              }}
            >
              {text}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

/** Studio Phone Mockup Bezel */
export const PhoneFrame: React.FC<{
  width?: number;
  height?: number;
  dark?: boolean;
  children: React.ReactNode;
  style?: React.CSSProperties;
}> = ({ width = 370, height = 760, dark = false, children, style }) => {
  return (
    <div
      style={{
        width,
        height,
        borderRadius: 46,
        padding: 11,
        background: dark
          ? "linear-gradient(145deg, #1E293B 0%, #0F172A 100%)"
          : "linear-gradient(145deg, #FFFFFF 0%, #E2E8F0 100%)",
        boxShadow:
          "0 36px 80px -20px rgba(15, 23, 42, 0.24), 0 12px 28px -10px rgba(2, 132, 199, 0.14), inset 0 0 0 1.5px rgba(255,255,255,0.6)",
        position: "relative",
        boxSizing: "border-box",
        ...style,
      }}
    >
      <div
        style={{
          width: "100%",
          height: "100%",
          borderRadius: 36,
          overflow: "hidden",
          position: "relative",
          backgroundColor: dark ? "#0F1115" : "#F5F6F8",
        }}
      >
        {children}
      </div>
    </div>
  );
};

/** Studio Desktop Window Mockup */
export const WindowFrame: React.FC<{
  width: number;
  height: number;
  title?: string;
  children: React.ReactNode;
  style?: React.CSSProperties;
}> = ({ width, height, title, children, style }) => {
  return (
    <div
      style={{
        width,
        height,
        borderRadius: 24,
        background: "#FFFFFF",
        border: "1.5px solid rgba(15, 23, 42, 0.08)",
        boxShadow:
          "0 36px 80px -20px rgba(15, 23, 42, 0.18), 0 12px 28px -10px rgba(2, 132, 199, 0.10)",
        overflow: "hidden",
        display: "flex",
        flexDirection: "column",
        ...style,
      }}
    >
      {title && (
        <div
          style={{
            height: 40,
            background: "#F8FAFC",
            borderBottom: "1px solid rgba(15, 23, 42, 0.06)",
            display: "flex",
            alignItems: "center",
            padding: "0 18px",
            gap: 8,
            flexShrink: 0,
          }}
        >
          <span
            style={{
              width: 11,
              height: 11,
              borderRadius: "50%",
              background: "#F87171",
            }}
          />
          <span
            style={{
              width: 11,
              height: 11,
              borderRadius: "50%",
              background: "#FBBF24",
            }}
          />
          <span
            style={{
              width: 11,
              height: 11,
              borderRadius: "50%",
              background: "#34D399",
            }}
          />
          <span
            style={{
              marginLeft: 12,
              fontSize: 15,
              fontWeight: 600,
              color: COLORS.textMuted,
              fontFamily: FONT_SANS,
            }}
          >
            {title}
          </span>
        </div>
      )}
      <div style={{ flex: 1, position: "relative", overflow: "hidden" }}>
        {children}
      </div>
    </div>
  );
};

export interface SubtitleItem {
  startSec: number;
  endSec: number;
  text: string;
}

export const SUBTITLES: SubtitleItem[] = [
  { startSec: 0.15, endSec: 3.35, text: "躺在沙发或床上，手机一键轻控电脑。" },
  {
    startSec: 13.15,
    endSec: 17.5,
    text: "电脑端常驻托盘，右键扫码就能连，免账号、不走外网。",
  },
  { startSec: 17.55, endSec: 20.6, text: "多台电脑也能一键切换。" },
  {
    startSec: 21.07,
    endSec: 28.95,
    text: "主界面覆盖日常高频操作，整张卡片直接滑动调音量和亮度，电脑手机双向同步。",
  },
  {
    startSec: 29.05,
    endSec: 32.45,
    text: "切到触控板和 24 键快捷遥控，",
  },
  {
    startSec: 32.55,
    endSec: 35.85,
    text: "看片、切歌、发剪贴板，单手搞定。",
  },
  {
    startSec: 36.15,
    endSec: 42.2,
    text: "想加功能，打开本机可视化编辑器。选图标、填命令、右边实时预览，保存即同步。",
  },
  {
    startSec: 42.25,
    endSec: 46.5,
    text: "高危操作自带二次确认，安全省心。",
  },
  {
    startSec: 47.15,
    endSec: 53.5,
    text: "不想自己写，就去命令社区挑现成卡片，点一键导入，直接收进手机。",
  },
  {
    startSec: 54.15,
    endSec: 59.0,
    text: "涵涵轻控，免费开源无广告。微软商店与 GitHub 均可下载。",
  },
];

export const SubtitleBar: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const sec = frame / fps;

  const active = SUBTITLES.find((s) => sec >= s.startSec && sec <= s.endSec);
  if (!active) return null;

  const fadeIn = easeOutCubic(seg(sec, active.startSec, active.startSec + 0.18));
  const fadeOut =
    1 - easeOutCubic(seg(sec, active.endSec - 0.18, active.endSec));
  const opacity = Math.min(fadeIn, fadeOut);

  return (
    <div
      style={{
        position: "absolute",
        bottom: 28,
        left: 0,
        right: 0,
        display: "flex",
        justifyContent: "center",
        pointerEvents: "none",
        zIndex: 80,
        opacity,
        transform: `translate3d(0, ${lerp(10, 0, fadeIn).toFixed(1)}px, 0)`,
      }}
    >
      <div
        style={{
          padding: "12px 30px",
          borderRadius: 999,
          background: "rgba(15, 23, 42, 0.80)",
          border: "1px solid rgba(255, 255, 255, 0.14)",
          boxShadow: "0 14px 36px rgba(15, 23, 42, 0.24)",
          color: "#F8FAFC",
          fontFamily: FONT_SANS,
          fontSize: 26,
          fontWeight: 600,
          letterSpacing: "0.02em",
          maxWidth: 1480,
          textAlign: "center",
        }}
      >
        {active.text}
      </div>
    </div>
  );
};
