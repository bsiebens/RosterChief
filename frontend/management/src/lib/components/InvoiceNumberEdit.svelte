<script lang="ts">
	import { enhance } from '$app/forms';
	import { invalidateAll } from '$app/navigation';
	import { Pencil, Save } from '@lucide/svelte';
	import Alert from '#lib/components/Alert.svelte';
	import Modal from '#lib/components/Modal.svelte';
	import { t } from '#lib/i18n.svelte.ts';

	/**
	 * "Change invoice number" for clubs that manage their invoices externally: render it next to the number when the API says
	 * `number_editable`. Posts `number` (and `id`, when the page lists several invoices) to the page's `changeNumber` action.
	 * Errors stay inside the dialog, so the page's own failure alerts are not involved.
	 */
	let { number, id }: { number: string; id?: string } = $props();
	const uid = $props.id();
	let open = $state(false);
	let busy = $state(false);
	let value = $state('');
	let error = $state('');
	let fieldError = $state('');
	let stale = false;

	const start = () => {
		value = number;
		error = fieldError = '';
		open = true;
	};
	// The club switched external invoicing off in the meantime: reload once the message has been read.
	const closed = () => {
		if (!stale) return;
		stale = false;
		invalidateAll();
	};
</script>

<button class="btn btn-ghost btn-square btn-xs" type="button" aria-label={t('invnum.change_named', { number })} title={t('invnum.change')} onclick={start}><Pencil size={13} aria-hidden="true" /></button>

<!-- The dialog sits next to the number in the DOM: undo the text styling it would otherwise inherit from there. -->
<div class="contents text-left font-sans text-sm font-normal whitespace-normal text-ink">
	<Modal bind:open title={t('invnum.change')} onclose={closed} quiet={false}>
		<form
			method="POST"
			action="?/changeNumber"
			class="grid gap-3"
			use:enhance={() => {
				busy = true;
				error = fieldError = '';
				return async ({ update, result }) => {
					if (result.type === 'success' || result.type === 'redirect') {
						await update({ reset: false });
						open = false;
					} else if (result.type === 'failure') {
						const data = (result.data ?? {}) as { code?: string; message?: string; fields?: Record<string, string> };
						fieldError = data.fields?.number ?? '';
						stale = data.code === 'numbering_not_external';
						if (!fieldError) error = stale ? t('invnum.err.numbering_not_external') : data.message || t('common.error.generic');
					} else error = t('common.error.generic');
					busy = false;
				};
			}}>
			{#if error}<Alert kind="error">{error}</Alert>{/if}
			{#if id}<input type="hidden" name="id" value={id} />{/if}
			<div class="form-control w-full">
				<label class="label" for="{uid}-number"><span class="label-text">{t('invnum.label')}</span></label>
				<input id="{uid}-number" class="input input-bordered w-full font-mono {fieldError ? 'input-error' : ''}" name="number" autocomplete="off" required bind:value aria-invalid={fieldError ? 'true' : undefined} aria-describedby="{uid}-help" />
				<span id="{uid}-help" class="mt-1 block text-xs {fieldError ? 'text-error' : 'text-muted'}">{fieldError || t('invnum.help')}</span>
			</div>
			<div class="modal-action mt-2 flex justify-end gap-2">
				<button class="btn btn-outline" type="button" onclick={() => (open = false)}>{t('common.cancel')}</button>
				<button class="btn btn-primary gap-2" type="submit" disabled={busy}><Save size={16} /> {t('invnum.save')}</button>
			</div>
		</form>
	</Modal>
</div>
