/**
 * The public store is the one part of the API that websites on other domains call straight from the browser, and Django
 * decides which of them may (shop/middleware.py, docs/public-store-api.md). It needs the CORS request headers for that.
 */
const CROSS_ORIGIN_PREFIX = '/api/v1/public/store';
const CROSS_ORIGIN_REQUEST_HEADERS = ['origin', 'access-control-request-method', 'access-control-request-headers'];

/** CORS response headers Django may set; the proxy passes them back to the browser. */
export const CORS_RESPONSE_HEADERS = [
	'access-control-allow-origin',
	'access-control-allow-methods',
	'access-control-allow-headers',
	'access-control-expose-headers',
	'access-control-max-age'
];

/**
 * The CORS request headers to forward: only under the public store, and only from another origin. The club's own pages
 * also send `Origin` on a POST, but Django compares it with the Host header the proxy sends, which has no port (and may
 * be BACKEND_HOST), so forwarding that one would get the club's own /store refused.
 */
export function corsRequestHeaders(request: Request, url: URL): [string, string][] {
	const { pathname, origin: ownOrigin } = url;
	if (pathname !== CROSS_ORIGIN_PREFIX && !pathname.startsWith(`${CROSS_ORIGIN_PREFIX}/`)) return [];
	const origin = request.headers.get('origin');
	if (!origin || origin === ownOrigin) return [];
	return CROSS_ORIGIN_REQUEST_HEADERS.flatMap((name): [string, string][] => {
		const value = request.headers.get(name);
		return value ? [[name, value]] : [];
	});
}
