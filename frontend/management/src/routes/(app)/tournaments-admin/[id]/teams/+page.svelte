<script lang="ts">
	import { ClipboardList, FileDown, ImageUp, Pencil, Plus, Trash2, UserMinus, Users } from '@lucide/svelte';
	import Alert from '#lib/components/Alert.svelte';
	import NoticeAlert from '#lib/components/NoticeAlert.svelte';
	import TeamInvoiceButton from '#lib/components/tournaments/TeamInvoiceButton.svelte';
	import TeamAccessButtons from '#lib/components/tournaments/TeamAccessButtons.svelte';
	import TeamLogo from '#lib/components/tournaments/TeamLogo.svelte';
	import Field from '#lib/components/Field.svelte';
	import Modal from '#lib/components/Modal.svelte';
	import { statusPill } from '#lib/components/tournaments/headerBadge.svelte';
	import { usePageHeader } from '#lib/header.svelte.ts';
	import { t } from '#lib/i18n.svelte.ts';
	import { api } from '#lib/management-api.ts';
	import { pageTitle } from '#lib/title.svelte.ts';
	import { headerSnapshot, Runner, TBASE, type TeamDoc } from '#lib/tournaments.svelte.ts';

	let { data } = $props();
	const tn = $derived(data.tournament);
	const canManage = $derived(tn.can_manage);
	const canOperate = $derived(tn.can_operate);
	const run = new Runner();
	const base = $derived(`/tournaments/${tn.id}`);

	let addOpen = $state(false);
	let kind = $state<'club' | 'foreign'>('club');
	let clubTeamId = $state('');
	let foreign = $state({ foreign_name: '', foreign_contact_name: '', foreign_contact_email: '', foreign_contact_phone: '', foreign_primary_color: '', foreign_secondary_color: '' });

	let withdrawing = $state<TeamDoc | null>(null);
	let withdrawOpen = $state(false);
	let withdrawReason = $state('');
	let deleting = $state<TeamDoc | null>(null);
	let deleteOpen = $state(false);
	let renaming = $state<TeamDoc | null>(null);
	let renameOpen = $state(false);
	let newName = $state('');

	async function rename(e: SubmitEvent) {
		e.preventDefault();
		if (renaming && (await run.patch(`/tournaments/teams/${renaming.id}/name`, { name: newName.trim() }))) renameOpen = false;
	}
	async function add(e: SubmitEvent) {
		e.preventDefault();
		const body = kind === 'club' ? { kind, team_id: clubTeamId } : { kind, ...foreign };
		if (await run.post(`${base}/teams`, body)) {
			addOpen = false;
			clubTeamId = '';
			foreign = { foreign_name: '', foreign_contact_name: '', foreign_contact_email: '', foreign_contact_phone: '', foreign_primary_color: '', foreign_secondary_color: '' };
		}
	}
	const setPayment = (team: TeamDoc, payment_status: string) => run.patch(`/tournaments/teams/${team.id}/payment`, { payment_status });
	async function withdraw() {
		if (withdrawing && (await run.post(`/tournaments/teams/${withdrawing.id}/withdraw`, { reason: withdrawReason.trim() }))) withdrawOpen = false;
	}
	async function remove() {
		if (deleting && (await run.del(`/tournaments/teams/${deleting.id}`))) deleteOpen = false;
	}
	async function uploadLogo(team: TeamDoc, file: File | undefined) {
		if (!file) return;
		const form = new FormData();
		form.set('logo', file);
		await run.run(() => api('POST', `/tournaments/teams/${team.id}/logo`, { form }));
	}
	const sorted = $derived([...data.rows].sort((a, b) => Number(!!a.withdrawn_at) - Number(!!b.withdrawn_at)));

	const hdr = headerSnapshot(() => ({ base, canOperate, full: tn.is_full, max: tn.max_teams ?? 0 }));
	usePageHeader(() => ({ badge: statusPill, title: tn.name, context: t('tn.teams.count', { n: data.rows.filter((r) => !r.withdrawn_at).length }), actions }));
