/**
 * Fetch adapter between pi-ai's Anthropic transport and Vertex AI.
 *
 * The Anthropic SDK posts to `{baseUrl}/v1/messages`. Vertex serves the same API
 * at a per-model URL, wants the model in that URL rather than the body, and
 * requires `anthropic_version`. This does only that re-addressing. A request it
 * cannot route gets an Anthropic-shaped 400 rather than a throw, which the SDK
 * would wrap as a retryable "Connection error.".
 */

import { streamUrl } from "./location.ts";

const MESSAGES_PATH = "/v1/messages";
const ANTHROPIC_VERSION = "vertex-2023-10-16";

function badRequest(message: string): Response {
	return new Response(
		JSON.stringify({ type: "error", error: { type: "invalid_request_error", message: `vertex-claude: ${message}` } }),
		{ status: 400, headers: { "content-type": "application/json" } },
	);
}

export function createVertexFetch(options: { projectId: string; fetch?: typeof globalThis.fetch; env?: Record<string, string | undefined> }): typeof globalThis.fetch {
	return async (input, init) => {
		let pathname: string;
		try {
			pathname = new URL(input instanceof Request ? input.url : String(input)).pathname;
		} catch {
			return badRequest("request URL is not absolute");
		}
		if (pathname !== MESSAGES_PATH) return badRequest(`unexpected request path ${pathname}`);
		if (typeof init?.body !== "string") return badRequest("request body is not a JSON string");
		let parsed: unknown;
		try {
			parsed = JSON.parse(init.body);
		} catch {
			return badRequest("request body is not valid JSON");
		}
		if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return badRequest("request body is not a JSON object");
		const { model, ...body } = parsed as Record<string, unknown>;
		if (typeof model !== "string" || model.length === 0) return badRequest("request body has no model");

		const headers = new Headers(init.headers);
		// The SDK's placeholder key; Vertex authenticates with the bearer token.
		headers.delete("x-api-key");

		let url: string;
		try {
			url = streamUrl(options.projectId, model, options.env);
		} catch (error) {
			return badRequest(error instanceof Error ? error.message : String(error));
		}
		// Looked up per request so a global fetch swapped in later is honoured.
		const send = options.fetch ?? globalThis.fetch;
		return send(url, { ...init, headers, body: JSON.stringify({ ...body, anthropic_version: ANTHROPIC_VERSION }) });
	};
}
