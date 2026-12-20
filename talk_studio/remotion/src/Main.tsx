import React from "react";
import {
  AbsoluteFill,
  Audio,
  Img,
  OffthreadVideo,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export type Sub = {start: number; end: number; text: string};
export type Shot = {src: string; start: number; end: number};

export type MainProps = {
  videoSrc: string;
  fps: number;
  width: number;
  height: number;
  durationInFrames: number;
  subs: Sub[];
  title: string;
  ending: string;
  endingStart: number | null;
  shots: Shot[];
  bgm: string | null;
  bgmVolume: number;
  accent: string;
  style: {
    font: string;
    subSize: number;
    subColor: string;
    subOutline: string;
    subOutlineW: number;
    subY: number;
    titleSize: number;
    titleColor: string;
    titleOutline: string;
    titleY: number;
    endingSize: number;
  };
};

const CLAMP = {extrapolateLeft: "clamp", extrapolateRight: "clamp"} as const;

/* 逐句字幕：spring 弹入（缩放 + 上滑）+ 底线描边字 + 退场淡出 */
const Caption: React.FC<{sub: Sub; dur: number; s: MainProps["style"]; accent: string}> = ({sub, dur, s, accent}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const enter = spring({frame, fps, config: {damping: 13, stiffness: 220, mass: 0.55}});
  const scale = interpolate(enter, [0, 1], [0.82, 1]);
  const lift = interpolate(enter, [0, 1], [24, 0]);
  const opacity = Math.min(
    interpolate(frame, [0, 4], [0, 1], CLAMP),
    interpolate(frame, [dur - 5, dur], [1, 0], CLAMP),
  );
  const bar = interpolate(enter, [0, 1], [0.25, 1]);
  const stroke = Math.max(0, s.subOutlineW);
  return (
    <div
      style={{
        position: "absolute",
        top: `${s.subY}%`,
        left: 0,
        right: 0,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        transform: `translateY(-50%) translateY(${lift}px)`,
        opacity,
      }}
    >
      <div
        style={{
          transform: `scale(${scale})`,
          fontFamily: s.font,
          fontSize: s.subSize,
          fontWeight: 900,
          lineHeight: 1.22,
          letterSpacing: 1,
          textAlign: "center",
          color: s.subColor,
          WebkitTextStroke: `${stroke}px ${s.subOutline}`,
          paintOrder: "stroke fill",
          textShadow: "0 8px 26px rgba(0,0,0,0.55)",
          maxWidth: "88%",
          whiteSpace: "pre-wrap",
        }}
      >
        {sub.text}
      </div>
      <div
        style={{
          marginTop: 12,
          height: Math.max(4, Math.round(s.subSize * 0.09)),
          width: 180 * bar,
          borderRadius: 999,
          background: accent,
          opacity: 0.95,
        }}
      />
    </div>
  );
};

/* 顶部标题：开场从上方滑入，停留几秒后淡出 */
const TitleCard: React.FC<{text: string; dur: number; s: MainProps["style"]}> = ({text, dur, s}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const enter = spring({frame, fps, config: {damping: 16, stiffness: 180, mass: 0.6}});
  const y = interpolate(enter, [0, 1], [-46, 0]);
  const op = Math.min(
    interpolate(frame, [0, 5], [0, 1], CLAMP),
    interpolate(frame, [dur - 8, dur], [1, 0], CLAMP),
  );
  return (
    <div
      style={{
        position: "absolute",
        top: `${s.titleY}%`,
        left: 0,
        right: 0,
        display: "flex",
        justifyContent: "center",
        transform: `translateY(-50%) translateY(${y}px)`,
        opacity: op,
      }}
    >
      <div
        style={{
          fontFamily: s.font,
          fontSize: s.titleSize,
          fontWeight: 900,
          lineHeight: 1.18,
          color: s.titleColor,
          WebkitTextStroke: `${Math.max(2, Math.round(s.titleSize * 0.045))}px ${s.titleOutline}`,
          paintOrder: "stroke fill",
          textShadow: "0 6px 22px rgba(0,0,0,0.5)",
          textAlign: "center",
          maxWidth: "90%",
        }}
      >
        {text}
      </div>
    </div>
  );
};

/* 收尾大字：中心 overshoot 弹入 */
const EndingCard: React.FC<{text: string; dur: number; s: MainProps["style"]}> = ({text, dur, s}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const enter = spring({frame, fps, config: {damping: 9, stiffness: 120, mass: 0.7}});
  const scale = interpolate(enter, [0, 1], [0.55, 1]);
  const op = Math.min(
    interpolate(frame, [0, 5], [0, 1], CLAMP),
    interpolate(frame, [dur - 10, dur], [1, 0], CLAMP),
  );
  return (
    <AbsoluteFill style={{justifyContent: "center", alignItems: "center"}}>
      <div
        style={{
          transform: `scale(${scale})`,
          opacity: op,
          fontFamily: s.font,
          fontSize: s.endingSize,
          fontWeight: 900,
          letterSpacing: 6,
          color: s.titleColor,
          WebkitTextStroke: `${Math.max(3, Math.round(s.endingSize * 0.04))}px ${s.titleOutline}`,
          paintOrder: "stroke fill",
          textShadow: "0 10px 40px rgba(0,0,0,0.6)",
          textAlign: "center",
        }}
      >
        {text}
      </div>
    </AbsoluteFill>
  );
};

/* 配图空镜：淡入淡出覆盖在主视频上 */
const ShotLayer: React.FC<{src: string; dur: number}> = ({src, dur}) => {
  const frame = useCurrentFrame();
  const fade = Math.min(10, Math.max(2, Math.floor(dur / 6)));
  const op = Math.min(
    interpolate(frame, [0, fade], [0, 1], CLAMP),
    interpolate(frame, [dur - fade, dur], [1, 0], CLAMP),
  );
  return (
    <AbsoluteFill style={{opacity: op}}>
      <Img src={staticFile(src)} style={{width: "100%", height: "100%", objectFit: "cover"}} />
    </AbsoluteFill>
  );
};

export const Main: React.FC<MainProps> = (props) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const total = durationInFrames;
  const fadeIn = interpolate(frame, [0, 8], [1, 0], CLAMP);
  const fadeOut = interpolate(frame, [total - 10, total], [0, 1], CLAMP);
  const progress = (frame / Math.max(1, total - 1)) * 100;
  const titleDur = Math.min(total, Math.round(4.2 * fps));
  const endingFrom = props.endingStart != null ? Math.max(0, Math.round(props.endingStart * fps)) : null;
  const endingDur = endingFrom != null ? Math.max(1, total - endingFrom) : 0;

  const bgmFadeIn = Math.round(1.2 * fps);
  const bgmFadeOut = Math.round(2.4 * fps);

  return (
    <AbsoluteFill style={{backgroundColor: "#000"}}>
      <OffthreadVideo
        src={staticFile(props.videoSrc)}
        style={{width: "100%", height: "100%", objectFit: "cover"}}
      />

      {props.shots.map((s, i) => {
        const from = Math.max(0, Math.round(s.start * fps));
        const dur = Math.max(1, Math.round(s.end * fps) - from);
        return (
          <Sequence key={`shot-${i}`} from={from} durationInFrames={dur}>
            <ShotLayer src={s.src} dur={dur} />
          </Sequence>
        );
      })}

      {props.subs.map((sub, i) => {
        const from = Math.max(0, Math.round(sub.start * fps));
        const dur = Math.max(1, Math.round(sub.end * fps) - from);
        return (
          <Sequence key={`sub-${i}`} from={from} durationInFrames={dur}>
            <Caption sub={sub} dur={dur} s={props.style} accent={props.accent} />
          </Sequence>
        );
      })}

      {props.title ? (
        <Sequence from={0} durationInFrames={titleDur}>
          <TitleCard text={props.title} dur={titleDur} s={props.style} />
        </Sequence>
      ) : null}

      {props.ending && endingFrom != null ? (
        <Sequence from={endingFrom} durationInFrames={endingDur}>
          <EndingCard text={props.ending} dur={endingDur} s={props.style} />
        </Sequence>
      ) : null}

      {props.bgm ? (
        <Audio
          src={staticFile(props.bgm)}
          loop
          volume={(f) =>
            props.bgmVolume *
            Math.min(
              interpolate(f, [0, bgmFadeIn], [0, 1], CLAMP),
              interpolate(f, [total - bgmFadeOut, total], [1, 0], CLAMP),
            )
          }
        />
      ) : null}

      <div
        style={{
          position: "absolute",
          left: 0,
          bottom: 0,
          height: 6,
          width: `${progress}%`,
          background: props.accent,
          opacity: 0.92,
        }}
      />

      <AbsoluteFill style={{backgroundColor: "#000", opacity: Math.max(fadeIn, fadeOut)}} />
    </AbsoluteFill>
  );
};
