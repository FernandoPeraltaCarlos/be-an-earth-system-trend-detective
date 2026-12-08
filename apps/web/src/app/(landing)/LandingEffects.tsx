"use client";

import { useEffect } from "react";

const RAMP: ReadonlyArray<readonly [number, string]> = [
  [0.0, "#2b0a55"], [0.08, "#5a1799"], [0.18, "#0c0b5e"], [0.3, "#1a58b0"],
  [0.4, "#17a0a4"], [0.5, "#8dc63f"], [0.58, "#f4d21a"], [0.68, "#ff9a14"],
  [0.78, "#ee3b1c"], [0.88, "#c81224"], [1.0, "#6e0b2e"],
];

const VERT = `
  attribute vec2 aPos;
  void main() { gl_Position = vec4(aPos, 0.0, 1.0); }
`;

const FRAG = `
  #ifdef GL_FRAGMENT_PRECISION_HIGH
    precision highp float;
  #else
    precision mediump float;
  #endif

  uniform vec2  uRes;
  uniform float uTime;
  uniform vec2  uSeed;
  uniform float uBands;
  uniform sampler2D uLut;

  float hash(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
  }
  float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
    return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
               mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
  }
  float fbm(vec2 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 4; i++) {
      v += a * noise(p);
      p = p * 2.03 + vec2(17.1, 9.7);
      a *= 0.42;
    }
    return v;
  }
  float field(vec2 p) {
    float t = uTime;
    vec2 q = vec2(
      fbm(p + uSeed + vec2(0.0, t * 0.22)),
      fbm(p + uSeed + vec2(5.2, 1.3) - vec2(t * 0.18, 0.0))
    );
    return fbm(p + 1.7 * q + uSeed * 1.7 + vec2(t * 0.07, -t * 0.05));
  }
  vec3 band(float i) {
    float u = clamp((i + 0.5) / uBands, 0.0, 1.0);
    return texture2D(uLut, vec2(u, 0.5)).rgb;
  }
  void main() {
    float scale = 1.45;
    vec2 p = gl_FragCoord.xy / uRes.y * scale;
    float px = scale / uRes.y;

    float f0 = field(p);
    float fx = field(p + vec2(px, 0.0));
    float fy = field(p + vec2(0.0, px));

    float drift = 0.10 * sin(uTime * 0.7);
    float k = uBands / 0.56;
    float s0 = (f0 - 0.22 + drift * 0.56) * k;
    float sx = (fx - 0.22 + drift * 0.56) * k;
    float sy = (fy - 0.22 + drift * 0.56) * k;
    float g = max(length(vec2(sx - s0, sy - s0)), 1e-4);

    float fl = floor(s0);
    float fr = s0 - fl;
    vec3 c  = band(fl);
    c = mix(band(fl - 1.0), c, smoothstep(-0.75, 0.75, fr / g));
    c = mix(band(fl + 1.0), c, smoothstep(-0.75, 0.75, (1.0 - fr) / g));

    float ls = s0 * 0.5;
    float d  = abs(fract(ls + 0.5) - 0.5) * 2.0;
    float line = 1.0 - smoothstep(0.55, 1.35, d / g);
    c = mix(c, vec3(1.0), line * 0.82);

    gl_FragColor = vec4(c, 1.0);
  }
`;

const STAGE_MS = 4000;
const FADE_MS = 1200;

type Rain = {
  resize: () => void;
  start: () => void;
  stop: () => void;
  drawStatic: () => void;
  dispose: () => void;
};

type Heat = {
  resize: () => void;
  start: () => void;
  stop: () => void;
  dispose: () => void;
};

const rand = (a: number, b: number) => a + Math.random() * (b - a);

function buildLut(): Uint8Array {
  const stops: Array<readonly [number, readonly [number, number, number]]> = RAMP.map(([position, hex]) => [
    position,
    [1, 3, 5].map((index) => Number.parseInt(hex.slice(index, index + 2), 16)) as [number, number, number],
  ]);
  const data = new Uint8Array(256 * 4);
  for (let i = 0; i < 256; i++) {
    const t = i / 255;
    let j = 0;
    while (j < stops.length - 2 && t > stops[j + 1][0]) j++;
    const [p0, c0] = stops[j];
    const [p1, c1] = stops[j + 1];
    const mix = Math.min(1, Math.max(0, (t - p0) / (p1 - p0)));
    for (let k = 0; k < 3; k++) data[i * 4 + k] = Math.round(c0[k] + (c1[k] - c0[k]) * mix);
    data[i * 4 + 3] = 255;
  }
  return data;
}

