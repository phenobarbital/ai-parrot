import { describe, expect, it } from "vitest";
import { installParrotAuth } from "./entry";

describe("Script installation", () => {
	it("reuses the first instance when the script is loaded twice", () => {
		const root = { location: window.location } as unknown as Window;
		const first = installParrotAuth(root, null);
		expect(installParrotAuth(root, null)).toBe(first);
		expect((root as unknown as { TrocAuth: unknown }).TrocAuth).toBe(first);
	});
});
