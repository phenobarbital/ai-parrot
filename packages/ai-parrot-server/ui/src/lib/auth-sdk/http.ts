import axios, { type AxiosInstance, type AxiosRequestConfig, type InternalAxiosRequestConfig } from "axios";

import type { AuthCore } from "./core";
import { ApiError } from "./errors";

const SENT = Symbol("auth-sent-token");
const RETRIED = "__parrotAuthRetried";

type RequestWithRetry = InternalAxiosRequestConfig & { [RETRIED]?: boolean; [SENT]?: string };

function safeCode(value: unknown): string | undefined {
	if (typeof value !== "string") return undefined;
	return /^[a-z0-9_-]{1,64}$/i.test(value) ? value : undefined;
}

function safeRaw(error: unknown): Record<string, number | string> | undefined {
	if (!error || typeof error !== "object") return undefined;
	const candidate = error as {
		code?: unknown;
		response?: { status?: unknown; data?: unknown };
	};
	const raw: Record<string, number | string> = {};
	const response = candidate.response;
	if (response && typeof response.status === "number" && Number.isFinite(response.status)) {
		raw.status = response.status;
		if (response.data && typeof response.data === "object" && !Array.isArray(response.data)) {
			const data = response.data as Record<string, unknown>;
			const code = safeCode(data.code);
			if (code) raw.code = code;
		}
	}
	const code = safeCode(candidate.code);
	if (code && !raw.code) raw.code = code;
	return Object.keys(raw).length > 0 ? raw : undefined;
}

function requestOrigin(config: AxiosRequestConfig): string | null {
	try {
		return new URL(config.url ?? "", typeof config.baseURL === "string" ? config.baseURL : undefined).origin;
	} catch {
		return null;
	}
}

function methodOf(config: AxiosRequestConfig): string {
	return (config.method ?? "get").toUpperCase();
}

function isSafeRetry(config: AxiosRequestConfig): boolean {
	return (methodOf(config) === "GET" || methodOf(config) === "HEAD") && config.responseType !== "stream";
}

function toApiError(error: unknown): ApiError {
	if (error instanceof ApiError) return error;
	const candidate = error as {
		code?: unknown;
		response?: { status?: unknown; data?: unknown };
	};
	const status = typeof candidate?.response?.status === "number" ? candidate.response.status : undefined;
	const responseData = candidate?.response?.data;
	const responseCode =
		responseData && typeof responseData === "object" && !Array.isArray(responseData)
			? safeCode((responseData as Record<string, unknown>).code)
			: undefined;
	const code = responseCode ?? safeCode(candidate?.code) ?? (status ? `http_${status}` : "network");
	return new ApiError("Authentication request failed.", code, status, safeRaw(error));
}

/** Create the origin-scoped Axios contract used by the standalone SDK. */
export function createAuthHttp(core: AuthCore): AxiosInstance {
	const instance = axios.create({
		adapter: "fetch",
		validateStatus: (status) => status >= 200 && status < 300,
	});

	instance.interceptors.request.use(async (requestConfig) => {
		// A foreign absolute URL is refused before it can start a sign-in.
		const early = requestOrigin(requestConfig);
		if (early && !core.allowedOrigins().includes(early)) {
			throw new ApiError("Authentication request failed.", "origin_not_allowed", undefined, {
				code: "origin_not_allowed",
			});
		}
		const credentials = core.current() ?? (await core.ready());
		if (!requestConfig.baseURL && credentials?.api_base) requestConfig.baseURL = credentials.api_base;
		const origin = requestOrigin(requestConfig);
		if (!origin || !core.allowedOrigins().includes(origin)) {
			throw new ApiError("Authentication request failed.", "origin_not_allowed", undefined, {
				code: "origin_not_allowed",
			});
		}
		(requestConfig as RequestWithRetry)[SENT] = credentials?.token;
		if (credentials?.token) {
			requestConfig.headers.set("Authorization", `${credentials.token_type} ${credentials.token}`);
		}
		return requestConfig;
	});

	instance.interceptors.response.use(
		(response) => response,
		async (error: unknown) => {
			const config = (error as { config?: RequestWithRetry; response?: { status?: number } }).config;
			const response = (error as { response?: { status?: number; data?: unknown } }).response;
			const status = response?.status;
			const responseCode =
				response?.data && typeof response.data === "object" && !Array.isArray(response.data)
					? safeCode((response.data as Record<string, unknown>).code)
					: undefined;
			const policyDenied =
				response?.data &&
				typeof response.data === "object" &&
				!Array.isArray(response.data) &&
				(!!(response.data as Record<string, unknown>).policy || !!responseCode?.startsWith("policy_"));
			if (config && status === 401 && !policyDenied) {
				const sent = config[SENT];
				// A late reply for a replaced credential must not discard the newer session.
				const current = core.current()?.token;
				const replaced = !!sent && !!current && current !== sent;
				if (!config[RETRIED] && isSafeRetry(config)) {
					config[RETRIED] = true;
					try {
						if (!replaced) await core.refresh();
						return instance.request(config);
					} catch {
						// Preserve the original HTTP status and safe metadata when refresh fails.
					}
				} else if (sent) {
					// Never replayed, but the rejected credential is dropped so that the next call signs in again.
					core.invalidate?.(sent);
				}
			}
			throw toApiError(error);
		},
	);

	return instance;
}

