/** FEAT-1069 — the approval tab: what its query may carry and where it continues. */
import { federatedLoginUrl } from "./device-client";
import type { AuthMethod, ResolvedAuthConfig } from "./types";

/** The verification context of the approval tab: a public user code and, optionally, a provider. */
export interface DeviceApproval {
  userCode: string;
  provider: "azure" | "adfs" | null;
}

const USER_CODE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,30}[A-Za-z0-9])?$/;

/**
 * Parse a single public user code and optional enabled provider. Duplicates and invalid values are
 * refused; every other parameter is ignored, so the query can never choose a destination.
 */
export function parseDeviceApproval(search: string, methods: AuthMethod[]): DeviceApproval | null {
  const params = new URLSearchParams(search);
  const codes = params.getAll("user_code");
  const providers = params.getAll("provider");
  if (codes.length !== 1 || providers.length > 1 || !USER_CODE.test(codes[0])) return null;
  if (providers.length === 0) return { userCode: codes[0], provider: null };
  const provider = providers[0];
  if ((provider !== "azure" && provider !== "adfs") || !methods.includes(provider)) return null;
  return { userCode: codes[0], provider };
}

/** Fixed auth-origin continuation; upstream session and consent remain authoritative. */
export function approvalUrl(config: ResolvedAuthConfig, approval: DeviceApproval): URL {
  if (approval.provider) return federatedLoginUrl(config.authBase, approval.provider, approval.userCode);
  const url = new URL(`${config.authBase}/oauth2/device`);
  url.searchParams.set("user_code", approval.userCode);
  return url;
}
