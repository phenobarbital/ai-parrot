import { afterEach, describe, expect, it, vi } from "vitest";

import { authStore } from "$lib/stores/auth.svelte";

import apiClient, {
  createApiClient,
  DEFAULT_API_TIMEOUT_MS,
  extractServerMessage,
} from "./http";

function rejectedResponse(config: unknown, status: number, data: unknown, statusText = ""): never {
  throw { config, response: { status, statusText, data } };
}

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

// Adapted verbatim from navigator-frontend-next's src/lib/api/http.test.ts
// (TASK-2527) — extractServerMessage's logic is unchanged from the source.
describe("extractServerMessage", () => {
  it("prefers data.error", () => {
    expect(extractServerMessage({ error: "boom" }, 500)).toBe("boom");
  });
  it("falls back to nested message.message", () => {
    expect(extractServerMessage({ message: { message: "nested" } }, 500)).toBe("nested");
  });
  it("accepts flat message string", () => {
    expect(extractServerMessage({ message: "flat" }, 500)).toBe("flat");
  });
  it("accepts detail (FastAPI/DRF)", () => {
    expect(extractServerMessage({ detail: "drf" }, 500)).toBe("drf");
  });
  it("falls back to HTTP status for null", () => {
    expect(extractServerMessage(null, 500)).toBe("HTTP 500");
  });
  it("falls back to HTTP status for empty object", () => {
    expect(extractServerMessage({}, 500)).toBe("HTTP 500");
  });
  it("handles FastAPI 422 detail array (first msg)", () => {
    expect(
      extractServerMessage(
        {
          detail: [
            { loc: ["body", "datasource"], msg: "field required", type: "value_error.missing" },
          ],
        },
        422,
      ),
    ).toBe("field required");
  });
  it("falls back for empty detail array", () => {
    expect(extractServerMessage({ detail: [] }, 422)).toBe("HTTP 422");
  });
});

describe("apiClient timeout", () => {
  it("defaults to 8 minutes (480,000 ms) on both singleton and scoped clients", () => {
    expect(DEFAULT_API_TIMEOUT_MS).toBe(480_000);
    expect(apiClient.defaults.timeout).toBe(480_000);
    const scoped = createApiClient("https://example.invalid");
    expect(scoped.defaults.timeout).toBe(480_000);
  });
});

describe("authenticated request preflight", () => {
  it("awaits one access-token renewal before dispatching the request", async () => {
    const client = createApiClient(window.location.origin);
    let finishRenewal!: (token: string | null) => void;
    const ensureAccessToken = vi
      .spyOn(authStore, "ensureAccessToken")
      .mockImplementation(() => new Promise((resolve) => (finishRenewal = resolve)));
    const adapter = vi.fn(async (requestConfig) => ({
      config: requestConfig,
      data: { ok: true },
      headers: {},
      status: 200,
      statusText: "OK",
    }));
    client.defaults.adapter = adapter;

    const request = client.get("/api/v1/private");
    await vi.waitFor(() => expect(ensureAccessToken).toHaveBeenCalledOnce());
    expect(adapter).not.toHaveBeenCalled();

    finishRenewal("renewed-token");
    await request;

    expect(adapter).toHaveBeenCalledOnce();
    expect(adapter.mock.calls[0][0].headers.Authorization).toBe("Bearer renewed-token");
  });

  it("keeps ordinary BasicAuth session bearer behavior", async () => {
    localStorage.setItem("ai_parrot_token", "basic-token");
    const client = createApiClient(window.location.origin);
    const adapter = vi.fn(async (requestConfig) => ({
      config: requestConfig,
      data: { ok: true },
      headers: {},
      status: 200,
      statusText: "OK",
    }));
    client.defaults.adapter = adapter;

    await client.get("/api/v1/private");

    expect(adapter.mock.calls[0][0].headers.Authorization).toBe("Bearer basic-token");
  });

  it("does not resolve or attach a bearer for a foreign request origin", async () => {
    const ensureAccessToken = vi.spyOn(authStore, "ensureAccessToken").mockResolvedValue("secret-token");
    const client = createApiClient(window.location.origin);
    const adapter = vi.fn(async (requestConfig) => ({
      config: requestConfig,
      data: { ok: true },
      headers: {},
      status: 200,
      statusText: "OK",
    }));
    client.defaults.adapter = adapter;

    await client.get("https://untrusted.example.test/private");

    expect(ensureAccessToken).not.toHaveBeenCalled();
    expect(adapter.mock.calls[0][0].headers.Authorization).toBeUndefined();
  });

  it("keeps policy denial visible without clearing authentication state", async () => {
    vi.spyOn(authStore, "ensureAccessToken").mockResolvedValue("current-token");
    const handle401 = vi.spyOn(authStore, "handle401").mockImplementation(() => undefined);
    const client = createApiClient(window.location.origin);
    const adapter = vi.fn(async (requestConfig) =>
      rejectedResponse(requestConfig, 401, { detail: "Policy denied access" }, "Unauthorized"),
    );
    client.defaults.adapter = adapter;

    await expect(client.get("/api/v1/restricted")).rejects.toMatchObject({
      code: "auth",
      message: "Policy denied access",
      status: 401,
    });
    expect(handle401).not.toHaveBeenCalled();
    expect(adapter).toHaveBeenCalledOnce();
  });

  it.each([
    ["POST", (client: ReturnType<typeof createApiClient>) => client.post("/api/v1/write", { value: "kept" })],
    [
      "stream",
      (client: ReturnType<typeof createApiClient>) => client.get("/api/v1/events", { responseType: "stream" }),
    ],
  ])("clears state once and never replays a failed %s request", async (_kind, request) => {
    vi.spyOn(authStore, "ensureAccessToken").mockResolvedValue("current-token");
    const handle401 = vi.spyOn(authStore, "handle401").mockImplementation(() => undefined);
    const client = createApiClient(window.location.origin);
    const adapter = vi.fn(async (requestConfig) => rejectedResponse(requestConfig, 401, { detail: "expired" }));
    client.defaults.adapter = adapter;

    await expect(request(client)).rejects.toMatchObject({ code: "auth", status: 401 });

    expect(handle401).toHaveBeenCalledOnce();
    expect(adapter).toHaveBeenCalledOnce();
  });
});
