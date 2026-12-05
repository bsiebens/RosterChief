<script lang="ts">
	import { invalidateAll } from '$app/navigation';
	import { CircleAlert, CircleCheck, ImagePlus, LoaderCircle, Upload } from '@lucide/svelte';
	import Alert from '#lib/components/Alert.svelte';
	import Modal from '#lib/components/Modal.svelte';
	import { t } from '#lib/i18n.svelte.ts';
	import { api } from '#lib/management-api.ts';
	import type { RosterEntry } from '#lib/teams/server.ts';

	/**
	 * Mass-upload of the player pictures of one team. The files are matched to roster players by file name
	 * ("Jane Doe.jpg", "doe_jane.png"); every match can be changed or skipped before anything is sent. Only the player picture changes.
	 * The pictures are sent one at a time, so each row shows how it is doing. Hovering (or focusing / tapping) a thumbnail shows it large.
	 */
	let { open = $bindable(false), roster, teamId, seasonId }: { open: boolean; roster: RosterEntry[]; teamId: string; seasonId: string } = $props();

	type Status = 'idle' | 'waiting' | 'uploading' | 'saved' | 'failed';
	type Row = { file: File; url: string; memberId: string; status: Status; error: string };
	let rows = $state<Row[]>([]);
	let phase = $state<'pick' | 'uploading' | 'done'>('pick');
	let total = $state(0);
	// Bumped when the dialog closes: an upload loop that is still running then stops.
	let run = 0;
	const id = $props.id();

	const fullName = (p: { first_name: string; last_name: string }) => `${p.first_name} ${p.last_name}`.trim();

	const tokens = (s: string) =>
		s
			.normalize('NFD')
			.replace(/\p{M}/gu, '')
			.toLowerCase()
			.replace(/\.[a-z0-9]+$/, '')
			.split(/[^a-z0-9]+/)
			.filter(Boolean);

	/** The roster player whose first and last name words all appear in the file name (the longest name wins a tie); '' when none or unclear. */
	function match(filename: string): string {
		const have = new Set(tokens(filename));
		const hits = roster
			.map((p) => ({ p, words: [...tokens(p.first_name), ...tokens(p.last_name)] }))
			.filter(({ words }) => words.length > 0 && words.every((w) => have.has(w)))
			.sort((a, b) => b.words.length - a.words.length);
		if (hits.length === 0) return '';
		if (hits.length > 1 && hits[0].words.length === hits[1].words.length) return '';
		return hits[0].p.member_id;
	}

	function clear() {
		run++;
		hidePreview();
		for (const r of rows) URL.revokeObjectURL(r.url);
		rows = [];
		phase = 'pick';
	}

	function onPick(e: Event & { currentTarget: HTMLInputElement }) {
		const files = [...(e.currentTarget.files ?? [])];
		e.currentTarget.value = '';
		const taken = new Set(rows.map((r) => r.memberId).filter(Boolean));
		for (const file of files) {
			let memberId = match(file.name);
			// A second picture for a player who already has one in the list is left for the user to decide.
			if (memberId && taken.has(memberId)) memberId = '';
			if (memberId) taken.add(memberId);
			rows.push({ file, url: URL.createObjectURL(file), memberId, status: 'idle', error: '' });
		}
	}

	function skip(i: number) {
		hidePreview();
		URL.revokeObjectURL(rows[i].url);
		rows.splice(i, 1);
	}

	const chosen = $derived(rows.filter((r) => r.memberId));
	const duplicates = $derived(new Set(chosen.map((r) => r.memberId)).size !== chosen.length);
	const unmatched = $derived(rows.length - chosen.length);
	const saved = $derived(rows.filter((r) => r.status === 'saved').length);
	const failed = $derived(rows.filter((r) => r.status === 'failed').length);
	const handled = $derived(saved + failed);
	// While sending and afterwards only the pictures that were sent are listed; skipped ones stay home.
	const listed = $derived(phase === 'pick' ? rows : rows.filter((r) => r.status !== 'idle'));

	async function upload(e: SubmitEvent) {
		e.preventDefault();
		if (phase !== 'pick' || !chosen.length || duplicates) return;
		const queue = [...chosen];
		const mine = run;
		hidePreview();
		total = queue.length;
		for (const r of queue) r.status = 'waiting';
		phase = 'uploading';
		for (const r of queue) {
			if (mine !== run) break;
			r.status = 'uploading';
			const form = new FormData();
			form.append('files', r.file);
			form.append('member_ids', r.memberId);
			if (seasonId) form.set('season_id', seasonId);
			const res = await api<{ saved: number; rows: { ok: boolean; error: string | null }[] }>('POST', `/teams/${teamId}/player-photos`, { form });
			const row = res.data?.rows[0];
			r.status = res.ok && row?.ok ? 'saved' : 'failed';
			if (r.status === 'failed') r.error = row?.error || (res.message && res.message !== 'network' ? res.message : t('common.error.generic'));
		}
		if (mine === run) phase = 'done';
		await invalidateAll();
	}

	// -- the large version of a thumbnail: a popover, so it sits above the dialog --
	let preview = $state<{ url: string; left: number; top: number; size: number } | null>(null);
	let previewEl: HTMLDivElement | undefined = $state();
	function showPreview(url: string, target: HTMLElement) {
		const r = target.getBoundingClientRect();
		const size = Math.min(384, window.innerWidth - 16, window.innerHeight - 16);
		const left = Math.max(8, Math.min(r.right + 12, window.innerWidth - size - 8));
		// Beside the thumbnail when there is room; on a narrow screen below or above it, so the thumbnail stays visible.
		const beside = left >= r.right;
		const wanted = beside ? r.top + r.height / 2 - size / 2 : r.bottom + 12 + size <= window.innerHeight ? r.bottom + 12 : r.top - size - 12;
		preview = { url, left, top: Math.max(8, Math.min(wanted, window.innerHeight - size - 8)), size };
	}
	function hidePreview() {
		preview = null;
	}
	$effect(() => {
		if (preview && previewEl && !previewEl.matches(':popover-open')) previewEl.showPopover();
	});
