import type { CSSProperties } from "react";

export const FPS = 30;
export const WIDTH = 1920;
export const HEIGHT = 1080;
export const TOTAL_DURATION_FRAMES = 60 * FPS; // 1800 frames = 60.0s

export const COLORS = {
  bgStage: "#F8FAFC",
  bgGridDot: "rgba(15, 23, 42, 0.08)",
  textPrimary: "#0F172A",
  textSecondary: "#475569",
  textMuted: "#94A3B8",
  brandBlue: "#0284C7",
  brandBlue2: "#2563EB",
  brandSky: "#38BDF8",
  brandCyan: "#06B6D4",
  miBlue: "#0D84FF",
  miOrange: "#FF6900",
  miGreen: "#00B578",
  dangerRed: "#EF4444",
  brandGradient: "linear-gradient(135deg, #0284C7 0%, #2563EB 100%)",
  cardBg: "rgba(255, 255, 255, 0.86)",
  cardStroke: "rgba(15, 23, 42, 0.06)",
  cardShadow:
    "0 24px 60px -15px rgba(15, 23, 42, 0.08), 0 8px 20px -8px rgba(2, 132, 199, 0.06)",
  pillBg: "rgba(255, 255, 255, 0.92)",
  pillBorder: "rgba(15, 23, 42, 0.08)",
  pillShadow: "0 10px 28px -6px rgba(15, 23, 42, 0.07)",
  shieldBg: "rgba(224, 242, 254, 0.85)",
  shieldBorder: "rgba(2, 132, 199, 0.28)",
  shieldText: "#0369A1",
  capsuleBg: "#111827",
  capsuleBorder: "rgba(255, 255, 255, 0.12)",
  capsuleShadow: "0 24px 50px -12px rgba(15, 23, 42, 0.35)",
  footerBg: "rgba(255, 255, 255, 0.82)",
  footerBorder: "rgba(15, 23, 42, 0.07)",
};

export const FONT_SANS =
  "'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";

export const GLASS_CARD: CSSProperties = {
  background: COLORS.cardBg,
  border: `1.5px solid ${COLORS.cardStroke}`,
  boxShadow: COLORS.cardShadow,
  backdropFilter: "blur(24px)",
};

// Deterministic math & easing utilities (matching handeck_16_9.html)
export const clamp01 = (v: number): number => Math.max(0, Math.min(1, v));
export const seg = (t: number, start: number, end: number): number =>
  clamp01((t - start) / (end - start));
export const lerp = (a: number, b: number, p: number): number =>
  a + (b - a) * p;

export const easeOutExpo = (p: number): number =>
  p >= 1 ? 1 : p <= 0 ? 0 : 1 - Math.pow(2, -10 * p);

export const easeOutCubic = (p: number): number =>
  1 - Math.pow(1 - clamp01(p), 3);

export const easeInOutCubic = (p: number): number => {
  const c = clamp01(p);
  return c < 0.5 ? 4 * c * c * c : 1 - Math.pow(-2 * c + 2, 3) / 2;
};

export const easeOutBack = (p: number): number => {
  const c = clamp01(p);
  const c1 = 1.45;
  const c3 = c1 + 1;
  return 1 + c3 * Math.pow(c - 1, 3) + c1 * Math.pow(c - 1, 2);
};