</script>

{#snippet actions()}
	<a class="btn btn-outline gap-2" href="/api/v1{hdr.base}/lunch-summary/pdf" target="_blank" rel="noopener"><FileDown size={16} /> {t('tn.teams.lunch_pdf')}</a>
	{#if hdr.canOperate}<button class="btn btn-primary gap-2" type="button" disabled={hdr.full} title={hdr.full ? t('tn.teams.full_hint', { n: hdr.max }) : undefined} onclick={() => { run.clear(); addOpen = true; }}><Plus size={16} /> {t('tn.teams.add')}</button>{/if}
{/snippet}

<svelte:head><title>{pageTitle(t('tn.tab.teams'))}</title></svelte:head>

<div class="grid gap-4">
	<NoticeAlert message={run.notice} onhide={() => (run.notice = '')} />
	{#if run.error && !addOpen && !withdrawOpen && !deleteOpen && !renameOpen}<Alert kind="error">{run.error}</Alert>{/if}
	{#if data.error}
		<Alert kind="error">{t('common.error.generic')}</Alert>
	{:else if !sorted.length}
		<div class="card card-body items-center py-10 text-center text-muted">
			<Users size={28} />
			<p>{t('tn.teams.empty')}</p>
		</div>
	{:else}
		<div class="card overflow-x-auto">
			<table class="table">
				<thead>
					<tr>
						<th>{t('tn.teams.col.team')}</th>
						<th class="hidden md:table-cell">{t('tn.teams.col.contact')}</th>
						<th class="text-right">{t('tn.teams.col.people')}</th>
						<th>{t('tn.teams.col.payment')}</th>
						<th class="text-right">{t('tn.teams.col.actions')}</th>
						<th class="w-10 text-center">{t('tn.teams.withdraw')}</th>
						<th class="w-10 text-center">{t('common.delete')}</th>
					</tr>
				</thead>
				<tbody>
					{#each sorted as team (team.id)}
						<tr class="hover:bg-paper {team.withdrawn_at ? 'opacity-60' : ''}">
							<td>
								<div class="flex items-center gap-2">
									<TeamLogo name={team.name} logoUrl={team.logo_url} color={team.primary_color} />
									<a class="link font-semibold" href="{TBASE}/{tn.id}/teams/{team.id}">{team.name}</a>
									{#if team.is_home_team}<span class="badge badge-sm badge-info">{t('tn.teams.home')}</span>{/if}
									{#if team.is_foreign}<span class="badge badge-sm badge-outline">{t('tn.reg.foreign')}</span>{/if}
									{#if team.has_age_flag}<span class="badge badge-sm badge-warning">{t('tn.roster.age_flag')}</span>{/if}
									{#if team.withdrawn_at}<span class="badge badge-sm badge-error" title={team.withdrawal_reason}>{t('tn.teams.withdrawn')}</span>{/if}
								</div>
							</td>
							<td class="hidden text-xs md:table-cell">{team.contact_name}{team.contact_email ? ` · ${team.contact_email}` : ''}</td>
							<td class="text-right font-mono text-xs">{team.player_count} + {team.staff_count}</td>
							<td>
								{#if team.invoices?.managed}
									<span class="badge badge-sm {team.payment_status === 'fully_paid' ? 'badge-success' : team.payment_status === 'deposit_received' ? 'badge-info' : 'badge-warning'}" title={t('tn.inv.follows')}>{t(`tn.pay.${team.payment_status}`)}</span>
								{:else if canManage && !team.withdrawn_at && !team.is_home_team}
									<select class="select select-sm w-40" aria-label={t('tn.teams.payment_for', { name: team.name })} value={team.payment_status} disabled={run.busy} onchange={(e) => setPayment(team, e.currentTarget.value)}>
										{#each data.paymentStatuses as s (s)}<option value={s}>{t(`tn.pay.${s}`)}</option>{/each}
									</select>
								{:else}
									<span class="badge badge-sm badge-ghost">{t(`tn.pay.${team.payment_status}`)}</span>
								{/if}
							</td>
							<td class="whitespace-nowrap">
								<div class="flex items-center justify-end gap-1">
									<a class="btn btn-outline btn-xs btn-square" href="{TBASE}/{tn.id}/teams/{team.id}" title={t('tn.teams.roster')} aria-label={t('tn.teams.roster')}><ClipboardList size={13} aria-hidden="true" /></a>
									{#if canManage && team.is_foreign}
										<button class="btn btn-outline btn-xs btn-square" type="button" title={t('tn.teams.rename')} aria-label={t('tn.teams.rename_named', { name: team.name })} onclick={() => { renaming = team; newName = team.name; run.clear(); renameOpen = true; }}><Pencil size={13} aria-hidden="true" /></button>
									{/if}
									{#if canOperate}
										<label class="btn btn-outline btn-xs btn-square focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-club" title={t('tn.teams.logo')}>
											<ImageUp size={13} aria-hidden="true" /><span class="sr-only">{t('tn.teams.logo')}</span>
											<input type="file" accept="image/*" class="sr-only" onchange={(e) => { uploadLogo(team, e.currentTarget.files?.[0]); e.currentTarget.value = ''; }} />
										</label>
									{/if}
									{#if canManage && team.is_foreign && !team.withdrawn_at}<TeamInvoiceButton teamId={team.id} invoices={team.invoices} {canManage} />{/if}
									{#if canOperate && team.is_foreign && !team.withdrawn_at}<TeamAccessButtons kind="team" id={team.id} contact={{ name: team.contact_name, email: team.contact_email, phone: team.contact_phone }} {canManage} compact />{/if}
								</div>
							</td>
							<td class="w-10 text-center">
								<button class="btn btn-outline btn-warning btn-xs btn-square" type="button" disabled={!canManage || !!team.withdrawn_at || !team.from_application} title={t('tn.teams.withdraw')} aria-label={t('tn.teams.withdraw_named', { name: team.name })} onclick={() => { withdrawing = team; withdrawReason = ''; run.clear(); withdrawOpen = true; }}><UserMinus size={13} aria-hidden="true" /></button>
							</td>
							<td class="w-10 text-center">
								<button class="btn btn-outline btn-error btn-xs btn-square" type="button" disabled={!canManage || team.from_application || team.is_home_team} title={t('common.delete')} aria-label={t('tn.teams.delete_named', { name: team.name })} onclick={() => { deleting = team; run.clear(); deleteOpen = true; }}><Trash2 size={13} aria-hidden="true" /></button>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</div>

<Modal bind:open={addOpen} title={t('tn.teams.add')}>
	{#snippet aside()}
		<div class="flex w-fit items-center gap-1" role="group" aria-label={t('tn.teams.kind')}>
			{#each ['club', 'foreign'] as k (k)}
				<button type="button" aria-pressed={kind === k} class="rounded-md px-3 py-1.5 font-display text-xs font-bold tracking-[.08em] uppercase {kind === k ? 'border border-ink bg-ink text-white' : 'border border-line text-muted hover:text-ink'}" onclick={() => (kind = k as 'club' | 'foreign')}>{t(`tn.teams.kind_${k}`)}</button>
			{/each}
		</div>
	{/snippet}
	<form class="grid gap-3" onsubmit={add}>
		{#if run.error && !Object.keys(run.fields).length}<Alert kind="error">{run.error}</Alert>{/if}
		{#if kind === 'club'}
			<div class="form-control w-full">
				<label class="label" for="add-club-team"><span class="label-text">{t('tn.teams.club_team')}</span></label>
				<select id="add-club-team" class="select select-bordered w-full" bind:value={clubTeamId} required>
					<option value="" disabled>{t('tn.teams.pick')}</option>
					{#each data.clubTeams as ct (ct.id)}<option value={ct.id}>{ct.name}</option>{/each}
				</select>
				{#if run.fields.team_id}<span class="mt-1 block text-xs text-error">{run.fields.team_id}</span>{/if}
			</div>
		{:else}
			<Field label={t('tn.teams.f.name')} bind:value={foreign.foreign_name} error={run.fields.foreign_name} required />
			<Field label={t('tn.teams.f.contact_name')} bind:value={foreign.foreign_contact_name} error={run.fields.foreign_contact_name} required />
			<Field label={t('tn.teams.f.contact_email')} type="email" bind:value={foreign.foreign_contact_email} error={run.fields.foreign_contact_email} required />
			<Field label={t('tn.teams.f.contact_phone')} type="tel" bind:value={foreign.foreign_contact_phone} error={run.fields.foreign_contact_phone} />
			<div class="grid grid-cols-2 gap-3">
				<Field label={t('tn.teams.f.primary')} placeholder="#rrggbb" bind:value={foreign.foreign_primary_color} error={run.fields.foreign_primary_color} />
				<Field label={t('tn.teams.f.secondary')} placeholder="#rrggbb" bind:value={foreign.foreign_secondary_color} error={run.fields.foreign_secondary_color} />
			</div>
		{/if}
		<div class="modal-action mt-2 flex justify-end gap-2">
			<button class="btn btn-outline" type="button" onclick={() => (addOpen = false)}>{t('common.cancel')}</button>
			<button class="btn btn-primary" type="submit" disabled={run.busy}>{t('tn.teams.add')}</button>
		</div>
	</form>
</Modal>

<Modal bind:open={renameOpen} title={t('tn.teams.rename')}>
	<form class="grid gap-3" onsubmit={rename}>
		{#if run.error && !Object.keys(run.fields).length}<Alert kind="error">{run.error}</Alert>{/if}
		<Field label={t('tn.teams.f.name')} bind:value={newName} error={run.fields.name} required />
		<div class="modal-action mt-2 flex justify-end gap-2">
			<button class="btn btn-outline" type="button" onclick={() => (renameOpen = false)}>{t('common.cancel')}</button>
			<button class="btn btn-primary" type="submit" disabled={run.busy}>{t('common.save')}</button>
		</div>
	</form>
</Modal>

<Modal bind:open={withdrawOpen} title={t('tn.teams.withdraw_title', { name: withdrawing?.name ?? '' })}>
	<form class="grid gap-3" onsubmit={(e) => { e.preventDefault(); withdraw(); }}>
		{#if run.error}<Alert kind="error">{run.error}</Alert>{/if}
		<div class="form-control w-full">
			<label class="label" for="withdraw-reason"><span class="label-text">{t('tn.teams.withdraw_reason')}</span></label>
			<textarea id="withdraw-reason" class="textarea textarea-bordered min-h-20 w-full" bind:value={withdrawReason}></textarea>
		</div>
		<div class="modal-action mt-2 flex justify-end gap-2">
			<button class="btn btn-outline" type="button" onclick={() => (withdrawOpen = false)}>{t('common.cancel')}</button>
			<button class="btn btn-warning" type="submit" disabled={run.busy}>{t('tn.teams.withdraw')}</button>
		</div>
	</form>
</Modal>

<Modal bind:open={deleteOpen} title={t('tn.teams.delete_title')}>
	<div class="grid gap-3">
		{#if run.error}<Alert kind="error">{run.error}</Alert>{/if}
		<p>{t('tn.teams.delete_body', { name: deleting?.name ?? '' })}</p>
		<div class="modal-action mt-2 flex justify-end gap-2">
			<button class="btn btn-outline" type="button" onclick={() => (deleteOpen = false)}>{t('common.cancel')}</button>
			<button class="btn btn-error gap-2" type="button" disabled={run.busy} onclick={remove}><Trash2 size={16} /> {t('common.delete')}</button>
		</div>
	</div>
</Modal>
