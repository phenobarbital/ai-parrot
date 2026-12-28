/** Parent-bridge protocol shared by the standalone SDK and its opted-in host. */
export const AUTH_REQUEST = "navigator:auth:token:request";
export const AUTH_TOKEN = "navigator:auth:token";
export const AUTH_DENIED = "navigator:auth:token:denied";
export const QUERY_NOT_FOUND = "navigator:query:not-found";
export const AUTH_BOOT_GLOBAL = "__TROC_AUTH_BOOT__";
export const AUTH_PROTOCOL_VERSION = 1;

export type AuthRequest = { type: typeof AUTH_REQUEST; v: typeof AUTH_PROTOCOL_VERSION; nonce: string };

export type AuthAgentInfo = { name: string | null; api_base: string };

export type AuthTokenReply = {
	type: typeof AUTH_TOKEN;
	v: typeof AUTH_PROTOCOL_VERSION;
	nonce: string;
	token: string;
	token_type: "Bearer";
	expires_at: number | null;
	api_base: string;
	agent: AuthAgentInfo;
};

export type AuthDenyReason = "not_enabled" | "no_session";

export type AuthDeniedReply = {
	type: typeof AUTH_DENIED;
	v: typeof AUTH_PROTOCOL_VERSION;
	nonce: string;
	reason: AuthDenyReason;
};

export type AuthReply = AuthTokenReply | AuthDeniedReply;

export type TrocAuthErrorCode =
	| "parent_timeout"
	| "no_session"
	| "not_enabled"
	| "no_provider"
	| "bad_reply"
	| "unauthorized"
	| "provider_locked"
	| "bad_grant"
	| "cancelled"
	| "unsupported_method";