function createRain(canvas: HTMLCanvasElement, host: HTMLElement): Rain | null {
  const candidate = canvas.getContext("2d");
  if (!candidate) return null;
  const ctx: CanvasRenderingContext2D = candidate;

  const config = {
    color: "190, 225, 255",
    baseAngle: 0.3,
    windRange: 0.1,
    windEase: 0.04,
    areaPerDrop: 6500,
    minDrops: 45,
    maxDrops: 240,
    layers: [
      { share: 0.5, speed: 520, len: [14, 28] as const, width: 0.8, alpha: 0.16 },
      { share: 0.32, speed: 820, len: [24, 46] as const, width: 1.1, alpha: 0.26 },
      { share: 0.18, speed: 1180, len: [42, 78] as const, width: 1.5, alpha: 0.38 },
    ],
  };

  let width = 0;
  let height = 0;
  let total = 0;
  let x = new Float32Array(0);
  let y = new Float32Array(0);
  let lengths = new Float32Array(0);
  let speeds = new Float32Array(0);
  let ranges: Array<[number, number]> = [];
  let wind = config.baseAngle;
  let windTarget = config.baseAngle;
  let rafId = 0;
  let lastTime = 0;

  function resize() {
    const box = host.getBoundingClientRect();
    width = Math.max(1, Math.round(box.width));
    height = Math.max(1, Math.round(box.height));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.lineCap = "round";

    const mobile = width < 640 ? 0.6 : 1;
    total = Math.round(Math.min(config.maxDrops, Math.max(config.minDrops, (width * height) / config.areaPerDrop)) * mobile);
    seed();
    if (!rafId) draw();
  }

  function seed() {
    x = new Float32Array(total);
    y = new Float32Array(total);
    lengths = new Float32Array(total);
    speeds = new Float32Array(total);
    ranges = [];
    let index = 0;
    config.layers.forEach((layer, layerIndex) => {
      const count = layerIndex === config.layers.length - 1 ? total - index : Math.round(total * layer.share);
      const start = index;
      for (let k = 0; k < count && index < total; k++, index++) {
        lengths[index] = rand(layer.len[0], layer.len[1]);
        speeds[index] = layer.speed * rand(0.85, 1.15);
        x[index] = rand(-height * 0.5, width + height * 0.5);
        y[index] = rand(-height * 0.2, height);
      }
      ranges.push([start, index]);
    });
  }

  function draw() {
    ctx.clearRect(0, 0, width, height);
    const sin = Math.sin(wind);
    const cos = Math.cos(wind);
    config.layers.forEach((layer, layerIndex) => {
      const [start, end] = ranges[layerIndex] ?? [0, 0];
      ctx.beginPath();
      for (let index = start; index < end; index++) {
        ctx.moveTo(x[index], y[index]);
        ctx.lineTo(x[index] + sin * lengths[index], y[index] - cos * lengths[index]);
      }
      ctx.lineWidth = layer.width;
      ctx.strokeStyle = `rgba(${config.color}, ${layer.alpha})`;
      ctx.stroke();
    });
  }

  function step(dt: number) {
    wind += (windTarget - wind) * config.windEase;
    const sin = Math.sin(wind);
    const cos = Math.cos(wind);
    for (let index = 0; index < total; index++) {
      const velocity = speeds[index] * dt;
      x[index] -= sin * velocity;
      y[index] += cos * velocity;
      if (y[index] - lengths[index] > height || x[index] + lengths[index] < -40) {
        y[index] = rand(-lengths[index] * 2, -lengths[index]);
        x[index] = rand(-height * 0.2, width + height * 0.6);
      }
    }
  }

  function frame(time: number) {
    const dt = Math.min((time - lastTime) / 1000, 0.05);
    lastTime = time;
    step(dt);
    draw();
    rafId = requestAnimationFrame(frame);
  }

  const onPointerMove = (event: PointerEvent) => {
    const box = host.getBoundingClientRect();
    const normalised = (event.clientX - box.left) / box.width - 0.5;
    windTarget = config.baseAngle + normalised * config.windRange * 2;
  };
  const onPointerLeave = () => {
    windTarget = config.baseAngle;
  };
  host.addEventListener("pointermove", onPointerMove, { passive: true });
  host.addEventListener("pointerleave", onPointerLeave, { passive: true });

  return {
    resize,
    start() {
      if (rafId) return;
      lastTime = performance.now();
      rafId = requestAnimationFrame(frame);
    },
    stop() {
      cancelAnimationFrame(rafId);
      rafId = 0;
    },
    drawStatic() {
      for (let index = 0; index < total; index++) y[index] = rand(0, height);
      draw();
    },
    dispose() {
      cancelAnimationFrame(rafId);
      rafId = 0;
      host.removeEventListener("pointermove", onPointerMove);
      host.removeEventListener("pointerleave", onPointerLeave);
    },
  };
}

