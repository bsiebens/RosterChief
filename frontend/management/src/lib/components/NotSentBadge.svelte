<script lang="ts">
	import { t } from '#lib/i18n.svelte.ts';

	/** Marks a held invoice: issued, but the member does not see it until staff send it (clubs that manage invoices externally). */
	let { size = 'sm' }: { size?: 'sm' | 'xs' } = $props();
</script>

<span class="badge badge-warning font-sans whitespace-nowrap {size === 'xs' ? 'badge-xs' : 'badge-sm'}" title={t('invsend.not_sent_help')}>{t('invsend.not_sent')}</span>
