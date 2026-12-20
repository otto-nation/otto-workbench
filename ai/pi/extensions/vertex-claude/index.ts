/**
 * `google-vertex-claude`: Claude through Vertex AI, in every pi session on this
 * machine. Pi ships Gemini on Vertex but no Anthropic-on-Vertex provider, and
 * the workbench's model tiers name Claude models under this provider id.
 *
 * Everything Anthropic-specific (message conversion, thinking replay, SSE,
 * retries, cost) is pi-ai's Anthropic Messages transport. This extension owns
 * the model list, the credentials, and re-addressing the request to Vertex's
 * `:streamRawPredict` URL (fetch.ts).
 *
 * Auth is ambient, with no login: a Google credentials file and a project.
 */

import { homedir } from "node:os";
import {
	type Api,
	type AuthContext,
	createAssistantMessageEventStream,
	createProvider,
	type Model,
	type ProviderStreams,
} from "@earendil-works/pi-ai";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { CREDENTIALS_FIX, createTokenSource, defaultAdcPath, readAdc } from "./auth.ts";
import { createVertexFetch } from "./fetch.ts";
import { claudeModels } from "./models.ts";

export const PROVIDER_ID = "google-vertex-claude";
const PLACEHOLDER_BASE_URL = "https://vertex-claude.invalid";
const PLACEHOLDER_API_KEY = "vertex";
/** pi keys thinking replay and cache safety on this literal api id. */
const API = "anthropic-messages";
/** The Anthropic Vertex SDK retried twice; pi's own default is none. */
const DEFAULT_MAX_RETRIES = 2;

const CREDENTIALS_ENV = "GOOGLE_APPLICATION_CREDENTIALS";
const PROJECT_ENVS = ["GOOGLE_CLOUD_PROJECT", "GCLOUD_PROJECT", "ANTHROPIC_VERTEX_PROJECT_ID"] as const;
const QUOTA_PROJECT_ENV = "GOOGLE_CLOUD_QUOTA_PROJECT";

interface Target {
	credentialsPath: string;
	projectId: string;
}

function expandHome(path: string): string {
	return path === "~" || path.startsWith("~/") ? homedir() + path.slice(1) : path;
}

/** The credentials file and project, or undefined when either is missing. Files and env only. */
async function resolveTarget(ctx: AuthContext): Promise<Target | undefined> {
	const credentialsPath = expandHome((await ctx.env(CREDENTIALS_ENV)) || defaultAdcPath());
	if (!(await ctx.fileExists(credentialsPath))) return undefined;
	let projectId: string | undefined;
	for (const name of PROJECT_ENVS) {
		projectId ||= (await ctx.env(name)) || undefined;
	}
	const adc = readAdc(credentialsPath);
	projectId ||= adc?.project_id || adc?.quota_project_id;
	return projectId ? { credentialsPath, projectId } : undefined;
}

const NOT_CONFIGURED = `Vertex AI needs Google credentials and a project ID. ${CREDENTIALS_FIX} Set the project with GOOGLE_CLOUD_PROJECT.`;

function failure(model: Model<Api>, message: string, aborted: boolean) {
	return {
		role: "assistant" as const,
		content: [],
		api: model.api,
		provider: model.provider,
		model: model.id,
		usage: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } },
		stopReason: aborted ? ("aborted" as const) : ("error" as const),
		errorMessage: message,
		timestamp: Date.now(),
	};
}

type StreamFn = ProviderStreams["stream"] | ProviderStreams["streamSimple"];

/**
 * Wraps one of pi-ai's Anthropic transport entry points. `stream` and
 * `streamSimple` take different option sets, so each is wrapped rather than one
 * standing in for the other.
 */
