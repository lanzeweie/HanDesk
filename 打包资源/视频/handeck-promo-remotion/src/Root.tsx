import React from "react";
import { Composition } from "remotion";
import { HanDeckPromo } from "./HanDeckPromo";
import { FPS, HEIGHT, TOTAL_DURATION_FRAMES, WIDTH } from "./theme";

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="HanDeckPromo"
        component={HanDeckPromo}
        durationInFrames={TOTAL_DURATION_FRAMES}
        fps={FPS}
        width={WIDTH}
        height={HEIGHT}
      />
    </>
  );
};
