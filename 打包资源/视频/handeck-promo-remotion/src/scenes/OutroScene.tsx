import React from "react";
import { AbsoluteFill, Img, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import {
  COLORS,
  FONT_SANS,
  GLASS_CARD,
  easeOutBack,
  easeOutCubic,
  easeOutExpo,
  lerp,
  seg,
} from "../theme";

/**
 * Segment 6 (00:54 – 01:00, 180 frames @ 30fps)
 * Brand Outro Lockup:
 * - Real HD Host & Client icons side by side
 * - "涵涵轻控 · HanDeck" / "免费 · 开源 · 无广告"
 * - Unified Windows (Microsoft Store) & Android/Source (GitHub) download capsules
 * - Calm breathing hold on last 1.2s (4.8–6.0s)
 */
export const OutroScene: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps; // 0 .. 6.0s

  const pIcons = easeOutBack(seg(t, 0.1, 0.85));
  const pTitle = easeOutExpo(seg(t, 0.35, 1.1));
  const pSub = easeOutCubic(seg(t, 0.65, 1.3));
  const pCapsules = easeOutExpo(seg(t, 0.95, 1.75));
  const pStar = easeOutBack(seg(t, 2.45, 3.15));
  const starSparkle = seg(t, 2.55, 3.35);
  const breathe = 0.5 + 0.5 * Math.sin(t * 2.6);

  return (
    <AbsoluteFill
      style={{
        fontFamily: FONT_SANS,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        paddingBottom: 68,
      }}
    >
      {/* Side-by-side Real HD Icons */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 34,
          marginBottom: 42,
          opacity: Math.min(1, pIcons * 1.4),
          transform: `translate3d(0, ${lerp(34, 0, pIcons).toFixed(1)}px, 0) scale(${lerp(0.86, 1, pIcons).toFixed(4)})`,
        }}
      >
        <div
          style={{
            width: 148,
            height: 148,
            borderRadius: 34,
            overflow: "hidden",
            boxShadow: `0 22px 54px -10px rgba(2, 132, 199, ${lerp(0.24, 0.38, breathe).toFixed(2)})`,
            border: "2px solid rgba(255, 255, 255, 0.9)",
          }}
        >
          <Img
            src={staticFile("assets/icon-host.png")}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        </div>

        {/* Subtle Connection Dot */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
          }}
        >
          {[0, 1, 2].map((i) => (
            <span
              key={i}
              style={{
                width: 9,
                height: 9,
                borderRadius: "50%",
                background: COLORS.brandBlue,
                opacity: 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * 4 - i * 0.9)),
              }}
            />
          ))}
        </div>

        <div
          style={{
            width: 148,
            height: 148,
            borderRadius: 34,
            overflow: "hidden",
            boxShadow: `0 22px 54px -10px rgba(37, 99, 235, ${lerp(0.24, 0.38, breathe).toFixed(2)})`,
            border: "2px solid rgba(255, 255, 255, 0.9)",
          }}
        >
          <Img
            src={staticFile("assets/icon-client.png")}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        </div>
      </div>

      {/* Brand Main Title */}
      <h1
        style={{
          margin: 0,
          fontSize: 96,
          fontWeight: 900,
          color: COLORS.textPrimary,
          letterSpacing: "0.02em",
          lineHeight: 1.1,
          marginBottom: 18,
          opacity: pTitle,
          transform: `translate3d(0, ${lerp(36, 0, pTitle).toFixed(1)}px, 0)`,
        }}
      >
        涵涵轻控 ·{" "}
        <span
          style={{
            background: COLORS.brandGradient,
            WebkitBackgroundClip: "text",
            WebkitTextFillColor: "transparent",
          }}
        >
          HanDeck
        </span>
      </h1>

      {/* Subtitle */}
      <div
        style={{
          fontSize: 38,
          fontWeight: 700,
          color: COLORS.textSecondary,
          letterSpacing: "0.14em",
          marginBottom: 62,
          opacity: pSub,
          transform: `translate3d(0, ${lerp(20, 0, pSub).toFixed(1)}px, 0)`,
        }}
      >
        免费 · 开源 · 无广告
      </div>

      {/* Unified Dual Download Capsules */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          gap: 32,
          opacity: pCapsules,
          transform: `translate3d(0, ${lerp(28, 0, pCapsules).toFixed(1)}px, 0)`,
        }}
      >
        {/* Windows: Microsoft Store */}
        <div
          style={{
            ...GLASS_CARD,
            display: "flex",
            alignItems: "center",
            gap: 22,
            padding: "24px 40px",
            borderRadius: 28,
            minWidth: 540,
          }}
        >
          <svg width="46" height="46" viewBox="0 0 24 24" fill="none" style={{ flexShrink: 0 }}>
            <rect x="1" y="1" width="10" height="10" rx="1.5" fill="#F25022" />
            <rect x="13" y="1" width="10" height="10" rx="1.5" fill="#7FBA00" />
            <rect x="1" y="13" width="10" height="10" rx="1.5" fill="#00A4EF" />
            <rect x="13" y="13" width="10" height="10" rx="1.5" fill="#FFB900" />
          </svg>
          <div style={{ textAlign: "left" }}>
            <div
              style={{
                fontSize: 20,
                fontWeight: 700,
                color: COLORS.brandBlue,
                marginBottom: 4,
              }}
            >
              Windows 端
            </div>
            <div
              style={{
                fontSize: 27,
                fontWeight: 800,
                color: COLORS.textPrimary,
              }}
            >
              Microsoft Store 搜索「涵涵轻控」
            </div>
          </div>
        </div>

        {/* Android & Source: GitHub */}
        <div
          style={{
            ...GLASS_CARD,
            display: "flex",
            alignItems: "center",
            gap: 22,
            padding: "24px 40px",
            borderRadius: 28,
            minWidth: 620,
          }}
        >
          <svg width="46" height="46" viewBox="0 0 24 24" fill={COLORS.textPrimary} style={{ flexShrink: 0 }}>
            <path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0 0 24 12c0-6.63-5.37-12-12-12z" />
          </svg>
          <div style={{ textAlign: "left" }}>
            <div
              style={{
                fontSize: 20,
                fontWeight: 700,
                color: COLORS.brandBlue,
                marginBottom: 4,
              }}
            >
              Android 端与源码
            </div>
            <div
              style={{
                fontSize: 27,
                fontWeight: 800,
                color: COLORS.textPrimary,
              }}
            >
              GitHub 搜索「涵涵轻控」或 lanzeweie/HanDesk
            </div>
          </div>
        </div>
      </div>

      {/* Star CTA Pill with Sparkle Animation */}
      <div
        style={{
          marginTop: 34,
          position: "relative",
          opacity: Math.min(1, pStar * 1.4),
          transform: `translate3d(0, ${lerp(24, 0, pStar).toFixed(1)}px, 0) scale(${lerp(0.84, 1, pStar).toFixed(4)})`,
        }}
      >
        {/* Expanding golden ring on pop */}
        {starSparkle > 0 && starSparkle < 1 && (
          <div
            style={{
              position: "absolute",
              inset: -8,
              borderRadius: 999,
              border: "2.5px solid #F59E0B",
              opacity: 1 - easeOutCubic(starSparkle),
              transform: `scale(${lerp(0.95, 1.18, easeOutCubic(starSparkle)).toFixed(3)})`,
              pointerEvents: "none",
            }}
          />
        )}
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 14,
            padding: "14px 34px",
            borderRadius: 999,
            background: "linear-gradient(135deg, #FFFBEB 0%, #FEF3C7 100%)",
            border: "1.5px solid rgba(245, 158, 11, 0.42)",
            boxShadow: `0 14px 36px -8px rgba(245, 158, 11, ${lerp(0.22, 0.36, breathe).toFixed(2)})`,
            color: "#B45309",
            fontSize: 27,
            fontWeight: 800,
            letterSpacing: "0.03em",
          }}
        >
          <svg
            width="30"
            height="30"
            viewBox="0 0 24 24"
            fill="#F59E0B"
            stroke="#D97706"
            strokeWidth="1.5"
            strokeLinejoin="round"
            style={{
              transform: `rotate(${(Math.sin(t * 5) * 6).toFixed(1)}deg) scale(${lerp(1, 1.1, breathe).toFixed(3)})`,
            }}
          >
            <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
          </svg>
          <span>顺便求求大家的 Star</span>
        </div>
      </div>
    </AbsoluteFill>
  );
};
