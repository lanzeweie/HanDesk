import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { COLORS } from "../theme";

const PARTICLES = Array.from({ length: 18 }, (_, i) => ({
  id: i,
  size: 6 + (i % 4) * 4,
  x: (i * 113 + 80) % 1840,
  y: (i * 197 + 60) % 1000,
  speed: 0.4 + (i % 5) * 0.18,
  phase: i * 1.1,
}));

export const AmbientStage: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const amb = (frame / fps) * 1000;

  const gridX = Math.sin(amb * 0.00025) * 18;
  const gridY = Math.cos(amb * 0.0002) * 14;

  const g1x = Math.sin(amb * 0.0004) * 50;
  const g1y = Math.cos(amb * 0.0003) * 40;
  const g2x = Math.cos(amb * 0.00035) * 60;
  const g2y = Math.sin(amb * 0.00045) * 40;
  const g3Op = 0.55 + Math.sin(amb * 0.0008) * 0.25;

  return (
    <AbsoluteFill
      style={{
        backgroundColor: COLORS.bgStage,
        overflow: "hidden",
      }}
    >
      {/* Dot Grid */}
      <div
        style={{
          position: "absolute",
          inset: -60,
          backgroundImage: `radial-gradient(${COLORS.bgGridDot} 2px, transparent 2px)`,
          backgroundSize: "44px 44px",
          transform: `translate3d(${gridX.toFixed(2)}px, ${gridY.toFixed(2)}px, 0)`,
        }}
      />

      {/* Glow 1 (Top-left Sky) */}
      <div
        style={{
          position: "absolute",
          width: 900,
          height: 900,
          borderRadius: "50%",
          filter: "blur(110px)",
          background:
            "radial-gradient(circle, rgba(56, 189, 248, 0.22) 0%, transparent 70%)",
          top: -260,
          left: -140,
          transform: `translate3d(${g1x.toFixed(2)}px, ${g1y.toFixed(2)}px, 0)`,
        }}
      />

      {/* Glow 2 (Bottom-right Royal Blue) */}
      <div
        style={{
          position: "absolute",
          width: 960,
          height: 960,
          borderRadius: "50%",
          filter: "blur(110px)",
          background:
            "radial-gradient(circle, rgba(37, 99, 235, 0.14) 0%, transparent 70%)",
          bottom: -320,
          right: -120,
          transform: `translate3d(${g2x.toFixed(2)}px, ${g2y.toFixed(2)}px, 0)`,
        }}
      />

      {/* Glow 3 (Center Cyan) */}
      <div
        style={{
          position: "absolute",
          width: 720,
          height: 720,
          borderRadius: "50%",
          filter: "blur(110px)",
          background:
            "radial-gradient(circle, rgba(14, 165, 233, 0.16) 0%, transparent 70%)",
          top: "50%",
          left: "50%",
          transform: "translate(-50%, -50%)",
          opacity: g3Op,
        }}
      />

      {/* Floating Subtle Particles */}
      {PARTICLES.map((p) => {
        const py = Math.sin(amb * 0.0008 * p.speed + p.phase) * 24;
        const px = Math.cos(amb * 0.0006 * p.speed + p.phase) * 18;
        const op = 0.12 + 0.14 * (0.5 + 0.5 * Math.sin(amb * 0.001 + p.phase));
        return (
          <div
            key={p.id}
            style={{
              position: "absolute",
              width: p.size,
              height: p.size,
              left: p.x,
              top: p.y,
              borderRadius: "50%",
              backgroundColor: COLORS.brandBlue,
              opacity: op,
              transform: `translate3d(${px.toFixed(2)}px, ${py.toFixed(2)}px, 0)`,
            }}
          />
        );
      })}
    </AbsoluteFill>
  );
};
