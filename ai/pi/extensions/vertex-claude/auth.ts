/**
 * Google access tokens from an Application Default Credentials file, with no
 * dependency: `authorized_user` (gcloud login) refreshes through the OAuth
 * token endpoint, `service_account` signs a JWT with node:crypto.
 *
 * ceiling: other credential types (external_account, impersonated_service_account)
 * are refused with a message naming the type.
 * Upgrade trigger: when a machine here authenticates with workload identity
 * federation or impersonation.
 */

import { createSign } from "node:crypto";
import { readFileSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

export const CREDENTIALS_FIX =
	"Run `gcloud auth application-default login`, or set GOOGLE_APPLICATION_CREDENTIALS to a service-account key file.";

const SCOPE = "https://www.googleapis.com/auth/cloud-platform";
const TOKEN_URI = "https://oauth2.googleapis.com/token";
/** Refresh this long before the token's stated expiry. */
const EXPIRY_MARGIN_MS = 60_000;

export interface AdcFile {
	type?: string;
	project_id?: string;
	quota_project_id?: string;
	client_id?: string;
	client_secret?: string;
	refresh_token?: string;
	client_email?: string;
	private_key?: string;
	token_uri?: string;
}

export function defaultAdcPath(): string {
	return join(homedir(), ".config", "gcloud", "application_default_credentials.json");
}

/** The parsed credentials file, or undefined when absent or malformed. */
export function readAdc(path: string): AdcFile | undefined {
	try {
		const parsed: unknown = JSON.parse(readFileSync(path, "utf-8"));
		return typeof parsed === "object" && parsed !== null && !Array.isArray(parsed) ? (parsed as AdcFile) : undefined;
	} catch {
		return undefined;
	}
}

function b64url(value: string | Buffer): string {
	return Buffer.from(value).toString("base64url");
}

function serviceAccountAssertion(file: AdcFile, now: number): string {
	const header = b64url(JSON.stringify({ alg: "RS256", typ: "JWT" }));
	const claims = b64url(
		JSON.stringify({
			iss: file.client_email,
			scope: SCOPE,
			aud: file.token_uri ?? TOKEN_URI,
			iat: Math.floor(now / 1000),
			exp: Math.floor(now / 1000) + 3600,
		}),
	);
	const signature = createSign("RSA-SHA256").update(`${header}.${claims}`).sign(file.private_key as string);
	return `${header}.${claims}.${b64url(signature)}`;
}

function tokenRequest(file: AdcFile, now: number): { uri: string; body: URLSearchParams } {
	if (file.type === "authorized_user" && file.client_id && file.client_secret && file.refresh_token) {
		return {
			uri: TOKEN_URI,
			body: new URLSearchParams({
				grant_type: "refresh_token",
				client_id: file.client_id,
				client_secret: file.client_secret,
				refresh_token: file.refresh_token,
			}),
		};
	}
	if (file.type === "service_account" && file.client_email && file.private_key) {
		return {
			uri: file.token_uri ?? TOKEN_URI,
			body: new URLSearchParams({
				grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer",
				assertion: serviceAccountAssertion(file, now),
			}),
		};
	}
	throw new Error(`unsupported or incomplete credentials type ${JSON.stringify(file.type ?? "unknown")}`);
}

interface Cached {
	key: string;
	token: string;
	expiresAt: number;
}

/** Fetches a bearer token for a credentials file, caching it per file version. */
export function createTokenSource(fetchImpl: typeof fetch = fetch, clock: () => number = Date.now) {
	let cached: Cached | undefined;
	return async (path: string, signal?: AbortSignal): Promise<string> => {
		let mtime: number;
		try {
			mtime = statSync(path).mtimeMs;
		} catch {
			throw new Error(`Vertex AI credentials file ${path} not found. ${CREDENTIALS_FIX}`);
		}
		const key = `${path}\0${mtime}`;
		if (cached?.key === key && cached.expiresAt - EXPIRY_MARGIN_MS > clock()) return cached.token;

		try {
			const file = readAdc(path);
			if (!file) throw new Error("not a JSON credentials file");
			const { uri, body } = tokenRequest(file, clock());
			const response = await fetchImpl(uri, { method: "POST", body, signal });
			if (!response.ok) throw new Error(`token endpoint answered ${response.status}: ${await response.text()}`);
			const parsed = (await response.json()) as { access_token?: string; expires_in?: number };
			if (!parsed.access_token) throw new Error("token endpoint returned no access_token");
			cached = { key, token: parsed.access_token, expiresAt: clock() + (parsed.expires_in ?? 3600) * 1000 };
			return cached.token;
		} catch (error) {
			if (signal?.aborted) throw error;
			const reason = error instanceof Error ? error.message : String(error);
			throw new Error(`Could not get a Google access token from ${path}: ${reason}\n${CREDENTIALS_FIX}`);
		}
	};
}
