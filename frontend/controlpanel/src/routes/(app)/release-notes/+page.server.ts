import { platform } from '#lib/api.ts';
import type { ReleaseNote } from '#lib/releaseNotes.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, depends, locals }) => {
	depends('app:release-notes');
	const notes = await platform<ReleaseNote[]>('GET', '/release-notes', undefined, fetch);
	return {
		notes: notes.data ?? [],
		error: notes.ok ? '' : (notes.message ?? 'The release notes could not be loaded.'),
		platformVersion: locals.auth.status === 'authenticated' ? locals.auth.me.version : ''
	};
};
