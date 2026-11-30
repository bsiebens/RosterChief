<script lang="ts">
	import { Eraser, FileText, Flag, Hand, Pencil, Plus, Printer, Trash2, TriangleAlert, UserPlus, Wand2, X } from '@lucide/svelte';
	import Alert from '#lib/components/Alert.svelte';
	import NoticeAlert from '#lib/components/NoticeAlert.svelte';
	import EntityPicker from '#lib/components/EntityPicker.svelte';
	import Field from '#lib/components/Field.svelte';
	import Modal from '#lib/components/Modal.svelte';
	import { statusPill } from '#lib/components/tournaments/headerBadge.svelte';
	import { usePageHeader } from '#lib/header.svelte.ts';
	import { getLang, t } from '#lib/i18n.svelte.ts';
	import { pageTitle } from '#lib/title.svelte.ts';
	import { fmtDay, fmtTime, numOrNull, Runner, toLocalInput } from '#lib/tournaments.svelte.ts';
	import type { PlannedGame, PoolReferee, RefereeProblem, TimeOff } from './+page.server.ts';

	let { data } = $props();
	const tn = $derived(data.tournament);
	const plan = $derived(data.planning);
	const canOperate = $derived(tn.can_operate);
	const base = $derived(`/tournaments/${tn.id}/referees`);
	const run = new Runner();

	// --- rules
	let s = $state({ per_match: '2', max_consecutive: '2', break_minutes: '30', turnaround_minutes: '0' });
	$effect(() => {
		const v = data.planning?.settings;
		if (v) s = { per_match: String(v.per_match), max_consecutive: String(v.max_consecutive), break_minutes: String(v.break_minutes), turnaround_minutes: String(v.turnaround_minutes) };
	});
	const putRules = (opts: { notice?: string; reload?: boolean }) =>
		run.put(`${base}/settings`, { per_match: Number(s.per_match), max_consecutive: Number(s.max_consecutive), break_minutes: Number(s.break_minutes), turnaround_minutes: Number(s.turnaround_minutes) }, undefined, opts);
	async function saveRules(e: SubmitEvent) {
		e.preventDefault();
		await putRules({ notice: t('tn.ref.rules_saved') });
	}

	// --- planning
	/** Only games that have not started are planned (and cleared). */
	const hasOpenGames = $derived(!!plan?.games.some((g) => g.match.status === 'scheduled'));
	let rulesForm = $state<HTMLFormElement>();
	async function generate() {
		// The button sits with the rules, so what is typed there applies: save changes before planning.
		const saved = data.planning!.settings;
		if (Object.entries(s).some(([key, value]) => Number(value) !== saved[key as keyof typeof s])) {
			if (!rulesForm?.reportValidity() || !(await putRules({ reload: false }))) return;
		}
		await run.post<{ assigned_count: number; open_places: number }>(`${base}/generate`, {}, (d) => void (run.notice = t(d?.open_places ? 'tn.ref.planned_open' : 'tn.ref.planned', { n: d?.assigned_count ?? 0, open: d?.open_places ?? 0 })), { notice: '' });
	}
	let clearOpen = $state(false);
	async function clearAll() {
		if (await run.post<{ cleared_count: number }>(`${base}/clear`, {}, (d) => void (run.notice = t('tn.ref.cleared', { n: d?.cleared_count ?? 0 })), { notice: '' })) clearOpen = false;
	}

	// --- payment
	let fee = $state('0');
	$effect(() => {
		fee = data.planning?.fee ?? '0';
	});
	let formLang = $state<string>(getLang());
	const money = (amount: string) => `€ ${Number(amount).toFixed(2)}`;
	const paymentPdf = (id?: string) => `/api/v1/tournaments/${tn.id}/referees/pdf/payment?lang=${formLang}${id ? `&referee_id=${id}` : ''}`;
	async function saveFee(e: SubmitEvent) {
		e.preventDefault();
		await run.put(`${base}/fee`, { fee: String(fee || 0) }, undefined, { notice: '' });
	}

	// --- pool
	let open = $state(false);
	let editing = $state<PoolReferee | null>(null);
	let external = $state(false);
	let f = $state({ member_id: '', external_name: '', max_games_per_day: '', fee: '', note: '', off: [] as TimeOff[] });
	function openForm(referee: PoolReferee | null, outside = false) {
		editing = referee;
		external = referee ? referee.is_external : outside;
		f = referee
			? { member_id: referee.member_id ?? '', external_name: referee.is_external ? referee.name : '', max_games_per_day: referee.max_games_per_day === null ? '' : String(referee.max_games_per_day), fee: referee.fee ?? '', note: referee.note, off: referee.unavailable.map((o) => ({ ...o })) }
			: { member_id: '', external_name: '', max_games_per_day: '', fee: '', note: '', off: [] };
		run.clear();
		open = true;
	}
	const addOff = () => {
		const day = tn.days[0];
		f.off.push({ date: day?.date ?? tn.start_date, start: day?.starts_at.slice(0, 5) ?? '09:00', end: '12:00' });
	};
	async function save(e: SubmitEvent) {
		e.preventDefault();
		const price = String(f.fee ?? '').trim();
		const common = { unavailable: f.off, max_games_per_day: numOrNull(f.max_games_per_day), note: f.note.trim(), fee: price || null };
		const ok = editing
			? await run.patch(`${base}/${editing.id}`, { ...common, ...(external ? { external_name: f.external_name.trim() } : {}) })
			: await run.post(base, { ...common, ...(external ? { external_name: f.external_name.trim() } : { member_id: f.member_id || null }) });
		if (ok) open = false;
	}
	let delRef = $state<PoolReferee | null>(null);
	let delOpen = $state(false);
	async function remove() {
		if (delRef && (await run.del(`${base}/${delRef.id}`))) delOpen = false;
	}
	const duration = (minutes: number) => (minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ''}`);

	// --- the games
	let filter = $state('all');
	const shown = $derived(
		(plan?.games ?? []).filter((g) => (filter === 'all' ? true : filter === 'open' ? g.missing > 0 || g.referees.some((r) => r.problems.length) : g.referees.some((r) => r.referee_id === filter)))
	);
	const days = $derived.by(() => {
		const out: { date: string; games: PlannedGame[] }[] = [];
		for (const game of shown) {
			const date = toLocalInput(game.starts_at).slice(0, 10);
			if (out.at(-1)?.date !== date) out.push({ date, games: [] });
			out.at(-1)!.games.push(game);
		}
		return out;
	});
	/** One choice box per place a game needs, plus one per referee beyond that. */
	const slots = (game: PlannedGame) => {
		const chosen = game.referees.filter((r) => r.referee_id);
		return Array.from({ length: Math.max(game.required, chosen.length) }, (_, i) => chosen[i] ?? null);
	};
	const why = (problems: RefereeProblem[]) => problems.map((p) => t(`tn.ref.p.${p}`)).join(', ');
	async function setRequired(game: PlannedGame, value: string, select: HTMLSelectElement) {
		const ok = await run.put(`/tournaments/${tn.id}/matches/${game.match.id}/referees/required`, { required: numOrNull(value) });
		if (!ok) select.value = String(game.required_override ?? '');
	}
	async function choose(game: PlannedGame, index: number, id: string, select: HTMLSelectElement) {
		const ids: string[] = slots(game).map((r) => r?.referee_id ?? '');
		const before = ids[index];
		ids[index] = id;
		const ok = await run.put(`/tournaments/${tn.id}/matches/${game.match.id}/referees`, { referee_ids: ids.filter(Boolean) });
		if (!ok) select.value = before;
	}

	usePageHeader(() => ({ badge: statusPill, title: tn.name, context: t('tn.ref.context', { n: data.planning?.referees.length ?? 0, open: data.planning?.open_places ?? 0 }), contextShort: t('tn.ref.context_short', { open: data.planning?.open_places ?? 0 }) }));
</script>

<svelte:head><title>{pageTitle(t('tn.tab.referees'))}</title></svelte:head>

<div class="grid gap-4">
	{#if !plan}
		<Alert kind="error">{t('common.error.generic')}</Alert>
	{:else}
		<section class="card card-body gap-3">
			<div class="flex flex-wrap items-center justify-between gap-3">
				<h2 class="font-display text-sm font-extrabold tracking-[.1em] text-ink uppercase">{t('tn.ref.pool')}</h2>
				{#if canOperate}
					<div class="flex flex-wrap gap-2">
						<button class="btn btn-outline btn-sm gap-1.5" type="button" onclick={() => openForm(null, true)}><Plus size={14} /> {t('tn.ref.add_external')}</button>
						<button class="btn btn-primary btn-sm gap-1.5" type="button" onclick={() => openForm(null)}><UserPlus size={14} /> {t('tn.ref.add_member')}</button>
					</div>
				{/if}
			</div>
			{#if !plan.referees.length}
				<div class="grid justify-items-center gap-2 py-6 text-center text-muted"><Flag size={28} /><p>{t('tn.ref.pool_empty')}</p></div>
			{:else}
				<ul class="grid gap-2 md:grid-cols-2 2xl:grid-cols-3">
					{#each plan.referees as r (r.id)}
						<li class="flex items-start gap-3 rounded-lg border border-line p-3">
							<div class="min-w-0 flex-1">
								<div class="flex flex-wrap items-center gap-2">
									<strong class="font-display text-ink">{r.name}</strong>
									{#if r.is_external}<span class="badge badge-sm badge-outline">{t('tn.ref.external')}</span>{/if}
									{#if r.warning_count}<span class="badge badge-sm badge-warning">{t('tn.ref.warnings', { n: r.warning_count })}</span>{/if}
								</div>
								<p class="font-mono text-xs text-muted">{t('tn.ref.games')}: {r.game_count} · {duration(r.minutes)}{r.max_games_per_day ? ` · ${t('tn.ref.max_short', { n: r.max_games_per_day })}` : ''}</p>
								{#if r.unavailable.length}<p class="text-xs text-muted">{t('tn.ref.time_off')}: {r.unavailable.map((o) => `${fmtDay(o.date)} ${o.start}–${o.end}`).join(', ')}</p>{/if}
								{#if r.note}<p class="truncate text-xs text-muted">{r.note}</p>{/if}
							</div>
							<div class="flex items-center gap-1">
								<a class="btn btn-outline btn-xs btn-square" href="/api/v1/tournaments/{tn.id}/referees/pdf/personal?referee_id={r.id}" target="_blank" rel="noopener" aria-label={t('tn.ref.sheet_named', { name: r.name })} title={t('tn.ref.sheet_named', { name: r.name })}><Printer size={13} /></a>
								{#if canOperate}
									<button class="btn btn-outline btn-xs btn-square" type="button" aria-label={t('tn.ref.edit_named', { name: r.name })} onclick={() => openForm(r)}><Pencil size={13} /></button>
									<button class="btn btn-outline btn-error btn-xs btn-square" type="button" aria-label={t('tn.ref.delete_named', { name: r.name })} onclick={() => { delRef = r; run.clear(); delOpen = true; }}><Trash2 size={13} /></button>
								{/if}
							</div>
						</li>
					{/each}
				</ul>
			{/if}
		</section>

		<form class="card card-body gap-3" bind:this={rulesForm} onsubmit={saveRules}>
			<h2 class="font-display text-sm font-extrabold tracking-[.1em] text-ink uppercase">{t('tn.ref.rules')}</h2>
			<fieldset class="grid items-end gap-3 sm:grid-cols-2 xl:grid-cols-4" disabled={!canOperate}>
				<Field label={t('tn.ref.per_match')} type="number" min="1" max="10" bind:value={s.per_match} error={run.fields.per_match} required />
				<Field label={t('tn.ref.max_consecutive')} type="number" min="1" max="50" bind:value={s.max_consecutive} error={run.fields.max_consecutive} required />
				<Field label={t('tn.ref.break')} type="number" min="0" max="720" bind:value={s.break_minutes} error={run.fields.break_minutes} required />
				<Field label={t('tn.ref.turnaround')} type="number" min="0" max="240" bind:value={s.turnaround_minutes} error={run.fields.turnaround_minutes} required />
			</fieldset>
			<p class="text-xs text-muted">{t('tn.ref.rules_help', { games: plan.settings.max_consecutive, break: plan.settings.break_minutes })}</p>
			<NoticeAlert message={run.notice} onhide={() => (run.notice = '')} />
			{#if run.error && !open && !delOpen && !clearOpen}<Alert kind="error">{run.error}</Alert>{/if}
			{#if canOperate && plan.games.length && !hasOpenGames}<Alert kind="info">{t('tn.ref.nothing_to_plan')}</Alert>{/if}
			{#if canOperate}
				<div class="flex flex-wrap justify-end gap-2">
					<button class="btn btn-outline btn-error mr-auto gap-2" type="button" disabled={!hasOpenGames} onclick={() => { run.clear(); clearOpen = true; }}><Eraser size={16} /> {t('tn.ref.clear')}</button>
					<button class="btn btn-outline" type="submit" disabled={run.busy}>{t('tn.ref.save_rules')}</button>
					<button class="btn btn-primary gap-2" type="button" disabled={run.busy || !plan.referees.length || !hasOpenGames} onclick={generate}><Wand2 size={16} /> {t('tn.ref.plan')}</button>
				</div>
			{/if}
		</form>

		<section class="card overflow-hidden">
			<div class="grid gap-3 p-4">
				<h2 class="font-display text-sm font-extrabold tracking-[.1em] text-ink uppercase">{t('tn.ref.payment')}</h2>
				<form class="flex flex-wrap items-end gap-3" onsubmit={saveFee}>
					<div class="w-48"><Field label={t('tn.ref.fee')} type="number" min="0" max="9999" step="0.01" bind:value={fee} error={run.fields.fee} disabled={!canOperate} required /></div>
					{#if canOperate}<button class="btn btn-outline" type="submit" disabled={run.busy}>{t('tn.ref.save_fee')}</button>{/if}
				</form>
				<p class="text-xs text-muted">{t('tn.ref.payment_help')}</p>
			</div>
			{#if plan.referees.length}
				<div class="overflow-x-auto">
					<table class="table [&_td]:align-middle">
						<thead><tr><th>{t('tn.ref.name')}</th><th class="text-right">{t('tn.ref.games')}</th><th class="text-right">{t('tn.ref.amount')}</th><th><span class="sr-only">{t('tn.ref.print_form')}</span></th></tr></thead>
						<tbody>
							{#each plan.referees as r (r.id)}
								<tr>
									<td class="font-semibold text-ink">{r.name}</td>
									<td class="text-right font-mono text-xs">{r.game_count}</td>
									<td class="text-right font-mono text-xs {r.fee === null ? '' : 'font-bold'}">{money(r.amount)}</td>
									<td class="text-right"><a class="btn btn-outline btn-xs gap-1" href={paymentPdf(r.id)} target="_blank" rel="noopener" aria-label={t('tn.ref.form_named', { name: r.name })}><Printer size={13} aria-hidden="true" /> {t('tn.ref.print_form')}</a></td>
								</tr>
							{/each}
							<tr><td class="font-semibold text-ink" colspan="2">{t('tn.ref.total')}</td><td class="text-right font-mono text-sm font-bold">{money(plan.total_amount)}</td><td></td></tr>
						</tbody>
					</table>
				</div>
				<div class="flex flex-wrap items-center justify-end gap-3 border-t border-line p-4">
					<label class="flex items-center gap-2 text-sm text-muted">{t('tn.ref.form_lang')}
						<select class="select select-sm w-auto" bind:value={formLang}>
							<option value="en">English</option>
							<option value="nl">Nederlands</option>
							<option value="fr">Français</option>
						</select>
					</label>
					<a class="btn btn-primary gap-2" href={paymentPdf()} target="_blank" rel="noopener"><Printer size={16} aria-hidden="true" /> {t('tn.ref.print_forms')}</a>
				</div>
			{/if}
		</section>

		<section class="card overflow-hidden">
			<div class="flex flex-wrap items-center justify-between gap-3 p-4">
				<h2 class="font-display text-sm font-extrabold tracking-[.1em] text-ink uppercase">{t('tn.ref.planning')}</h2>
				{#if plan.games.length}
					<div class="flex flex-wrap items-center gap-2">
						<a class="btn btn-outline btn-sm gap-1.5" href="/api/v1/tournaments/{tn.id}/referees/pdf" target="_blank" rel="noopener"><Printer size={14} aria-hidden="true" /> {t('tn.ref.print_planning')}</a>
						<a class="btn btn-outline btn-sm gap-1.5" href="/api/v1/tournaments/{tn.id}/referees/pdf/personal" target="_blank" rel="noopener"><FileText size={14} aria-hidden="true" /> {t('tn.ref.print_sheets')}</a>
						<label class="flex items-center gap-2 text-sm text-muted">{t('tn.ref.filter')}
							<select class="select select-bordered select-sm" bind:value={filter}>
								<option value="all">{t('tn.ref.filter_all')}</option>
								<option value="open">{t('tn.ref.filter_open')}</option>
								{#each plan.referees as r (r.id)}<option value={r.id}>{r.name}</option>{/each}
							</select>
						</label>
					</div>
				{/if}
			</div>
			{#if plan.unscheduled_count || plan.warning_count}
				<div class="grid gap-2 px-4 pb-4">
					{#if plan.unscheduled_count}<Alert kind="info">{t('tn.ref.unscheduled', { n: plan.unscheduled_count })}</Alert>{/if}
					{#if plan.warning_count}<Alert kind="warning">{t('tn.ref.has_warnings')}</Alert>{/if}
				</div>
			{/if}
			{#if !plan.games.length}
				<p class="border-t border-line px-4 py-10 text-center text-muted">{t('tn.ref.planning_empty')}</p>
			{:else if !shown.length}
				<p class="border-t border-line px-4 py-6 text-center text-muted">{t('tn.ref.filter_none')}</p>
			{/if}
			{#each days as day (day.date)}
				<div>
					<h3 class="border-y border-line bg-subhead px-4 py-2 font-display text-sm font-extrabold tracking-[.08em] text-ink uppercase">{fmtDay(day.date)}</h3>
					<ul>
						{#each day.games as game (game.match.id)}
							<li class="grid gap-3 border-b border-rule px-4 py-3 last:border-b-0 lg:grid-cols-[8rem_minmax(0,1fr)_minmax(0,1.4fr)] {game.missing ? 'bg-row-warn' : ''}">
								<div>
									<p class="font-mono text-sm font-semibold text-ink">{fmtTime(game.starts_at)}–{fmtTime(game.ends_at)}</p>
									<p class="text-xs text-muted">{game.match.field?.name ?? ''}</p>
								</div>
								<div class="min-w-0">
									<p class="font-semibold text-ink">{game.match.home_display} – {game.match.away_display}</p>
									<p class="text-xs text-muted">{game.match.group?.name ?? ''}{game.match.group && game.match.round_label ? ' · ' : ''}{game.match.round_label}</p>
									<label class="mt-1 flex items-center gap-2 text-xs text-muted">{t('tn.ref.needed')}
										<select class="select select-bordered select-sm w-auto {game.required_override === null ? '' : 'font-semibold text-ink'}" value={String(game.required_override ?? '')} disabled={!canOperate || run.busy} onchange={(e) => setRequired(game, e.currentTarget.value, e.currentTarget)}>
											<option value="">{t('tn.ref.needed_default', { n: plan.settings.per_match })}</option>
											{#each Array.from({ length: 11 }, (_, n) => n) as n (n)}<option value={String(n)}>{n}</option>{/each}
										</select>
									</label>
								</div>
								<div class="grid content-start gap-2 sm:grid-cols-2">
									{#each slots(game) as slot, i (`${i}-${slot?.referee_id ?? ''}`)}
										<div class="min-w-0">
											<div class="flex items-center gap-1.5">
												<select class="select select-bordered select-sm w-full min-w-0 {slot?.problems.length ? 'select-error' : ''}" aria-label={t('tn.ref.slot', { n: i + 1, game: `${game.match.home_display} – ${game.match.away_display}` })} value={slot?.referee_id ?? ''} disabled={!canOperate || run.busy} onchange={(e) => choose(game, i, e.currentTarget.value, e.currentTarget)}>
													<option value="">{t('tn.ref.open_slot')}</option>
													{#each plan.referees as r (r.id)}
														{#if r.id === slot?.referee_id || !game.referees.some((x) => x.referee_id === r.id)}
															<option value={r.id}>{r.name}{game.blocked[r.id] ? ` (${why(game.blocked[r.id])})` : ''}</option>
														{/if}
													{/each}
												</select>
												{#if slot && !slot.auto}<span class="shrink-0 text-muted" title={t('tn.ref.by_hand')} aria-label={t('tn.ref.by_hand')} role="img"><Hand size={14} /></span>{/if}
											</div>
											{#if slot?.problems.length}<p class="mt-1 flex items-start gap-1 text-xs text-warn-text"><TriangleAlert size={12} class="mt-0.5 shrink-0" aria-hidden="true" />{why(slot.problems)}</p>{/if}
										</div>
									{/each}
									{#if !slots(game).length && !game.referees.length}<p class="text-xs text-muted">{t('tn.ref.none_needed')}</p>{/if}
									{#each game.referees.filter((r) => !r.referee_id) as r (r.assignment_id)}<span class="badge badge-outline">{r.name}</span>{/each}
								</div>
							</li>
						{/each}
					</ul>
				</div>
			{/each}
		</section>
	{/if}
</div>

<Modal bind:open title={editing ? t('tn.ref.edit') : external ? t('tn.ref.add_external') : t('tn.ref.add_member')}>
	<form class="grid gap-3" onsubmit={save}>
		{#if run.error && (!Object.keys(run.fields).length || run.fields.unavailable)}<Alert kind="error">{run.error}</Alert>{/if}
		{#if external}
			<Field label={t('tn.ref.name')} bind:value={f.external_name} error={run.fields.external_name ?? run.fields.member_id} required />
		{:else if editing}
			<p class="font-display text-ink">{editing.name}</p>
		{:else}
			<EntityPicker kind="member" name="member_id" label={t('tn.ref.member')} bind:value={f.member_id} error={run.fields.member_id} exclude={plan?.referees.flatMap((r) => (r.member_id ? [r.member_id] : [])) ?? []} />
		{/if}
		<fieldset class="grid gap-2">
			<legend class="label-text text-sm font-medium">{t('tn.ref.time_off')}</legend>
			<p class="text-xs text-muted">{t('tn.ref.time_off_help')}</p>
			{#each f.off as row, i (i)}
				<div class="grid grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1fr)_auto] items-center gap-2">
					<select class="select select-bordered w-full" aria-label={t('tn.ref.day')} bind:value={row.date}>
						{#each tn.days as d (d.date)}<option value={d.date}>{fmtDay(d.date)}</option>{/each}
						{#if !tn.days.some((d) => d.date === row.date)}<option value={row.date}>{fmtDay(row.date)}</option>{/if}
					</select>
					<input class="input input-bordered w-full font-mono" type="time" aria-label={t('tn.ref.from')} bind:value={row.start} required />
					<input class="input input-bordered w-full font-mono" type="time" aria-label={t('tn.ref.to')} bind:value={row.end} required />
					<button class="btn btn-ghost btn-square btn-sm" type="button" aria-label={t('tn.ref.time_off_remove')} onclick={() => f.off.splice(i, 1)}><X size={14} /></button>
				</div>
			{/each}
			<div><button class="btn btn-outline btn-sm gap-1.5" type="button" onclick={addOff}><Plus size={14} /> {t('tn.ref.time_off_add')}</button></div>
		</fieldset>
		<Field label={t('tn.ref.max_per_day')} type="number" min="1" max="100" bind:value={f.max_games_per_day} help={t('tn.ref.max_per_day_help')} error={run.fields.max_games_per_day} />
		<Field label={t('tn.ref.own_fee')} type="number" min="0" max="9999" step="0.01" bind:value={f.fee} help={t('tn.ref.own_fee_help', { fee: money(plan?.fee ?? '0') })} error={run.fields.fee} />
		<Field label={t('tn.ref.note')} bind:value={f.note} help={t('tn.ref.note_help')} error={run.fields.note} />
		<div class="modal-action mt-2 flex justify-end gap-2">
			<button class="btn btn-outline" type="button" onclick={() => (open = false)}>{t('common.cancel')}</button>
			<button class="btn btn-primary" type="submit" disabled={run.busy || (!editing && !external && !f.member_id)}>{t('common.save')}</button>
		</div>
	</form>
</Modal>

<Modal bind:open={clearOpen} title={t('tn.ref.clear')}>
	<div class="grid gap-3">
		{#if run.error}<Alert kind="error">{run.error}</Alert>{/if}
		<p>{t('tn.ref.clear_body')}</p>
		<div class="modal-action mt-2 flex justify-end gap-2">
			<button class="btn btn-outline" type="button" onclick={() => (clearOpen = false)}>{t('common.cancel')}</button>
			<button class="btn btn-error gap-2" type="button" disabled={run.busy} onclick={clearAll}><Eraser size={16} /> {t('tn.ref.clear')}</button>
		</div>
	</div>
</Modal>

<Modal bind:open={delOpen} title={t('tn.ref.delete_title')}>
	<div class="grid gap-3">
		{#if run.error}<Alert kind="error">{run.error}</Alert>{/if}
		<p>{t('tn.ref.delete_body', { name: delRef?.name ?? '', n: delRef?.game_count ?? 0 })}</p>
		<div class="modal-action mt-2 flex justify-end gap-2">
			<button class="btn btn-outline" type="button" onclick={() => (delOpen = false)}>{t('common.cancel')}</button>
			<button class="btn btn-error gap-2" type="button" disabled={run.busy} onclick={remove}><Trash2 size={16} /> {t('common.delete')}</button>
		</div>
	</div>
</Modal>
