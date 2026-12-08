<script lang="ts">
	import { enhance } from '$app/forms';
	import { invalidateAll } from '$app/navigation';
	import { Send } from '@lucide/svelte';
	import Alert from '#lib/components/Alert.svelte';
	import Modal from '#lib/components/Modal.svelte';
	import { t } from '#lib/i18n.svelte.ts';

	/**
	 * "Send invoice" for a held invoice. Posts `id` (when the page lists several invoices) and `confirm_automatic` to the page's `release`
	 * action, which answers `{ done: 'release' }`. An invoice that still has its automatic number is asked about a second time.
	 * Errors stay inside the dialog, so the page's own failure alerts are not involved.
	 */
	let { number, id, size = 'md', block = false }: { number: string; id?: string; size?: 'md' | 'sm' | 'xs'; block?: boolean } = $props();
	let open = $state(false);
	let busy = $state(false);
	let automatic = $state(false);
	let error = $state('');
	let stale = $state(false);

	const start = () => {
		automatic = stale = false;
		error = '';
		open = true;
	};
	// Sent or cancelled in the meantime: reload once the message has been read.
	const closed = () => {
		if (!stale) return;
		stale = false;
		invalidateAll();
	};
</script>

<button class="btn btn-primary {size === 'xs' ? 'btn-xs gap-1' : size === 'sm' ? 'btn-sm gap-2' : 'gap-2'} {block ? 'w-full' : ''}" type="button" onclick={start}><Send size={size === 'md' ? 16 : 13} aria-hidden="true" /> {t('invsend.send')}</button>

<!-- The dialog may sit inside a table cell: undo the text styling it would otherwise inherit from there. -->
<div class="contents text-left font-sans text-sm font-normal whitespace-normal text-ink">
	<Modal bind:open title={t('invsend.title')} onclose={closed}>
		<form
			method="POST"
			action="?/release"
			class="grid gap-3"
			use:enhance={() => {
				busy = true;
				error = '';
				return async ({ update, result }) => {
					if (result.type === 'success' || result.type === 'redirect') {
						await update({ reset: false });
						open = false;
					} else if (result.type === 'failure') {
						const data = (result.data ?? {}) as { code?: string; message?: string };
						if (data.code === 'automatic_number') automatic = true;
						else if (data.code === 'already_sent' || data.code === 'order_cancelled' || data.code === 'cancelled') {
							stale = true;
							error = t(`invsend.err.${data.code}`);
						} else error = data.message || t('common.error.generic');
					} else error = t('common.error.generic');
					busy = false;
				};
			}}>
			{#if error}<Alert kind="error">{error}</Alert>{/if}
			{#if id}<input type="hidden" name="id" value={id} />{/if}
			{#if automatic}
				<input type="hidden" name="confirm_automatic" value="true" />
				<Alert kind="warning">{t('invsend.automatic', { number })}</Alert>
			{:else}
				<p>{t('invsend.body', { number })}</p>
			{/if}
			<p class="text-sm text-muted">{t('invsend.term')}</p>
			<div class="modal-action mt-2 flex justify-end gap-2">
				<button class="btn btn-outline" type="button" onclick={() => (open = false)}>{t('common.cancel')}</button>
				<button class="btn btn-primary gap-2" type="submit" disabled={busy || stale}><Send size={16} aria-hidden="true" /> {automatic ? t('invsend.send_anyway', { number }) : t('invsend.send')}</button>
			</div>
		</form>
	</Modal>
</div>
