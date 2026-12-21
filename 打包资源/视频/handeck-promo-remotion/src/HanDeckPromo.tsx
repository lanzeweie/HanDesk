import React from "react";
import { Audio } from "@remotion/media";
import { AbsoluteFill, Sequence, staticFile, useVideoConfig } from "remotion";
import { AmbientStage } from "./components/AmbientStage";
import { SubtitleBar } from "./components/SharedUI";
import { BuiltinScene } from "./scenes/BuiltinScene";
import { CommunityScene } from "./scenes/CommunityScene";
import { ConnectScene } from "./scenes/ConnectScene";
import { CustomEditorScene } from "./scenes/CustomEditorScene";
import { IntroScene } from "./scenes/IntroScene";
import { OutroScene } from "./scenes/OutroScene";

const SFX_POP_FRAMES = [48, 56, 64, 72, 80, 146, 431, 578, 926, 1176, 1496];
const SFX_WHOOSH_FRAMES = [105, 390, 630, 1080, 1410, 1620];

export const HanDeckPromo: React.FC = () => {
  const { fps } = useVideoConfig();

  return (
    <AbsoluteFill>
      {/* Continuous 60s Ambient Stage */}
      <AmbientStage />

      {/* Segment 1: Intro (00:00 – 00:13 | 0 – 390) */}
      <Sequence name="Intro (00:00-00:13)" from={0} durationInFrames={13 * fps}>
        <IntroScene />
      </Sequence>

      {/* Segment 2: Connect & Pair (00:13 – 00:21 | 390 – 630) */}
      <Sequence name="Connect (00:13-00:21)" from={13 * fps} durationInFrames={8 * fps}>
        <ConnectScene />
      </Sequence>

      {/* Segment 3: Built-in Commands (00:21 – 00:36 | 630 – 1080) */}
      <Sequence name="Builtin (00:21-00:36)" from={21 * fps} durationInFrames={15 * fps}>
        <BuiltinScene />
      </Sequence>

      {/* Segment 4: Custom Commands & Editor (00:36 – 00:47 | 1080 – 1410) */}
      <Sequence name="CustomEditor (00:36-00:47)" from={36 * fps} durationInFrames={11 * fps}>
        <CustomEditorScene />
      </Sequence>

      {/* Segment 5: Command Community Hub (00:47 – 00:54 | 1410 – 1620) */}
      <Sequence name="Community (00:47-00:54)" from={47 * fps} durationInFrames={7 * fps}>
        <CommunityScene />
      </Sequence>

      {/* Segment 6: Brand Outro (00:54 – 01:00 | 1620 – 1800) */}
      <Sequence name="Outro (00:54-01:00)" from={54 * fps} durationInFrames={6 * fps}>
        <OutroScene />
      </Sequence>

      {/* Broadcast Subtitles */}
      <SubtitleBar />

      {/* Audio Layer: Ambient Tech BGM (ducks softly during VO) */}
      <Audio
        src={staticFile("audio/bgm.wav")}
        volume={(f) => {
          const sec = f / fps;
          // Higher during VO-free intro acts 2 & 3 (3.5s–13.0s)
          if (sec >= 3.6 && sec <= 12.8) return 0.42;
          return 0.22;
        }}
      />

      {/* Audio Layer: Voiceover Clips (synced to exact user VO durations) */}
      <Sequence name="配音 1 · 片头钩子" from={2} durationInFrames={112}>
        <Audio src={staticFile("audio/vo_1.mp3")} volume={1.0} />
      </Sequence>
      <Sequence name="配音 2 · 扫码秒连" from={394} durationInFrames={225}>
        <Audio src={staticFile("audio/vo_2.mp3")} volume={1.0} />
      </Sequence>
      <Sequence name="配音 3 · 内置命令" from={632} durationInFrames={446}>
        <Audio src={staticFile("audio/vo_3.mp3")} volume={1.0} />
      </Sequence>
      <Sequence name="配音 4 · 自定指令" from={1081} durationInFrames={332}>
        <Audio src={staticFile("audio/vo_4.mp3")} volume={1.0} />
      </Sequence>
      <Sequence name="配音 5 · 命令社区" from={1414} durationInFrames={195}>
        <Audio src={staticFile("audio/vo_5.mp3")} volume={1.0} />
      </Sequence>
      <Sequence name="配音 6 · 片尾引导" from={1623} durationInFrames={172}>
        <Audio src={staticFile("audio/vo_6.mp3")} volume={1.0} />
      </Sequence>

      {/* Audio Layer: Synchronized UI SFX */}
      {SFX_POP_FRAMES.map((f) => (
        <Sequence key={`pop-${f}`} from={f} durationInFrames={10}>
          <Audio src={staticFile("audio/sfx_pop.wav")} volume={0.45} />
        </Sequence>
      ))}
      {SFX_WHOOSH_FRAMES.map((f) => (
        <Sequence key={`whoosh-${f}`} from={f} durationInFrames={15}>
          <Audio src={staticFile("audio/sfx_whoosh.wav")} volume={0.35} />
        </Sequence>
      ))}
      <Sequence from={164} durationInFrames={22}>
        <Audio src={staticFile("audio/sfx_shimmer.wav")} volume={0.45} />
      </Sequence>
      <Sequence from={246} durationInFrames={40}>
        <Audio src={staticFile("audio/sfx_chime.wav")} volume={0.5} />
      </Sequence>
      <Sequence from={1536} durationInFrames={40}>
        <Audio src={staticFile("audio/sfx_chime.wav")} volume={0.42} />
      </Sequence>
      <Sequence name="音效 · Star 闪光" from={1694} durationInFrames={28}>
        <Audio src={staticFile("audio/sfx_star.wav")} volume={0.62} />
      </Sequence>
    </AbsoluteFill>
  );
};
