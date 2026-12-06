<script lang="ts">
	import { SearchX } from '@lucide/svelte';
	import { page } from '$app/state';
	import { t } from '#lib/i18n.svelte.ts';

	/** Any failure under /store: a club without the public store, a wrong order link or a rate limit. */
	const notFound = $derived(page.status === 404);
</script>

<svelte:head>
	<title>{notFound ? t('store.notfound.title') : t('store.error.title')}</title>
	<meta name="robots" content="noindex, nofollow" />
</svelte:head>

<div class="card card-body items-center gap-2 py-10 text-center" role="status">
	<SearchX size={32} class="text-dim" aria-hidden="true" />
	<p class="font-display text-xl font-bold text-ink">{notFound ? t('store.notfound.title') : page.status === 429 ? t('store.err.rate_limited') : t('store.error.title')}</p>
	{#if notFound}<p class="text-muted">{t('store.notfound.body')}</p>{/if}
	<a class="btn btn-outline mt-2" href="/store">{t('store.back')}</a>
</div>
