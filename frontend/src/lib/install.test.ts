/** The web manifest, the icon it and index.html name, and the tokens its
 *  colours come from have to agree, and nothing compiles them together. A
 *  renamed file or a retuned `--bg` fails here instead of in a browser. */

/// <reference types="node" />
// Node's fs, in this file alone (see tokens.test.ts): these are files the
// browser fetches, not modules the app imports.
import { existsSync, readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

const file = (path: string) => new URL(`../../${path}`, import.meta.url);
const html = readFileSync(file("index.html"), "utf8");
const stylesheet = readFileSync(file("src/index.css"), "utf8");
const manifest = JSON.parse(readFileSync(file("public/manifest.json"), "utf8")) as {
  name: string;
  short_name: string;
  start_url: string;
  display: string;
  theme_color: string;
  background_color: string;
  icons: { src: string; sizes: string; type: string }[];
};

function darkToken(name: string): string | undefined {
  const root = /:root\s*\{([^}]*)\}/.exec(stylesheet)?.[1] ?? "";
  return new RegExp(`--${name}:\\s*(#[0-9a-f]{6});`, "i").exec(root)?.[1];
}

const links = [...html.matchAll(/<link\b[^>]*>/g)].map((match) => match[0]);
const attr = (tag: string, name: string) => new RegExp(`\\b${name}="([^"]*)"`).exec(tag)?.[1];

describe("the web manifest", () => {
  it("names Serialbox and opens on Home", () => {
    expect(manifest).toMatchObject({
      name: "Serialbox",
      short_name: "Serialbox",
      start_url: "/",
      display: "standalone",
    });
  });

  it("takes its colours from the dark theme's background, the default theme", () => {
    expect(darkToken("bg")).toMatch(/^#[0-9a-f]{6}$/);
    expect(manifest.theme_color).toBe(darkToken("bg"));
    expect(manifest.background_color).toBe(darkToken("bg"));
  });

  it("names icons that exist", () => {
    expect(manifest.icons.length).toBeGreaterThan(0);
    for (const icon of manifest.icons) {
      expect(existsSync(file(`public${icon.src}`)), icon.src).toBe(true);
    }
  });
});

describe("index.html", () => {
  it("links the manifest as .json, which the bundled nginx has a type for", () => {
    const link = links.find((tag) => attr(tag, "rel") === "manifest");
    expect(link && attr(link, "href")).toBe("/manifest.json");
    expect(existsSync(file("public/manifest.json"))).toBe(true);
  });

  it("links a tab icon that exists", () => {
    const icons = links.filter((tag) => attr(tag, "rel") === "icon");
    expect(icons.length).toBeGreaterThan(0);
    for (const icon of icons) {
      expect(existsSync(file(`public${attr(icon, "href")}`)), attr(icon, "href")).toBe(true);
    }
  });

  it("is titled Serialbox", () => {
    expect(/<title>([^<]*)<\/title>/.exec(html)?.[1]).toBe("Serialbox");
  });
});