function createHeat(canvas: HTMLCanvasElement, host: HTMLElement): Heat | null {
  const candidate = canvas.getContext("webgl", {
    alpha: false,
    antialias: false,
    powerPreference: "low-power",
  });
  if (!candidate) return null;
  const gl: WebGLRenderingContext = candidate;

  function compile(type: number, source: string): WebGLShader | null {
    const shader = gl.createShader(type);
    if (!shader) return null;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      console.warn("Heatmap shader error:", gl.getShaderInfoLog(shader));
      gl.deleteShader(shader);
      return null;
    }
    return shader;
  }

  const vertex = compile(gl.VERTEX_SHADER, VERT);
  const fragment = compile(gl.FRAGMENT_SHADER, FRAG);
  if (!vertex || !fragment) {
    if (vertex) gl.deleteShader(vertex);
    if (fragment) gl.deleteShader(fragment);
    return null;
  }

  const program = gl.createProgram();
  if (!program) {
    gl.deleteShader(vertex);
    gl.deleteShader(fragment);
    return null;
  }
  gl.attachShader(program, vertex);
  gl.attachShader(program, fragment);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    gl.deleteProgram(program);
    gl.deleteShader(vertex);
    gl.deleteShader(fragment);
    return null;
  }
  gl.useProgram(program);

  const buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const location = gl.getAttribLocation(program, "aPos");
  gl.enableVertexAttribArray(location);
  gl.vertexAttribPointer(location, 2, gl.FLOAT, false, 0, 0);

  const texture = gl.createTexture();
  gl.activeTexture(gl.TEXTURE0);
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 256, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, buildLut());
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);

  const uniforms = {
    res: gl.getUniformLocation(program, "uRes"),
    time: gl.getUniformLocation(program, "uTime"),
    seed: gl.getUniformLocation(program, "uSeed"),
    bands: gl.getUniformLocation(program, "uBands"),
    lut: gl.getUniformLocation(program, "uLut"),
  };
  gl.uniform1i(uniforms.lut, 0);
  gl.uniform1f(uniforms.bands, 22);

  const startedAt = performance.now();
  let rafId = 0;
  let seed = [rand(0, 60), rand(0, 60)];
  gl.uniform2f(uniforms.seed, seed[0], seed[1]);

  function resize() {
    const box = host.getBoundingClientRect();
    const scale = box.width < 640 ? 0.45 : 0.7;
    canvas.width = Math.max(2, Math.round(box.width * scale));
    canvas.height = Math.max(2, Math.round(box.height * scale));
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.uniform2f(uniforms.res, canvas.width, canvas.height);
    if (!rafId) render(performance.now());
  }

  function render(now: number) {
    gl.uniform1f(uniforms.time, (now - startedAt) / 1000);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  function frame(now: number) {
    render(now);
    rafId = requestAnimationFrame(frame);
  }

  return {
    resize,
    start() {
      if (rafId) return;
      seed = [rand(0, 60), rand(0, 60)];
      gl.uniform2f(uniforms.seed, seed[0], seed[1]);
      rafId = requestAnimationFrame(frame);
    },
    stop() {
      cancelAnimationFrame(rafId);
      rafId = 0;
    },
    dispose() {
      cancelAnimationFrame(rafId);
      rafId = 0;
      gl.deleteTexture(texture);
      gl.deleteBuffer(buffer);
      gl.deleteProgram(program);
      gl.deleteShader(vertex);
      gl.deleteShader(fragment);
    },
  };
}

