import React from "react";
import {Composition} from "remotion";
import {Main, type MainProps} from "./Main";

const defaultProps: MainProps = {
  videoSrc: "input.mp4",
  fps: 30,
  width: 768,
  height: 1376,
  durationInFrames: 300,
  subs: [],
  title: "",
  ending: "",
  endingStart: null,
  shots: [],
  bgm: null,
  bgmVolume: 0.12,
  accent: "#ffe14d",
  style: {
    font: "Microsoft YaHei",
    subSize: 58,
    subColor: "#ffffff",
    subOutline: "#000000",
    subOutlineW: 3,
    subY: 72,
    titleSize: 70,
    titleColor: "#ffe14d",
    titleOutline: "#000000",
    titleY: 15,
    endingSize: 200,
  },
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="Main"
      component={Main}
      durationInFrames={defaultProps.durationInFrames}
      fps={defaultProps.fps}
      width={defaultProps.width}
      height={defaultProps.height}
      defaultProps={defaultProps}
      calculateMetadata={({props}) => {
        return {
          durationInFrames: props.durationInFrames,
          fps: props.fps,
          width: props.width,
          height: props.height,
        };
      }}
    />
  );
};
