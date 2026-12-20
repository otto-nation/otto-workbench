/**
 * Which Vertex location a Claude model is called in, and the API origin for it.
 * Pure: the environment is passed in.
 *
 * First non-empty wins: a per-model `VERTEX_REGION_<MODEL>` override, then
 * `CLOUD_ML_REGION`, then `global`. The names are Claude Code's, so one shell
 * config pins both tools to the same location.
 */

export const DEFAULT_LOCATION = "global";

const LOCATION_PATTERN = /^[a-z][a-z0-9-]*$/;

/** Multi-regions are served from `aiplatform.<loc>.rep.googleapis.com`. */
const MULTI_REGIONS: ReadonlySet<string> = new Set(["us", "eu"]);

type Env = Readonly<Record<string, string | undefined>>;

/**
 * Override variable names for a model id, in precedence order. Opus, Sonnet
 * and Fable ids put the version first in Claude Code's names
 * (`claude-opus-5-5` reads `VERTEX_REGION_CLAUDE_5_5_OPUS`); Haiku does not.
 * The id-derived name is always accepted too.
 */
export function regionEnvNames(modelId: string): string[] {
	const base = modelId.split("@")[0];
	const derived = `VERTEX_REGION_${base.toUpperCase().replace(/[^A-Z0-9]/g, "_")}`;
	const versionFirst = /^claude-(opus|sonnet|fable)-(.+)$/.exec(base);
	if (!versionFirst) return [derived];
	const [, family, version] = versionFirst;
	const claudeCode = `VERTEX_REGION_CLAUDE_${version.toUpperCase().replace(/[^A-Z0-9]/g, "_")}_${family.toUpperCase()}`;
	return [claudeCode, derived];
}

/** Throws on a malformed value: someone who set a region meant to stay out of `global`. */
export function resolveLocation(modelId: string, env: Env = process.env): string {
	for (const name of [...regionEnvNames(modelId), "CLOUD_ML_REGION"]) {
		const raw = env[name]?.trim();
		if (!raw) continue;
		const location = raw.toLowerCase();
		if (!LOCATION_PATTERN.test(location)) {
			throw new Error(`${name}=${JSON.stringify(raw)} is not a Vertex location (expected e.g. global, us, eu or us-east5)`);
		}
		return location;
	}
	return DEFAULT_LOCATION;
}

function origin(location: string): string {
	if (location === DEFAULT_LOCATION) return "https://aiplatform.googleapis.com";
	if (MULTI_REGIONS.has(location)) return `https://aiplatform.${location}.rep.googleapis.com`;
	return `https://${location}-aiplatform.googleapis.com`;
}

/** The streaming predict URL of a Claude model for a project. */
export function streamUrl(projectId: string, vertexId: string, env: Env = process.env): string {
	const location = resolveLocation(vertexId, env);
	return `${origin(location)}/v1/projects/${encodeURIComponent(projectId)}/locations/${location}/publishers/anthropic/models/${encodeURIComponent(vertexId)}:streamRawPredict`;
}
