<script lang="ts">
	import { t } from '#lib/i18n.svelte.ts';

	/** Marks a party without a member record: someone outside the club, so there is no member page to open. */
</script>

<span class="badge badge-sm badge-ghost font-sans font-normal whitespace-nowrap" title={t('common.outside_payer_help')}>{t('common.outside_payer')}</span>
