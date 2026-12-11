import assert from 'node:assert/strict';
import { test } from 'node:test';

import { CORS_RESPONSE_HEADERS, corsRequestHeaders } from './cors.ts';

const CLUB = 'https://acme.rosterchief.app';
const SITE = 'https://www.myclub.be';
const preflight = { origin: SITE, 'access-control-request-method': 'POST', 'access-control-request-headers': 'content-type' };

const forwarded = (path: string, headers: Record<string, string>, base = CLUB) => {
	const url = new URL(path, base);
	return Object.fromEntries(corsRequestHeaders(new Request(url, { headers }), url));
};

test('another website: the public store gets its CORS request headers', () => {
	for (const path of ['/api/v1/public/store', '/api/v1/public/store/status', '/api/v1/public/store/orders']) {
		assert.deepEqual(forwarded(path, preflight), preflight, path);
	}
});

test('every other proxied path gets none of them', () => {
	for (const path of ['/api/v1/members', '/api/v1/public/storefront', '/api/v1/public/registration/numbers', '/_allauth/app/v1/auth/login', '/media/logo.png']) {
		assert.deepEqual(forwarded(path, preflight), {}, path);
	}
});

test("the club's own pages keep reaching Django without an Origin, also on a non-default port", () => {
	assert.deepEqual(forwarded('/api/v1/public/store/orders', { origin: CLUB }), {});
	const dev = 'http://acme.localhost:5174';
	assert.deepEqual(forwarded('/api/v1/public/store/orders', { origin: dev }, dev), {});
});

test('another club, or a sandboxed page, counts as another website', () => {
	for (const origin of ['https://other.rosterchief.app', 'http://acme.rosterchief.app', 'null']) {
		assert.deepEqual(forwarded('/api/v1/public/store/orders', { origin }), { origin }, origin);
	}
});

test('no Origin, nothing to forward', () => {
	assert.deepEqual(forwarded('/api/v1/public/store', { 'access-control-request-method': 'GET' }), {});
});

test('the preflight answer survives the way back', () => {
	for (const name of ['access-control-expose-headers', 'access-control-max-age']) assert.ok(CORS_RESPONSE_HEADERS.includes(name), name);
});
