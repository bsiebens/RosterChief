<script lang="ts">
	import { afterNavigate } from '$app/navigation';
	import { ArrowLeft, Menu } from '@lucide/svelte';
	import { header, headerBack } from '#lib/header.svelte.ts';
	import AppSwitcher from '#lib/components/AppSwitcher.svelte';
	import PhoneHeader from '#lib/components/mobile/PhoneHeader.svelte';
	import PortalNav from '#lib/components/PortalNav.svelte';
	import PortalRail from '#lib/components/PortalRail.svelte';
	import { rememberApp } from '#lib/landing.ts';
	import Sidebar from '#lib/components/Sidebar.svelte';
	import AccountMenu from '#lib/components/AccountMenu.svelte';
	import ReauthDialog from '#lib/components/ReauthDialog.svelte';
	import ReleaseNotesDialog from '#lib/components/ReleaseNotesDialog.svelte';
	import ClubCrest from '#lib/components/ClubCrest.svelte';
	import NotificationBell from '#lib/components/NotificationBell.svelte';
	import LangSwitcher from '#lib/components/LangSwitcher.svelte';
	import { chatEnabled } from '#lib/chat.ts';
	import { invalidateAll } from '$app/navigation';
	import { isStandalone, pullRefresh } from '#lib/pull-refresh.ts';
	import { chatList } from '#lib/chat.svelte.ts';
	import { t } from '#lib/i18n.svelte.ts';

	import { page } from '$app/state';

	let { data, children } = $props();

	const a = $derived(data.auth);
	const email = $derived(a.status === 'anonymous' || a.status === 'mfa_pending' ? '' : a.user.email);
	// The full club shell needs the /me payload; pickers, no-access and MFA enrolment get the plain top bar only.
	const club = $derived(data.mode === 'club' && a.status === 'authenticated' ? data.branding : null);
	const parent = $derived(page.url.pathname === '/member' || page.url.pathname.startsWith('/member/'));
	const coach = $derived(page.url.pathname === '/coach' || page.url.pathname.startsWith('/coach/') || page.url.searchParams.get('view') === 'coach');
	const portal = $derived(parent ? 'parent' : coach ? 'coach' : null);
	const clubShell = $derived(club && (data.me || portal));
	const management = $derived(clubShell && !portal);
	const home = $derived(parent ? '/member' : coach ? '/coach' : '/');
	const season = $derived(parent ? page.data.home?.season : page.data.coach?.season);
	const shopEnabled = $derived(parent && (data.me ? data.shopOpen === true : a.status === 'authenticated' && a.memberShopEnabled === true));
	// Chat: the nav entries and the unread badges (one shared list poller, started while the shell is open).
	// a parent-only account has no `me`: the portal access answer says whether chat is on for it
	/** Pull to refresh, only in the portal apps and only when installed (a browser has its own reload). */
	function pullRefreshIf(node: HTMLElement, refresh: (() => Promise<unknown>) | null) {
		return refresh && isStandalone() ? pullRefresh(node, refresh) : { destroy() {} };
	}
	const chatOn = $derived(chatEnabled(data.me) || (!data.me && a.status === 'authenticated' && a.memberChatEnabled === true));
	$effect(() => (chatOn ? chatList.acquire() : undefined));
	// The title row stays on one line: when the full context line does not fit next to the title, the page's short form is shown.
	let titleRoom = $state(0);
	let titleWidth = $state(0);
	let contextWidth = $state(0);
	let badgeWidth = $state(0);
	const shortContext = $derived(!!header.contextShort && titleWidth + contextWidth + badgeWidth + 32 > titleRoom);
	let navOpen = $state(false);
	afterNavigate(() => { navOpen = false; });
	// People with both a member side and a staff side land in the app they used last (see lib/landing.ts).
	$effect(() => {
		if (!data.me?.has_member_portal_role) return;
		const path = page.url.pathname;
		if (parent) rememberApp('member');
		else if (!path.startsWith('/account') && path !== '/no-access') rememberApp('manage');
	});
</script>

