// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { listQuerySlugs } from "./agenttalk-widget";

describe("listQuerySlugs", () => {
  it("extracts the dataset from the Verizon report", () => {
    const html = readFileSync(resolve(__dirname,
      "../../../../../../examples/auth_ui/verizon_visits_executive_narrative.html"), "utf8");
    expect(listQuerySlugs(html)).toEqual(["verizon_visits_analysis_html"]);
  });

  it("returns unique literal slugs across scripts in source order", () => {
    const html = [
      '<p>ParrotAuth.query("prose")</p>',
      '<script src="/other.js">ParrotAuth.query("external")</script>',
      '<script type="application/json">{"slug":"unused"}</script>',
      '<script>// ParrotAuth.query("comment")',
      'throw new Error("scripts must never run");',
      'const text = "ParrotAuth.query(\'example\')";',
      'if (enabled) window.ParrotAuth?.query("sales", { month });',
      'other.query("other"); ParrotAuth.query(prefix + suffix);',
      'ParrotAuth.query(`dynamic-${month}`);',
      '</script><script type="module">',
      'await TrocAuth.query(`visits`); globalThis.ParrotAuth.query("sales");</script>',
    ].join("\n");
    expect(listQuerySlugs(html)).toEqual(["sales", "visits"]);
    expect(listQuerySlugs(new DOMParser().parseFromString(html, "text/html"))).toEqual(["sales", "visits"]);
  });

  it("reads the current document by default", () => {
    const script = document.createElement("script");
    document.head.append(script);
    try {
      script.textContent = 'ParrotAuth.query("current")';
      expect(listQuerySlugs()).toEqual(["current"]);
    } finally {
      script.remove();
    }
  });
});