</script>

<Modal bind:open title={t('teampage.pp.title')} wide onclose={clear}>
	<form class="grid gap-3" onsubmit={upload}>
		{#if phase === 'pick'}
			<p class="text-sm text-muted">{t('teampage.pp.intro')}</p>
			<div>
				<label class="btn btn-outline gap-2" for="{id}-files"><ImagePlus size={16} aria-hidden="true" /> {t('teampage.pp.choose')}</label>
				<input id="{id}-files" type="file" multiple accept="image/jpeg,image/png,image/webp" class="sr-only" onchange={onPick} />
			</div>
		{:else if phase === 'uploading'}
			<div class="grid gap-1.5" role="status">
				<p class="flex items-center gap-2 text-sm font-semibold text-ink"><LoaderCircle size={16} class="animate-spin" aria-hidden="true" /> {t('teampage.pp.uploading', { n: Math.min(handled + 1, total), total })}</p>
				<progress class="h-2 w-full accent-club" value={handled} max={total}></progress>
				<p class="text-xs text-muted">{t('teampage.pp.keep_open')}</p>
			</div>
		{:else}
			<div class="grid gap-2" role="status">
				{#if saved}<Alert kind="success">{saved === 1 ? t('teampage.pp.saved_one') : t('teampage.pp.saved', { n: saved })}</Alert>{/if}
				{#if failed}<Alert kind="error">{failed === 1 ? t('teampage.pp.failed_one') : t('teampage.pp.failed', { n: failed })}</Alert>{/if}
			</div>
		{/if}

		{#if listed.length}
			<ul class="divide-y divide-rule rounded-lg border border-line">
				{#each listed as r, i (r.url)}
					<li class="flex flex-wrap items-center gap-3 px-3 py-2">
						<button
							type="button"
							class="shrink-0 cursor-zoom-in rounded-full focus-visible:ring-2 focus-visible:ring-club"
							aria-label={t('teampage.pp.preview', { name: r.file.name })}
							onpointerenter={(e) => e.pointerType === 'mouse' && showPreview(r.url, e.currentTarget)}
							onpointerleave={hidePreview}
							onclick={(e) => showPreview(r.url, e.currentTarget)}
							onfocus={(e) => e.currentTarget.matches(':focus-visible') && showPreview(r.url, e.currentTarget)}
							onblur={hidePreview}>
							<img src={r.url} alt="" class="h-14 w-14 rounded-full object-cover object-top" />
						</button>
						<span class="min-w-0 flex-1 truncate text-sm" title={r.file.name}>{r.file.name}</span>
						{#if phase === 'pick'}
							<select class="select select-bordered select-sm w-full sm:w-64 {r.memberId ? '' : 'select-warning'}" aria-label={t('teampage.pp.col_player')} bind:value={r.memberId}>
								<option value="">{t('teampage.pp.none')}</option>
								{#each roster as p (p.member_id)}<option value={p.member_id}>{fullName(p)}</option>{/each}
							</select>
							<button class="btn btn-ghost btn-xs" type="button" onclick={() => skip(i)}>{t('teampage.pp.skip')}</button>
						{:else}
							{@const player = roster.find((p) => p.member_id === r.memberId)}
							<span class="truncate text-sm font-semibold text-ink sm:w-48">{player ? fullName(player) : ''}</span>
							<span class="flex items-center gap-1.5 text-sm sm:w-28 {r.status === 'saved' ? 'text-ok-text' : r.status === 'failed' ? 'text-error' : 'text-muted'}">
								{#if r.status === 'uploading'}<LoaderCircle size={16} class="animate-spin" aria-hidden="true" />{:else if r.status === 'saved'}<CircleCheck size={16} aria-hidden="true" />{:else if r.status === 'failed'}<CircleAlert size={16} aria-hidden="true" />{/if}
								{t(`teampage.pp.status.${r.status}`)}
							</span>
							{#if r.error}<p class="w-full text-xs text-error">{r.error}</p>{/if}
						{/if}
					</li>
				{/each}
			</ul>
		{/if}
		{#if phase === 'pick'}
			{#if unmatched}<p class="text-sm text-warning">{t('teampage.pp.unmatched', { n: unmatched })}</p>{/if}
			{#if duplicates}<p class="text-sm text-error">{t('teampage.pp.duplicate')}</p>{/if}
		{/if}

		<div class="modal-action mt-2 flex justify-end gap-2">
			{#if phase === 'done'}
				<button class="btn btn-primary" type="button" onclick={() => (open = false)}>{t('teampage.pp.close')}</button>
			{:else}
				<button class="btn btn-outline" type="button" onclick={() => (open = false)}>{t('common.cancel')}</button>
				<button class="btn btn-primary gap-2" type="submit" disabled={phase === 'uploading' || chosen.length === 0 || duplicates}>
					<Upload size={16} aria-hidden="true" />
					{chosen.length === 1 ? t('teampage.pp.submit_one') : t('teampage.pp.submit', { n: chosen.length })}
				</button>
			{/if}
		</div>
	</form>
	{#if preview}
		<div bind:this={previewEl} popover="manual" class="pointer-events-none fixed inset-auto m-0 overflow-hidden rounded-xl border border-line bg-ink p-0 shadow-2xl" style="left: {preview.left}px; top: {preview.top}px; width: {preview.size}px; height: {preview.size}px">
			<img src={preview.url} alt="" class="h-full w-full object-contain" />
		</div>
	{/if}
</Modal>