<div class="flex min-h-screen bg-paper font-sans text-slate" class:portal-ui={!!portal} class:portal-coach={coach}>
	{#if clubShell && club}
		{#if portal}
			<div class="hidden xl:block"><Sidebar me={data.me} branding={club} {email} {portal} {shopEnabled} chatEnabled={chatOn} /></div>
			<div class="hidden md:block xl:hidden"><PortalRail me={data.me} branding={club} mode={portal} {shopEnabled} chatEnabled={chatOn} /></div>
		{:else}
			<div class="hidden lg:block"><Sidebar me={data.me} branding={club} {email} {portal} {shopEnabled} chatEnabled={chatOn} /></div>
		{/if}
	{/if}

	<div class="flex min-w-0 flex-1 flex-col">
		{#if clubShell && club && portal}
			<PhoneHeader mode={parent ? 'parent' : 'coach'} title={header.title} context={header.context} actions={header.actions} canSwitch={!!data.me?.has_member_portal_role} />
		{:else if clubShell && club}
			<div class="sticky top-0 z-30 bg-sidebar-bg text-sidebar-fg {portal ? 'md:hidden' : 'lg:hidden'}" class:portal-masthead={!!portal}>
				<div class="flex items-start justify-between gap-2 px-3 pt-3 pb-2 sm:px-5">
					<div class="grid min-w-0 content-start gap-2">
						<a class="flex min-w-0 items-center gap-2.5" href={home}>
							<ClubCrest name={club.name} logoUrl={club.logo_url} size={30} />
							<span class="min-w-0">
								<span class="block truncate font-display text-lg leading-tight font-extrabold tracking-[.06em] uppercase">{club.name}</span>
								{#if portal && (coach || season)}
									<span class="portal-mode-label flex flex-wrap items-center gap-x-2 text-xs">
										{#if coach}<strong class="rounded-full bg-club px-2 py-0.5 font-display text-[11px] tracking-wider text-club-content uppercase">{t('portal.coach_view')}</strong>{/if}
										{#if season}<span>{season}</span>{/if}
									</span>
								{/if}
							</span>
						</a>
					</div>
					<div class="flex shrink-0 items-center gap-1">
						{#if management}
							<details class="relative" bind:open={navOpen}>
								<summary class="grid size-10 cursor-pointer list-none place-items-center rounded hover:bg-sidebar-chip [&::-webkit-details-marker]:hidden" aria-label={t('shell.nav.label')}>
									<Menu size={20} aria-hidden="true" />
								</summary>
								{#if navOpen}
									<div class="absolute right-0 z-20 mt-1 overflow-hidden rounded-md border border-sidebar-hairline shadow-lg" onclick={(event) => { if ((event.target as HTMLElement).closest('a')) navOpen = false; }} role="presentation">
										<Sidebar me={data.me} branding={club} {email} compact />
									</div>
								{/if}
							</details>
						{/if}
						{#if portal}<NotificationBell dark={coach} portal={portal} />{/if}
						{#if !portal}<AccountMenu {email} dark />{/if}
					</div>
				</div>
				{#if data.me?.has_member_portal_role}<div class="px-3 pb-2 sm:px-5"><AppSwitcher member={parent} tone={parent ? 'light' : 'sidebar'} /></div>{/if}
			</div>
		{/if}

		<header class="z-10 min-h-14 shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line bg-white px-3 py-2 sm:px-5 {portal ? 'md:sticky md:top-0 md:min-h-16 md:gap-4 md:px-7' : 'lg:sticky lg:top-0 lg:min-h-16 lg:gap-4 lg:px-7'} {portal ? 'hidden md:flex' : 'flex'} {portal ? 'xl:flex-nowrap' : 'lg:flex-nowrap'}" class:portal-topbar={!!portal}>
			{#if !clubShell}
				<a class="flex shrink-0 items-center gap-2.5" href={home}>
					{#if data.mode === 'club' && data.branding}
						<ClubCrest name={data.branding.name} logoUrl={data.branding.logo_url} size={30} />
						<span class="hidden font-display text-lg font-extrabold tracking-[.08em] text-ink uppercase md:inline">{data.branding.name}</span>
					{:else}
						<img class="h-7 w-7 shrink-0" src="/images/rosterchief-dark.svg" alt="" width="28" height="28" />
						<span class="font-display text-lg font-extrabold tracking-[.1em] text-ink uppercase">RosterChief</span>
					{/if}
				</a>
				<span class="h-6 w-px bg-line" aria-hidden="true"></span>
			{/if}
			<!-- Takes whatever the buttons leave over (basis 0), so its width does not depend on what it shows. The context line gives way first. -->
			<div class="relative flex min-w-[12rem] flex-1 basis-0 items-center gap-x-3" bind:clientWidth={titleRoom}>
				<span class="min-w-0 truncate font-display text-lg font-extrabold text-ink uppercase sm:text-2xl"><span class="inline-block" bind:offsetWidth={titleWidth}>{header.title}</span></span>
				{#if parent && season}<span class="badge badge-outline hidden shrink-0 md:inline-flex">{season}</span>{/if}
				{#if header.context}
					<!-- Never visible: measures the full context line. -->
					<span class="invisible absolute top-0 left-0 size-0 overflow-hidden" aria-hidden="true"><span class="inline-block font-mono text-xs whitespace-nowrap" bind:offsetWidth={contextWidth}>{header.context}</span></span>
					<span class="hidden min-w-0 shrink-[1000] truncate font-mono text-xs text-muted sm:inline">{shortContext ? header.contextShort : header.context}</span>
				{/if}
				<!-- The badge and buttons are snippets owned by the page: while navigating away they can briefly read the next page's data
				     and throw. The boundary swallows that (the next page sets its own header a moment later). -->
				<span class="flex shrink-0 empty:hidden" bind:offsetWidth={badgeWidth}>{#key header.badge}<svelte:boundary>
					{#if header.badge}{@render header.badge()}{/if}
					{#snippet failed()}{/snippet}
				</svelte:boundary>{/key}</span>
			</div>
			<!-- One cluster, so the bell never drops to a row of its own. -->
			<div class="ml-auto flex max-w-full min-w-0 items-center justify-end gap-2">
				{#key header.actions}<svelte:boundary>
					{#if header.actions}
						<div class="flex min-w-0 flex-wrap items-center justify-end gap-2">{@render header.actions()}</div>
					{/if}
					{#snippet failed()}{/snippet}
				</svelte:boundary>{/key}
				{#if headerBack.link}<a class="btn btn-outline gap-2" href={headerBack.link.href}><ArrowLeft size={16} aria-hidden="true" /> {headerBack.link.label}</a>{/if}
				{#if management}<NotificationBell />{/if}
				{#if portal}<div class="hidden md:block"><NotificationBell {portal} /></div>{/if}
			</div>
			{#if !clubShell}<LangSwitcher /><AccountMenu {email} />{/if}
		</header>

		<main class="flex-1 {portal ? 'overflow-x-clip' : ''}" use:pullRefreshIf={portal ? () => invalidateAll() : null}>
			<div class="flex min-w-0 flex-col gap-4 px-3 py-4 sm:px-5 sm:py-5 {portal ? 'md:px-7 md:py-6' : 'lg:px-7 lg:py-6'}">
				<!-- Keyed by path: on navigation the old page is torn down before it can be handed the next page's data (that
				     briefly happens otherwise and crashes pages that read fields only their own data has: the 500 on going back). -->
				{#key page.url.pathname}
					{@render children()}
				{/key}
			</div>
		</main>
		{#if portal}
			<div class="sticky bottom-0 z-20 md:hidden">
				<PortalNav mode={portal} compact {shopEnabled} chatEnabled={chatOn} />
			</div>
		{/if}
	</div>
</div>

<ReauthDialog />
<!-- Admins and staff only (the /me payload is what lets someone into the management app); parent-only accounts have none. -->
{#if club && data.me}<ReleaseNotesDialog />{/if}