export default function LandingEffects() {
  useEffect(() => {
    const hero = document.getElementById("home");
    const header = document.getElementById("site-header");
    const swapElement = document.getElementById("swap");
    const yearElement = document.getElementById("year");
    const rainCanvas = document.getElementById("rain");
    const heatCanvas = document.getElementById("heat");
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");

    document.documentElement.classList.add("js");

    const rain = hero && rainCanvas instanceof HTMLCanvasElement ? createRain(rainCanvas, hero) : null;
    const heat = hero && heatCanvas instanceof HTMLCanvasElement ? createHeat(heatCanvas, hero) : null;
    if (rain) document.documentElement.classList.add("js-rain");

    let stage: "rain" | "heat" = "rain";
    let active = false;
    let heroVisible = true;
    let cycleTimer = 0;
    let fadeTimer = 0;
    let wordTimer = 0;
    let resizeObserver: ResizeObserver | null = null;
    let heroObserver: IntersectionObserver | null = null;
    let headerObserver: IntersectionObserver | null = null;
    let revealObserver: IntersectionObserver | null = null;
    let sentinel: HTMLDivElement | null = null;

    const setWord = (text: string) => {
      if (!swapElement || swapElement.textContent === text) return;
      swapElement.classList.add("is-out");
      wordTimer = window.setTimeout(() => {
        swapElement.textContent = text;
        swapElement.classList.remove("is-out");
      }, 350);
    };

    const applyStage = (next: "rain" | "heat") => {
      if (!hero) return;
      stage = next;
      hero.dataset.stage = next;
      window.clearTimeout(fadeTimer);
      if (next === "heat") {
        heat?.start();
        setWord("temperature");
        fadeTimer = window.setTimeout(() => {
          if (stage === "heat") rain?.stop();
        }, FADE_MS);
      } else {
        rain?.start();
        setWord("rainfall");
        fadeTimer = window.setTimeout(() => {
          if (stage === "rain") heat?.stop();
        }, FADE_MS);
      }
    };

    const schedule = () => {
      window.clearTimeout(cycleTimer);
      cycleTimer = window.setTimeout(() => {
        applyStage(stage === "rain" ? "heat" : "rain");
        schedule();
      }, STAGE_MS);
    };

    const sync = () => {
      const shouldRun = heroVisible && !document.hidden && !motion.matches;
      if (shouldRun === active) return;
      active = shouldRun;
      if (active && rain) {
        (stage === "heat" && heat ? heat : rain).start();
        if (heat) schedule();
      } else {
        window.clearTimeout(cycleTimer);
        window.clearTimeout(fadeTimer);
        rain?.stop();
        heat?.stop();
      }
    };

    const onMotionChange = () => {
      if (motion.matches) {
        if (hero) hero.dataset.stage = "rain";
        stage = "rain";
        if (swapElement) swapElement.textContent = "rainfall";
        sync();
        rain?.drawStatic();
      } else {
        sync();
      }
    };

    if (hero && rain) {
      resizeObserver = new ResizeObserver(() => {
        rain.resize();
        heat?.resize();
        if (motion.matches) rain.drawStatic();
      });
      resizeObserver.observe(hero);
      heroObserver = new IntersectionObserver(([entry]) => {
        heroVisible = entry.isIntersecting;
        sync();
      }, { threshold: 0 });
      heroObserver.observe(hero);
      document.addEventListener("visibilitychange", sync);
      motion.addEventListener("change", onMotionChange);
      rain.resize();
      heat?.resize();
      if (motion.matches) rain.drawStatic();
      sync();
    }

    if (header) {
      sentinel = document.createElement("div");
      sentinel.style.cssText = "position:absolute;top:0;left:0;width:1px;height:48px;pointer-events:none";
      document.body.prepend(sentinel);
      headerObserver = new IntersectionObserver(([entry]) => {
        header.classList.toggle("is-scrolled", !entry.isIntersecting);
      });
      headerObserver.observe(sentinel);
    }

    const revealElements = Array.from(document.querySelectorAll<HTMLElement>(".reveal"));
    if ("IntersectionObserver" in window && revealElements.length) {
      revealObserver = new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            revealObserver?.unobserve(entry.target);
          }
        });
      }, { threshold: 0.15, rootMargin: "0px 0px -8% 0px" });
      revealElements.forEach((element) => revealObserver?.observe(element));
    } else {
      revealElements.forEach((element) => element.classList.add("is-visible"));
    }

    if (yearElement) yearElement.textContent = String(new Date().getFullYear());

    return () => {
      window.clearTimeout(cycleTimer);
      window.clearTimeout(fadeTimer);
      window.clearTimeout(wordTimer);
      document.removeEventListener("visibilitychange", sync);
      motion.removeEventListener("change", onMotionChange);
      resizeObserver?.disconnect();
      heroObserver?.disconnect();
      headerObserver?.disconnect();
      revealObserver?.disconnect();
      sentinel?.remove();
      rain?.dispose();
      heat?.dispose();
      revealElements.forEach((element) => element.classList.remove("is-visible"));
      header?.classList.remove("is-scrolled");
      document.documentElement.classList.remove("js", "js-rain");
    };
  }, []);

  return null;
}
