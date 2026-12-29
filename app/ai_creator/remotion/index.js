// An original, silent, frame-driven storyboard. No network assets or user-supplied markup.
const React = require("react");
const {AbsoluteFill, Composition, getInputProps, registerRoot, useCurrentFrame, useVideoConfig} = require("remotion");
const h = React.createElement;
const fps = 24;
const number = n => String(n).padStart(2, "0");

function Horizon({time, width, height}) {
  const radius = Math.min(width, height) * 0.22;
  const x = width * (0.83 + 0.05 * Math.sin(time * 0.22));
  const y = height * (0.19 + 0.04 * Math.sin(time * 0.4));
  const contours = Array.from({length: 16}, (_, i) => {
    const edge = height * 0.77 + i * 13;
    const wave = 80 * Math.cos(time * 0.34 + i * 0.13);
    return h("path", {
      key: i, fill: "none", stroke: "#6EE9DA", strokeWidth: 1.5, opacity: 0.16,
      d: `M0 ${edge} C${width * 0.34} ${edge + wave} ${width * 0.68} ${edge - wave - 120} ${width} ${edge - 48}`,
    });
  });
  return h(AbsoluteFill, {
    style: {background: `radial-gradient(circle at ${x}px ${y}px, #914E38, #313555 38%, #10182C 74%)`},
  }, h("svg", {width, height},
    h("defs", null, h("linearGradient", {id: "sun", x1: "0%", y1: "0%", x2: "0%", y2: "100%"},
      h("stop", {offset: "0%", stopColor: "#FFDDA6"}),
      h("stop", {offset: "100%", stopColor: "#FD7C72", stopOpacity: 0}))),
    h("circle", {cx: x, cy: y, r: radius, fill: "url(#sun)", opacity: 0.86}),
    h("circle", {cx: x, cy: y, r: radius * 1.16, fill: "none", stroke: "#FFE2B4", opacity: 0.5}),
    contours),
  h(AbsoluteFill, {style: {background: "linear-gradient(110deg, #091429E6, #09142926)"}}));
}

function Story({title, shots, secondsPerShot}) {
  const frame = useCurrentFrame();
  const {durationInFrames, width, height} = useVideoConfig();
  const frames = secondsPerShot * fps;
  const index = Math.floor(frame / frames);
  const current = frame % frames;
  const shot = shots[index];
  const fade = Math.min(10, frames / 5);
  const enter = 1 - Math.pow(1 - Math.min(1, (current + 1) / fade), 3);
  const exit = index === shots.length - 1 ? 0 : Math.max(0, 1 - (frames - current) / fade);
  const pad = Math.round(Math.min(width, height) * 0.076);
  const bar = {position: "absolute", left: pad, right: pad, display: "flex", alignItems: "center", gap: 18};
  const fit = (text, max, area) => Math.min(max, Math.floor(Math.sqrt((width - 2 * pad) * height * area / text.length)));
  return h(AbsoluteFill, {style: {color: "#FFF9F0", fontFamily: "Arial, sans-serif"}},
    h(Horizon, {time: frame / fps, width, height}),
    h("div", {style: {...bar, top: pad, fontSize: 23}},
      h("span", {style: {background: "#82E5CF", width: 34, height: 5}}),
      h("span", {style: {whiteSpace: "nowrap", textOverflow: "ellipsis", overflow: "hidden"}}, title)),
    h(AbsoluteFill, {style: {
      justifyContent: "center", padding: pad, opacity: enter * (1 - exit), overflowWrap: "anywhere",
      transform: `translateY(${(1 - enter) * 28 - exit * 16}px)`, textShadow: "0 2px 8px #070E2180",
    }},
    h("div", {style: {color: "#82E5CF", fontSize: 22, letterSpacing: 4, fontWeight: 700}},
      "CẢNH " + number(index + 1)),
    h("div", {style: {
      margin: "20px 0", fontWeight: 700, fontSize: fit(shot.title, 84, 0.18),
      lineHeight: 1.16, letterSpacing: "-0.025em", textWrap: "balance",
    }}, shot.title),
    h("div", {style: {
      fontSize: fit(shot.text, 40, 0.29), lineHeight: 1.4, color: "#E6EAF4",
    }}, shot.text)),
    h("div", {style: {...bar, bottom: pad, fontSize: 22, fontVariantNumeric: "tabular-nums"}},
      h("span", null, number(index + 1)),
      h("div", {style: {height: 4, flex: 1, background: "#FFFFFF38"}},
        h("div", {style: {width: `${100 * (frame + 1) / durationInFrames}%`, height: "100%", background: "#82E5CF"}})),
      h("span", null, number(shots.length))));
}

function Root() {
  const props = getInputProps();
  return h(Composition, {
    id: "NovaCut", component: Story, fps, width: props.width, height: props.height,
    durationInFrames: fps * props.secondsPerShot * props.shots.length, defaultProps: props,
  });
}
registerRoot(Root);
