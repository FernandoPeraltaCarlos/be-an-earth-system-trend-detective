import assert from "node:assert/strict";
import test, { after } from "node:test";
import fs from "node:fs";
import path from "node:path";
import Module, { createRequire } from "node:module";
import ts from "typescript";
import React, { act } from "react";
import { JSDOM } from "jsdom";

// DOM unit test only: no browser process, screenshots, site navigation or model calls.
const dom = new JSDOM("<!doctype html><html><body></body></html>", { pretendToBeVisual: true });
for (const key of ["window", "document", "HTMLElement", "SVGElement", "Element", "Node", "navigator",
  "getComputedStyle", "requestAnimationFrame", "cancelAnimationFrame"]) {
  Object.defineProperty(globalThis, key, { configurable: true, value:
    typeof dom.window[key] === "function" && ["getComputedStyle", "requestAnimationFrame", "cancelAnimationFrame"].includes(key)
      ? dom.window[key].bind(dom.window) : dom.window[key] });
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
globalThis.ResizeObserver = class {
  constructor(callback) { this.callback = callback; }
  observe(target) { this.callback([{ target, contentRect: { width: 350, height: 220 } }]); }
  unobserve() {}
  disconnect() {}
};
dom.window.HTMLElement.prototype.getBoundingClientRect = function () {
  const width = this.tagName === "SPAN" ? Math.max(6, this.textContent.length * 6) : 350;
  return { x: 0, y: 0, left: 0, top: 0, right: width, bottom: 220, width, height: 220, toJSON() {} };
};
const loadModule = createRequire(import.meta.url);
const { createRoot } = loadModule("react-dom/client");
// Compile our TSX (and the local modules it imports) in memory; only CSS modules are stubbed.
const compiledModules = new Map();
function loadSource(filename) {
  if (compiledModules.has(filename)) return compiledModules.get(filename).exports;
  const compiled = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
  }).outputText;
  const sourceModule = new Module(filename);
  compiledModules.set(filename, sourceModule);
  sourceModule.paths = Module._nodeModulePaths(process.cwd());
  sourceModule.require = name => {
    if (name.endsWith(".module.css")) {
      return { __esModule: true, default: new Proxy({}, { get: (_object, key) => String(key) }) };
    }
    if (name.startsWith(".")) {
      const base = path.resolve(path.dirname(filename), name);
      const local = [".tsx", ".ts"].map(ext => base + ext).find(candidate => fs.existsSync(candidate));
      if (local) return loadSource(local);
    }
    return loadModule(name);
  };
  sourceModule._compile(compiled, filename);
  return sourceModule.exports;
}
const ChatChart = loadSource(path.resolve("src/components/ChatChart.tsx")).default;
after(() => dom.window.close());

for (const [variable, units, kind, color] of [
  ["temperature", "°C", "line", "#dd361c"],
  ["precipitation", "mm", "bar", "#0d4aa3"],
]) {
  test(`native ${variable} chart draws real Recharts SVG and accessible data in a DOM unit test`, async () => {
    const container = document.createElement("div");
    document.body.append(container);
    const root = createRoot(container);
    try {
      await act(async () => root.render(React.createElement(ChatChart, { chart: {
        id: "test", variable, units, kind, title: `${variable} chart`,
        source: "NASA project backend", product: "NASA product",
        period: "2024", location: "Test cell", retrievedAt: "2026-11-15T19:00:00Z",
        warnings: ["Backend coverage warning."],
        points: [{ label: "2024-01-01", value: 11.9326171875, quality: "final" },
          { label: "2024-02-01", value: null, quality: "missing" }],
      } })));
      assert.ok(container.querySelector("svg"), "Recharts must draw SVG, not ASCII or an image.");
      assert.ok(container.innerHTML.includes(color));
      assert.ok(container.textContent.includes("11.9326171875"));
      assert.ok(container.textContent.includes("Missing"));
      assert.ok(container.textContent.includes("Backend coverage warning."));
      assert.ok(container.textContent.includes("NASA project backend"));
      assert.ok(container.textContent.includes("View backend data"));
      assert.equal(container.querySelector("img"), null);
      assert.ok(container.querySelector(kind === "bar" ? ".recharts-rectangle" : ".recharts-dot"));
    } finally {
      await act(async () => root.unmount());
      container.remove();
    }
  });
}
