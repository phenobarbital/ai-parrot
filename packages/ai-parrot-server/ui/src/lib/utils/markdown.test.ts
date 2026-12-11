import { describe, expect, it } from "vitest";
import { markdownToHtml } from "./markdown";

describe("markdown sanitization", () => {
  it("preserves formatting while removing executable HTML", () => {
    const html = markdownToHtml(
      '**Safe** <img src="/image.png" onerror="alert(1)"><script>alert(2)</script>',
      { allowHtml: true },
    );
    const container = document.createElement("div");
    container.innerHTML = html;

    expect(container.querySelector("strong")?.textContent).toBe("Safe");
    expect(container.querySelector("img")?.getAttribute("src")).toBe("/image.png");
    expect(container.querySelector("[onerror], script")).toBeNull();
  });

  it("removes executable SVG content when SVG rendering is enabled", () => {
    const html = markdownToHtml(
      '```svg\n<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)">' +
        '<circle cx="5" cy="5" r="4"/><script>alert(2)</script></svg>\n```',
      { allowSvg: true },
    );
    const container = document.createElement("div");
    container.innerHTML = html;

    expect(container.querySelector("svg circle")).not.toBeNull();
    expect(container.querySelector("[onload], script")).toBeNull();
  });

  it("strips javascript URLs from markdown links", () => {
    const html = markdownToHtml('[link](javascript:alert%281%29)');
    const container = document.createElement("div");
    container.innerHTML = html;

    expect(container.querySelector("a")?.textContent).toBe("link");
    expect(container.querySelector("a")?.hasAttribute("href")).toBe(false);
  });
});