function withVertex<F extends StreamFn>(streamAnthropic: F, token: ReturnType<typeof createTokenSource>): F {
	const wrapped = (model: Model<Api>, context: Parameters<F>[1], options?: Parameters<F>[2]) => {
		const stream = createAssistantMessageEventStream();
		void (async () => {
			try {
				// Pi resolves the target through this provider's auth and hands it back as options.env.
				const credentialsPath = expandHome(options?.env?.[CREDENTIALS_ENV] ?? "");
				const projectId = options?.env?.[PROJECT_ENVS[0]];
				if (!credentialsPath || !projectId) throw new Error(NOT_CONFIGURED);
				// Auth runs here, not inside fetch: the Anthropic SDK wraps a fetch throw
				// as a retryable "Connection error.", and a credentials problem must reach
				// the user as itself.
				const accessToken = await token(credentialsPath, options?.signal);
				// A quota project is sent only when one applies: user credentials need one
				// (the resource project is the fallback), while a service account without
				// serviceusage.services.use on it would be refused.
				const adc = readAdc(credentialsPath);
				const quotaProject = options?.env?.[QUOTA_PROJECT_ENV] || adc?.quota_project_id || (adc?.type === "authorized_user" ? projectId : undefined);
				const inner = (streamAnthropic as StreamFn)(
					{ ...model, baseUrl: PLACEHOLDER_BASE_URL },
					context,
					{
						...options,
						apiKey: PLACEHOLDER_API_KEY,
						headers: {
							...stripAuthHeaders(options?.headers),
							Authorization: `Bearer ${accessToken}`,
							...(quotaProject ? { "x-goog-user-project": quotaProject } : {}),
						},
						fetch: createVertexFetch({ projectId, fetch: options?.fetch, env: { ...process.env, ...options?.env } }),
						maxRetries: options?.maxRetries ?? DEFAULT_MAX_RETRIES,
					} as never,
				);
				for await (const event of inner) stream.push(event);
				stream.end();
			} catch (error) {
				const aborted = options?.signal?.aborted === true;
				const message = aborted ? "Request was aborted" : error instanceof Error ? error.message : String(error);
				stream.push({ type: "error", reason: aborted ? "aborted" : "error", error: failure(model, message, aborted) });
				stream.end();
			}
		})();
		return stream;
	};
	return wrapped as unknown as F;
}

/** Caller headers minus any that would sit beside ours under another spelling. */
function stripAuthHeaders(headers: Record<string, string | null> | undefined): Record<string, string> {
	const ours = new Set(["authorization", "x-goog-user-project"]);
	return Object.fromEntries(
		Object.entries(headers ?? {}).filter((entry): entry is [string, string] => entry[1] !== null && !ours.has(entry[0].toLowerCase())),
	);
}

export default async function (pi: ExtensionAPI) {
	try {
		// ceiling: pi exposes its Anthropic transport to extensions only through the
		// `@earendil-works/pi-ai/compat` entrypoint, which pi documents as temporary.
		// Upgrade trigger: when pi removes `/compat` or ships an Anthropic-on-Vertex
		// provider, delete this extension.
		const compat = await import("@earendil-works/pi-ai/compat");
		const { getBuiltinModels } = await import("@earendil-works/pi-ai/providers/all");
		const transport = compat.anthropicMessagesApi();
		const token = createTokenSource();
		const stream = withVertex(((m, c, o) => transport.stream(m, c, o)) as typeof transport.stream, token);
		const streamSimple = withVertex(((m, c, o) => transport.streamSimple(m, c, o)) as typeof transport.streamSimple, token);

		const models = claudeModels(getBuiltinModels("anthropic")).map(
			(entry) => ({ ...entry, provider: PROVIDER_ID, api: API, baseUrl: PLACEHOLDER_BASE_URL }) as unknown as Model<Api>,
		);
		pi.registerProvider(
			createProvider({
				id: PROVIDER_ID,
				name: "Claude on Vertex",
				baseUrl: PLACEHOLDER_BASE_URL,
				auth: {
					apiKey: {
						name: "Uses gcloud application default credentials or a service-account key",
						check: async ({ ctx }) => ((await resolveTarget(ctx)) ? { type: "api_key", source: "Google credentials" } : undefined),
						resolve: async ({ ctx }) => {
							const target = await resolveTarget(ctx);
							if (!target) return undefined;
							const quota = await ctx.env(QUOTA_PROJECT_ENV);
							return {
								auth: { apiKey: PLACEHOLDER_API_KEY },
								env: { [CREDENTIALS_ENV]: target.credentialsPath, [PROJECT_ENVS[0]]: target.projectId, ...(quota ? { [QUOTA_PROJECT_ENV]: quota } : {}) },
								source: "Google credentials",
							};
						},
					},
				},
				models,
				api: { stream, streamSimple },
			}),
		);
	} catch (error) {
		console.warn(`vertex-claude: not registering ${PROVIDER_ID}: ${error instanceof Error ? error.message : String(error)}`);
	}
}
