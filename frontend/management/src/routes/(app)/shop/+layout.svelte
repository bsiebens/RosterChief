<script lang="ts">
	import { CircleAlert, CircleCheck } from '@lucide/svelte';
	import { t } from '#lib/i18n.svelte.ts';

	let { data, children } = $props();
	const status = $derived(data.shopStatus);
	// One strip per audience, so it is always clear whether members and the public can order right now.
	const strips = $derived(
		status
			? [
					{ key: 'members', open: status.open, message: status.message, title: t(status.open ? 'shop.banner.open' : 'shop.banner.closed'), sub: t(status.open ? 'shop.banner.open_sub' : 'shop.banner.closed_sub') },
					{ key: 'public', open: status.public_open, message: status.public_message, title: t(status.public_open ? 'shop.banner.public_open' : 'shop.banner.public_closed'), sub: t(status.public_open ? 'shop.banner.public_open_sub' : 'shop.banner.public_closed_sub') }
				]
			: []
	);
</script>

<!-- Full-bleed strips under the page header, so it is clear to everyone working in the shop who can order right now.
     The -mt-6/mb-2 pair lines up with the full-bleed list pages (-my-6) so their filter bar sits directly under them. -->
{#if strips.length}
	<div class="-mx-7 -mt-6 mb-2">
		{#each strips as strip, i (strip.key)}
			<div role="status" class="flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-7 py-2 text-sm {strip.open ? 'border-ok-border bg-ok-bg' : 'border-danger-border bg-danger-bg'}">
				{#if strip.open}<CircleCheck size={16} class="shrink-0 text-ok-text" aria-hidden="true" />{:else}<CircleAlert size={16} class="shrink-0 text-danger" aria-hidden="true" />{/if}
				<strong class="font-display tracking-[.06em] uppercase {strip.open ? 'text-ok-text' : 'text-danger'}">{strip.title}</strong>
				<span class="text-ink">{strip.sub}</span>
				{#if strip.message}<span class="font-semibold text-ink">“{strip.message}”</span>{/if}
				{#if i === 0 && data.me?.can_manage_shop_orders}<a class="btn btn-outline btn-sm ml-auto {strip.open ? '' : 'btn-error'}" href="/shop/settings">{t('shop.banner.settings')}</a>{/if}
			</div>
		{/each}
	</div>
{/if}
{@render children()}
