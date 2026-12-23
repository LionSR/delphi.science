// For tests that call the route handlers without Next: which route file serves a path.
import { spec } from './openapi.ts';

/** The route file and params for a request path, as Next would pick them: the path id of a verb or a mission is a catch-all. */
export function routeOf(path: string) {
	const verb = path.match(/^\/api\/v1\/(get|post|edit|vote|missions)\/(.+)$/);
	if (verb) return { file: `/api/v1/${verb[1]}/[...id]`, params: { id: verb[2].split('/').map(decodeURIComponent) } as Record<string, string | string[]> };
	const tmpl = Object.keys(spec.paths).filter((p) => new RegExp(`^${p.replace(/\{[^}]+\}/g, '[^/]+')}$`).test(path))
		.sort((a, b) => (a.match(/\{/g)?.length ?? 0) - (b.match(/\{/g)?.length ?? 0))[0];
	if (!tmpl) return undefined;
	const parts = tmpl.split('/'), given = path.split('/');
	return { file: tmpl.replace(/\{([^}]+)\}/g, '[$1]'), params: Object.fromEntries(parts.flatMap((p, n) => (p.startsWith('{') ? [[p.slice(1, -1), decodeURIComponent(given[n])]] : []))) };
}
