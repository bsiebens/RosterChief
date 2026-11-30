<script lang="ts">
	import { Trash2 } from '@lucide/svelte';
	import Alert from '#lib/components/Alert.svelte';
	import Modal from '#lib/components/Modal.svelte';
	import { t } from '#lib/i18n.svelte.ts';
	import { api } from '#lib/management-api.ts';
	import { Runner } from '#lib/tournaments.svelte.ts';

	type Team = { name: string; email: string | null; invoiced: boolean };
	type Result = { notified: string[]; not_notified: string[] };

	/** The confirmation for deleting a draft tournament: shows which teams get a warning mail, and who has to be told by hand. */
	let { tournament = $bindable(), ondeleted }: { tournament: { id: string; name: string } | null; ondeleted: () => void | Promise<unknown> } = $props();
	const run = new Runner();
	let teams = $state<Team[] | null>(null);
	let untold = $state<string[]>([]);

	$effect(() => {
		const id = tournament?.id;
		teams = null;
		untold = [];
		run.clear();
		if (!id) return;
		api<{ teams: Team[] }>('GET', `/tournaments/${id}/delete-preview`).then((res) => {
			if (tournament?.id !== id) return;
			if (res.ok) teams = res.data!.teams;
			else run.error = res.message || t('common.error.generic');
		});
	});

	const names = (list: Team[]) => list.map((team) => team.name).join(', ');
	const mailed = $derived(teams?.filter((team) => team.email) ?? []);
	const silent = $derived(teams?.filter((team) => !team.email) ?? []);
	const invoiced = $derived(teams?.filter((team) => team.invoiced) ?? []);

	async function close() {
		if (!tournament) return;
		const deleted = untold.length > 0;
		tournament = null;
		if (deleted) await ondeleted();
	}
	async function remove() {
		if (!tournament) return;
		const path = `/tournaments/${tournament.id}`;
		let result: Result | null = null;
		if (!(await run.run(() => api<Result>('DELETE', path), (d) => void (result = d as Result), { reload: false }))) return;
		const missed = (result as Result | null)?.not_notified ?? [];
		// Stay open only when someone still has to be told.
		if (missed.length) untold = missed;
		else {
			tournament = null;
			await ondeleted();
		}
	}
</script>

<Modal bind:open={() => !!tournament, (open) => void (open || close())} title={t('tn.delete_title')}>
	<div class="grid gap-3">
		{#if run.error}<Alert kind="error">{run.error}</Alert>{/if}
		{#if untold.length}
			<Alert kind="warning">{t('tn.delete_untold', { names: untold.join(', ') })}</Alert>
			<div class="modal-action mt-2 flex justify-end"><button class="btn btn-primary" type="button" onclick={close}>{t('common.close')}</button></div>
		{:else}
			<p>{t('tn.delete_body', { name: tournament?.name ?? '' })}</p>
			{#if mailed.length}<Alert kind="warning">{t('tn.delete_mails', { names: names(mailed) })}</Alert>{/if}
			{#if silent.length}<Alert kind="info">{t('tn.delete_silent', { names: names(silent) })}</Alert>{/if}
			{#if invoiced.length}<Alert kind="warning">{t('tn.delete_invoices', { names: names(invoiced) })}</Alert>{/if}
			<div class="modal-action mt-2 flex justify-end gap-2">
				<button class="btn btn-outline" type="button" onclick={close}>{t('common.cancel')}</button>
				<button class="btn btn-error gap-2" type="button" disabled={run.busy || !teams} onclick={remove}><Trash2 size={16} /> {t('common.delete')}</button>
			</div>
		{/if}
	</div>
</Modal>
