/**
 * The model list, derived from pi's built-in `anthropic` catalogue: name, cost,
 * limits and the transport flags pi's Anthropic Messages transport needs
 * (compat, thinkingLevelMap, promptCache) all come from there.
 *
 * Vertex ids differ from Anthropic's only for dated models: the dateless
 * catalogue entry `X` with a dated sibling `X-YYYYMMDD` is served as
 * `X@YYYYMMDD`. Every other id is the same.
 *
 * ceiling: no availability probe, so a catalogue model this project cannot call
 * is listed and fails with Vertex's own 404 when used.
 * Upgrade trigger: when a tier points at a model that lists but 404s.
 */

interface CatalogueEntry {
	id: string;
	compat?: Record<string, unknown>;
	[key: string]: unknown;
}

const DATED = /^(.+)-(\d{8})$/;

export function claudeModels(catalogue: readonly unknown[]): CatalogueEntry[] {
	const entries = catalogue.filter(
		(entry): entry is CatalogueEntry => typeof entry === "object" && entry !== null && typeof (entry as CatalogueEntry).id === "string",
	);
	const latestDate = new Map<string, string>();
	for (const { id } of entries) {
		const match = DATED.exec(id);
		if (match && (latestDate.get(match[1]) ?? "") < match[2]) latestDate.set(match[1], match[2]);
	}
	return entries
		.filter(({ id }) => id.startsWith("claude-") && !DATED.test(id))
		.map((entry) => {
			const date = latestDate.get(entry.id);
			// allowedFallbackModels names targets on the anthropic provider, which Vertex does not route;
			// strict tools are left off.
			const { allowedFallbackModels: _dropped, ...compat } = entry.compat ?? {};
			return { ...entry, id: date ? `${entry.id}@${date}` : entry.id, compat: { ...compat, supportsStrictTools: false } };
		});
}
