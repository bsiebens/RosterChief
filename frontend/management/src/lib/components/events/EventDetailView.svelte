<script lang="ts">
    import {pageTitle} from '#lib/title.svelte.ts';
    import {enhance} from '$app/forms';
    import { ArrowLeft, Ban, Ellipsis, CalendarClock, ClipboardList, Clock, Flag, MapPin, Paperclip, Pencil, RefreshCw, Repeat, RotateCcw, Shirt, Users } from '@lucide/svelte';
    import Alert from '#lib/components/Alert.svelte';
    import ClubCrest from '#lib/components/ClubCrest.svelte';
    import Modal from '#lib/components/Modal.svelte';
    import Sheet from '#lib/components/portal/Sheet.svelte';
    import CoachAttendance from '#lib/components/coach/CoachAttendance.svelte';
    import {MediaQuery} from 'svelte/reactivity';
    import TabBar from '#lib/components/TabBar.svelte';
    import EventAttachments from '#lib/components/events/EventAttachments.svelte';
    import EventAttendance from '#lib/components/events/EventAttendance.svelte';
    import {canManageSettings} from '#lib/permissions.ts';
    import {kindIcon} from '#lib/officiating-icons.ts';
    import FollowButton from '#lib/components/events/FollowButton.svelte';
    import EventGameSheet from '#lib/components/events/EventGameSheet.svelte';
    import EventLineup from '#lib/components/events/EventLineup.svelte';
    import EventTasks from '#lib/components/events/EventTasks.svelte';
    import {usePageHeader} from '#lib/header.svelte.ts';
    import {getLang, t} from '#lib/i18n.svelte.ts';
    import {scoreText, describeRecurrence, eventEditHref, formatDateTime, formatDay, formatRange, formatTime, kindLabelKey, kindStyle, mapsHref, statusLabelKey, statusStyle} from '#lib/events/types.ts';

    import type {ActionData, PageData} from '../../../routes/(app)/calendar/events/[id]/$types';

    let {data, form}: { data: PageData; form: ActionData } = $props();
    const ev = $derived(data.event);
    const style = $derived(kindStyle(ev.kind));
    const past = $derived(new Date(ev.start).getTime() < Date.now());
    const series = $derived(ev.series ? describeRecurrence(ev.series.recurrence, ev.series.description) : '');
    const mapsLink = $derived(ev.location ? mapsHref(ev.location) : '');
    // Phones in the coach app get their own layouts (hero card, tab strip, attendance cards, line-up editor).
    const narrow = new MediaQuery('max-width: 767px', false);
    const phone = $derived(data.coachView && narrow.current);
    const viewQuery = $derived(data.coachView ? '?view=coach' : '');
    const editHref = $derived(`${eventEditHref(ev.id)}${viewQuery}`);
    const tabHref = (key: string) => `?tab=${key}${data.coachView ? '&view=coach' : ''}`;
    // The month an event is in, as the coach calendar takes it (`YYYY-MM`), so going back lands on that month.
    const monthOf = (iso: string) => { const d = new Date(iso); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`; };
    const calendarHref = $derived(data.coachView ? `/coach?tab=calendar&team=${(data.event.teams ?? []).map((team) => team.id).join(',')}&month=${monthOf(data.event.start)}` : '/calendar');

    // Phone coach view: Details, Attendance and (games and tournaments) Line-up; files live under Details.
    const phoneTabs = $derived([
        {key: 'overview', label: t('events.tab.details'), count: 0},
        {key: 'attendance', label: t('events.tab.attendance'), count: ev.attendance.total},
        ...(ev.lineup.available ? [{key: 'lineup', label: t('events.tab.lineup'), count: 0}] : [])
    ]);
    const shownTab = $derived(phone && !phoneTabs.some((item) => item.key === data.tab) ? 'overview' : data.tab);
    const tabs = $derived([
        {key: 'overview', label: t('events.tab.overview')},
        {key: 'attendance', label: `${t('events.tab.attendance')} · ${ev.attendance.total}`},
        ...(ev.lineup.available ? [{key: 'lineup', label: t('events.tab.lineup')}] : []),
        ...(data.sheet ? [{key: 'sheet', label: t('events.tab.sheet')}] : []),
        ...(!data.coachView ? [{key: 'tasks', label: `${t('events.tab.tasks')} · ${data.tasks?.tasks.length ?? ev.task_count}`}] : []),
        {key: 'files', label: `${t('events.tab.files')} · ${data.attachments?.attachments.length ?? ev.attachment_count}`}
    ]);

    let updating = $state(false);
    const canUpdate = $derived(past && ev.has_game_source && (ev.can_edit || ev.can_manage_attendance));
    let cancelOpen = $state(false);
    let scoreOpen = $state(false);
    const canScore = $derived(ev.kind === 'game' && ev.can_edit && !ev.cancelled);
    let scoreFor = $state('');
    let scoreAgainst = $state('');
    let scoreLive = $state(false);
    function openScore() {
        scoreFor = ev.score_for === null ? '' : String(ev.score_for);
        scoreAgainst = ev.score_against === null ? '' : String(ev.score_against);
        scoreLive = ev.is_live;
        scoreOpen = true;
    }
    const submitScore = () => {
        busy = true;
        return async ({update, result}: { update: (o?: { reset?: boolean }) => Promise<void>; result: { type: string } }) => {
            await update({reset: false});
            busy = false;
            if (result.type === 'success') scoreOpen = false;
        };
    };
    let busy = $state(false);
    const submit = () => {
        busy = true;
        return async ({update, result}: { update: (o?: { reset?: boolean }) => Promise<void>; result: { type: string } }) => {
            await update({reset: false});
            busy = false;
            if (result.type === 'success') cancelOpen = false;
        };
    };

    // On a coach phone the header is the kind of event (Training, Game ...) on every tab, with the day and start time above it; the title and the rest are below.
    const phoneTitle = $derived(t(kindLabelKey(ev.kind)));
    const phoneContext = $derived(`${new Intl.DateTimeFormat(getLang(), {weekday: 'short', day: 'numeric', month: 'short'}).format(new Date(ev.start))} · ${formatTime(ev.start)}`);
    const shortDay = $derived(new Intl.DateTimeFormat(getLang(), {day: 'numeric', month: 'short'}).format(new Date(ev.start)));
    usePageHeader(() => ({title: phone ? phoneTitle : ev.title, context: phone ? phoneContext : `${t(kindLabelKey(ev.kind))} · ${formatDay(ev.start)}`, contextShort: phone ? '' : `${t(kindLabelKey(ev.kind))} · ${shortDay}`, badge, actions}));
    const whereWhen = $derived([formatRange(ev.start, ev.end), ev.location ? [ev.location.name, ev.location.city].filter(Boolean).join(', ') : ''].filter(Boolean).join(' · '));
</script>

{#snippet officiating(key: 'referee' | 'official', list: { name: string; member_id: string | null; type_name?: string }[])}
    {@const Icon = kindIcon[key]}
    {#if list.length}
        <div class="flex items-start gap-2">
            <dt class="flex items-center gap-1.5 text-muted">
                <Icon size={14} aria-hidden="true"/> {t(`events.officiating.${key}`)}</dt>
            <dd class="flex flex-wrap gap-x-3 gap-y-0.5">
                {#each list as p, i (`${p.name}-${i}`)}
                    <span>{#if p.member_id && !data.coachView}<a class="link font-semibold" href="/members/{p.member_id}">{p.name}</a>{:else}<span class="font-semibold">{p.name}</span>{/if}
                        {#if p.type_name}&nbsp;<span class="text-xs text-muted">({p.type_name})</span>{/if}</span>
                {/each}
            </dd>
        </div>
    {/if}
{/snippet}


{#snippet badge()}
    <span class="badge badge-sm hidden border md:inline-flex {style.chip}">{t(kindLabelKey(ev.kind))}</span>
{/snippet}

{#snippet actions()}
  <div class={data.coachView ? 'hidden md:contents' : 'contents'}>
    {#if ev.kind === 'game' && !ev.cancelled}
        <FollowButton kind="event" id={ev.id}/>
    {/if}
    {#if canScore && !data.coachView}
        <button class="btn btn-outline gap-2" type="button" onclick={openScore}><Flag size={16}/> {t('events.score.edit')}</button>
    {/if}
    {#if canUpdate && !data.coachView}
        <form method="POST" action="?/updateGame" use:enhance={() => { updating = true; return async ({ update }) => { await update({ reset: false }); updating = false; }; }}>
            <button class="btn btn-outline gap-2" type="submit" disabled={updating}>
                <RefreshCw size={16} class={updating ? 'animate-spin' : ''}/> {t('events.update_game')}</button>
        </form>
    {/if}
    {#if ev.can_edit && !data.coachView}
        <a class="btn btn-outline gap-2" href={editHref}>
            <Pencil size={16}/> {t('common.edit')}</a>
        <button class="btn btn-outline gap-2 {ev.cancelled ? '' : 'btn-error'}" type="button" onclick={() => (cancelOpen = true)}>
            {#if ev.cancelled}
                <RotateCcw size={16}/> {t('events.reactivate')}{:else}
                <Ban size={16}/> {t('events.cancel')}{/if}
        </button>
    {/if}
    {#if data.coachView && ev.can_manage_attendance && !ev.cancelled}
        <a class="btn btn-outline gap-2" href={`?tab=attendance&view=coach`}><ClipboardList size={16} aria-hidden="true"/> {t('coach.ev_manage_att')}</a>
    {/if}
    <a class="btn btn-outline gap-2" href={calendarHref}>
        <ArrowLeft size={16}/> {t(data.coachView ? 'portal.schedule' : 'events.back')}</a>
  </div>
{/snippet}


{#snippet details(wide = false)}
            <div class="card card-body gap-2 {wide ? 'lg:col-span-2' : ''}">
                <h2 class="font-display text-base font-extrabold tracking-[.04em] text-ink uppercase flex items-center gap-2"><ClipboardList size={16} class="shrink-0" aria-hidden="true" /> {t('events.details')}</h2>
                <dl class="grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-[auto_1fr]">
                    {#if ev.season}
                        <dt class="text-muted">{t('events.season')}</dt>
                        <dd>{ev.season.name}</dd>
                    {/if}
                    {#if ev.invited_members.length}
                        <dt class="text-muted">{t('events.also_invited')}</dt>
                        <dd class="flex flex-wrap gap-x-2">
                            {#each ev.invited_members as m (m.id)}<a class="link" href="/members/{m.id}">{m.name}</a>{/each}
                        </dd>
                    {/if}
                    {#if ev.excluded_members.length}
                        <dt class="text-muted">{t('events.excluded')}</dt>
                        <dd class="flex flex-wrap gap-x-2">
                            {#each ev.excluded_members as m (m.id)}<a class="link" href="/members/{m.id}">{m.name}</a>{/each}
                        </dd>
                    {/if}
                    {#if ev.created_by}
                        <dt class="text-muted">{t('events.created_by')}</dt>
                        <dd>{ev.created_by.name}</dd>
                    {/if}
                    {#if ev.series}
                        <dt class="text-muted">{t('events.series')}</dt>
                        <dd>{series}</dd>
                    {/if}
                </dl>
            </div>
{/snippet}

{#snippet mobileInfo()}
    <section class="card min-w-0 overflow-hidden border-l-4 {style.bar}">
        <div class="grid min-w-0 gap-2.5 p-4">
            <dl class="grid min-w-0 gap-1.5 text-sm">
                    {#if ev.location}
                        <div class="flex min-w-0 items-start gap-2"><dt class="mt-0.5 text-muted"><MapPin size={15} aria-label={t('events.location')}/></dt><dd class="min-w-0 break-words"><a class="link font-semibold" href={mapsLink} target="_blank" rel="noreferrer">{ev.location.name}{ev.location.city ? `, ${ev.location.city}` : ''}</a></dd></div>
                    {/if}
                    <div class="flex min-w-0 items-start gap-2"><dt class="mt-0.5 text-muted"><Users size={15} aria-label={t('events.audience')}/></dt>
                        <dd class="flex min-w-0 flex-wrap gap-x-2 gap-y-0.5">
                            {#if ev.club_wide}<span class="font-semibold">{t('events.whole_club')}</span>{/if}
                            {#each ev.teams as team (team.id)}<a class="link font-semibold" href="/coach/teams/{team.id}">{team.name}</a>{/each}
                            {#each ev.groups as g (g.id)}<span class="font-semibold">{g.name}</span>{/each}
                            {#if !ev.club_wide && !ev.teams.length && !ev.groups.length}<span class="text-muted">{ev.invited_members.length ? t('events.only_invited') : '—'}</span>{/if}
                        </dd></div>
                    {#if ev.deadline}
                        <div class="flex min-w-0 items-start gap-2"><dt class="mt-0.5 text-muted"><Flag size={15} aria-label={t('events.deadline')}/></dt><dd class="min-w-0 break-words"><span class="text-muted">{t('events.deadline')}</span> <span class="font-semibold">{formatDateTime(ev.deadline)}</span></dd></div>
                    {/if}
                    {#if ev.series}
                        <div class="flex min-w-0 items-start gap-2"><dt class="mt-0.5 text-muted"><Repeat size={15} aria-hidden="true"/></dt><dd class="min-w-0 break-words text-slate">{series}{#if ev.detached} · <span class="text-muted">{t('events.detached')}</span>{/if}</dd></div>
                    {/if}
            </dl>
                {#if ev.notes}<p class="border-t border-line pt-2.5 text-sm break-words whitespace-pre-line text-slate">{ev.notes}</p>{/if}
                {#if ev.opponent}
                    <div class="flex min-w-0 items-center gap-3 border-t border-line pt-2.5">
                        {#if ev.opponent.logo_url}<img src={ev.opponent.logo_url} alt="" class="h-10 w-10 shrink-0 object-contain"/>{:else}<ClubCrest name={ev.opponent.name} size={40}/>{/if}
                        <div class="min-w-0"><span class="block font-display text-[11px] font-bold tracking-[.08em] text-muted uppercase">{t('events.opponent')}</span><span class="block truncate font-display text-lg font-extrabold text-ink uppercase">{ev.opponent.name}</span></div>
                    </div>
                {/if}
                {#if ev.referees.length || ev.officials.length}
                    <dl class="grid gap-1.5 border-t border-line pt-2.5 text-sm">
                        {@render officiating('referee', ev.referees)}
                        {@render officiating('official', ev.officials)}
                    </dl>
                {/if}
        </div>
    </section>
{/snippet}

{#snippet mobileTop()}
    <div class="grid min-w-0 gap-3 md:hidden">
        {#if ev.can_edit}
            <div class="grid grid-cols-2 gap-2">
                <a class="btn btn-primary min-h-11 gap-2" href={editHref}><Pencil size={16} aria-hidden="true"/> {t('common.edit')}</a>
                <button type="button" class="btn btn-outline min-h-11 gap-2 {ev.cancelled ? '' : 'btn-error'}" onclick={() => (cancelOpen = true)}>
                    {#if ev.cancelled}<RotateCcw size={16} aria-hidden="true"/> {t('events.reactivate')}{:else}<Ban size={16} aria-hidden="true"/> {t('events.cancel')}{/if}
                </button>
            </div>
        {/if}
        {#if canScore}
            <button class="btn btn-outline min-h-11 w-full gap-2" type="button" onclick={openScore}><Flag size={16} aria-hidden="true"/> {t('events.score.edit')}</button>
        {/if}
        {#if canUpdate}
            <form method="POST" action="?/updateGame&view=coach" use:enhance={() => { updating = true; return async ({ update }) => { await update({ reset: false }); updating = false; }; }}>
                <button class="btn btn-outline min-h-11 w-full gap-2" type="submit" disabled={updating}><RefreshCw size={16} class={updating ? 'animate-spin' : ''} aria-hidden="true"/> {t('events.update_game')}</button>
            </form>
        {/if}
        <section class="card min-w-0 overflow-hidden border-l-4 {style.bar}">
            <div class="grid min-w-0 gap-2.5 p-4">
                <div class="flex flex-wrap items-center gap-1.5">
                    <span class="badge badge-sm border {style.chip}">{t(kindLabelKey(ev.kind))}</span>
                    {#if ev.cancelled}<span class="badge badge-sm badge-error">{t('events.cancelled')}</span>{/if}
                    {#if ev.is_live}<span class="badge badge-sm badge-error">{t('events.live')}</span>{/if}
                    {#if ev.is_friendly}<span class="badge badge-sm badge-outline">{t('events.friendly')}</span>{/if}
                    {#if ev.competition_label}<span class="badge badge-sm badge-outline">{ev.competition_label}</span>{/if}
                    {#if ev.opponent}<span class="badge badge-sm badge-ghost">{ev.is_home_game ? t('events.home') : t('events.away')}</span>{/if}
                </div>
                <h1 class="font-display text-2xl leading-tight font-extrabold break-words text-ink uppercase {ev.cancelled ? 'line-through decoration-2' : ''}">{ev.title}</h1>
                {#if ev.opponent && ev.score_for !== null && ev.score_against !== null}
                    <p class="font-display text-3xl font-extrabold text-ink">{scoreText(ev)}</p>
                {/if}
                <dl class="grid min-w-0 gap-1.5 text-sm">
                    <div class="flex min-w-0 items-start gap-2"><dt class="mt-0.5 text-muted"><CalendarClock size={15} aria-label={t('eventform.sum.when')}/></dt><dd class="min-w-0 font-semibold break-words text-ink">{formatRange(ev.start, ev.end)}</dd></div>
                    {#if ev.gathering}
                        <div class="flex min-w-0 items-start gap-2"><dt class="mt-0.5 text-muted"><Clock size={15} aria-label={t('events.gathering')}/></dt><dd class="min-w-0 break-words"><span class="text-muted">{t('events.gathering')}</span> <span class="font-semibold">{formatDateTime(ev.gathering)}</span></dd></div>
                    {/if}
                </dl>
            </div>
        </section>
        <nav class="card min-w-0" aria-label={t('events.tabs')}>
            <div class="grid px-1" style="grid-template-columns: repeat({phoneTabs.length}, minmax(0, 1fr))">
                {#each phoneTabs as item (item.key)}
                    <a href={tabHref(item.key)} data-sveltekit-noscroll data-sveltekit-keepfocus aria-current={shownTab === item.key ? 'page' : undefined}
                       class="-mb-px flex min-w-0 items-center justify-center gap-1.5 border-b-2 px-1 py-3.5 font-display text-[13px] font-bold tracking-[.03em] uppercase {shownTab === item.key ? 'border-club text-ink' : 'border-transparent text-muted'}"><span class="truncate">{item.label}</span>{#if item.count}<span class="badge badge-sm shrink-0 border-line bg-subhead px-1.5 text-muted">{item.count}</span>{/if}</a>
                {/each}
            </div>
        </nav>
    </div>
{/snippet}

<svelte:head><title>{pageTitle(ev.title)}</title></svelte:head>

<div class="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-5">
    {#if ev.cancelled}
        <Alert kind="warning" title={t('events.cancelled_title')}>{t('events.cancelled_body')}</Alert>
    {/if}
    {#if form?.cancelError}
        <Alert kind="error">{form.cancelError}</Alert>
    {/if}
    {#if form?.updateError}
        <Alert kind="error">{form.updateError}</Alert>
    {/if}
    {#if form?.scoreError}
        <Alert kind="error">{form.scoreError}</Alert>
    {/if}
    {#if form?.scoreSaved}
        <Alert kind="success">{t('events.score.saved')}</Alert>
    {/if}
    {#if form?.updated}
        <Alert kind="success">{t('events.update_game_done')}</Alert>
    {/if}

    {#if data.coachView}{@render mobileTop()}{/if}

    <!-- The hero card with the date, place and teams stays on top of every tab. -->
    <section class="card border-l-4 {style.bar} {data.coachView ? 'hidden md:block' : ''}">
        <div class="grid gap-4 p-6 lg:grid-cols-[1fr_auto]">
            <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-1.5">
                    <span class="badge badge-sm border {style.chip}">{t(kindLabelKey(ev.kind))}</span>
                    {#if ev.cancelled}<span class="badge badge-sm badge-error">{t('events.cancelled')}</span>{/if}
                    {#if ev.is_live}<span class="badge badge-sm badge-error">{t('events.live')}</span>{/if}
                    {#if ev.is_friendly}<span class="badge badge-sm badge-outline">{t('events.friendly')}</span>{/if}
                    {#if ev.competition_label}<span class="badge badge-sm badge-outline">{ev.competition_label}</span>{/if}
                    {#if ev.opponent}<span class="badge badge-sm badge-ghost">{ev.is_home_game ? t('events.home') : t('events.away')}</span>{/if}
                </div>
                <h1 class="mt-2 font-display text-4xl leading-none font-extrabold text-ink uppercase {ev.cancelled ? 'line-through decoration-4' : ''}">{ev.title}</h1>
                <p class="mt-2 flex items-center gap-2 font-semibold text-slate">
                    <CalendarClock size={16} aria-hidden="true"/> {formatRange(ev.start, ev.end)}</p>
                <div class="mt-3 grid gap-x-8 gap-y-1.5 text-sm sm:grid-cols-2">
                    <!-- Left: when / where, with the referees; right: who is invited, with the officials beneath. -->
                    <dl class="grid content-start gap-y-1.5">
                    {#if ev.gathering}
                        <div class="flex items-center gap-2">
                            <dt class="flex items-center gap-1.5 text-muted">
                                <Clock size={14} aria-hidden="true"/> {t('events.gathering')}</dt>
                            <dd class="font-semibold">{formatDateTime(ev.gathering)}</dd>
                        </div>
                    {/if}
                    {#if ev.deadline}
                        <div class="flex items-center gap-2">
                            <dt class="flex items-center gap-1.5 text-muted">
                                <Flag size={14} aria-hidden="true"/> {t('events.deadline')}</dt>
                            <dd class="font-semibold">{formatDateTime(ev.deadline)}</dd>
                        </div>
                    {/if}
                    {#if ev.location}
                        <div class="flex items-center gap-2">
                            <dt class="flex items-center gap-1.5 text-muted">
                                <MapPin size={14} aria-hidden="true"/> {t('events.location')}</dt>
                            <dd><a class="link font-semibold" href={mapsLink} target="_blank" rel="noreferrer" title={t('events.open_map')}>{ev.location.name}{ev.location.city ? `, ${ev.location.city}` : ''}</a></dd>
                        </div>
                    {/if}
                        {@render officiating('referee', ev.referees)}
                    </dl>
                    <dl class="grid content-start gap-y-1.5">
                    <div class="flex items-start gap-2">
                        <dt class="flex items-center gap-1.5 text-muted">
                            <Users size={14} aria-hidden="true"/> {t('events.audience')}</dt>
                        <dd class="flex flex-wrap gap-x-2 gap-y-0.5">
                            {#if ev.club_wide}<span class="font-semibold">{t('events.whole_club')}</span>{/if}
                            {#each ev.teams as team (team.id)}<a class="link font-semibold" href={data.coachView ? `/coach/teams/${team.id}` : `/teams/${team.id}`}>{team.name}</a>{/each}
                            {#each ev.groups as g (g.id)}<span class="font-semibold">{g.name}</span>{/each}
                            {#if !ev.club_wide && !ev.teams.length && !ev.groups.length}<span class="text-muted">{ev.invited_members.length ? t('events.only_invited') : '—'}</span>{/if}
                        </dd>
                    </div>
                        {@render officiating('official', ev.officials)}
                    </dl>
                </div>
                {#if ev.series}
                    <p class="mt-3 flex items-center gap-2 text-sm text-slate">
                        <Repeat size={14} aria-hidden="true"/>
                        <span>{series}
                            {#if ev.detached} · <span class="text-muted">{t('events.detached')}</span>{/if}</span>
                    </p>
                {/if}
                {#if ev.notes}<p class="mt-3 max-w-prose border-t border-line pt-3 text-sm break-words whitespace-pre-line text-slate">{ev.notes}</p>{/if}
            </div>
            {#if ev.opponent}
                <div class="flex items-center gap-4 self-center">
                    <div class="text-right">
                        <span class="block font-display text-xs font-bold tracking-[.08em] text-muted uppercase">{t('events.opponent')}</span>
                        <span class="font-display text-xl font-extrabold text-ink uppercase">{ev.opponent.name}</span>
                        {#if ev.score_for !== null && ev.score_against !== null}
                            <span class="block font-display text-3xl font-extrabold text-ink">{scoreText(ev)}</span>
                        {/if}
                    </div>
                    {#if ev.opponent.logo_url}
                        <img src={ev.opponent.logo_url} alt="" class="h-16 w-16 shrink-0 object-contain"/>
                    {:else}
                        <ClubCrest name={ev.opponent.name} size={64}/>
                    {/if}
                </div>
            {/if}
        </div>
    </section>

    <div class="md:hidden {data.coachView ? 'hidden' : ''}"><TabBar {tabs} active={data.tab} label={t('events.tabs')}/></div>
    <nav class="card hidden items-center gap-x-4 px-3 md:flex" aria-label={t('events.tabs')}>
        <div class="flex min-w-0 flex-wrap">
            {#each tabs as item (item.key)}
                <a href={tabHref(item.key)} data-sveltekit-noscroll data-sveltekit-keepfocus aria-current={data.tab === item.key ? 'page' : undefined}
                   class="-mb-px border-b-2 px-4 py-3.5 font-display text-sm font-bold tracking-[.08em] whitespace-nowrap uppercase {data.tab === item.key ? 'border-club text-ink' : 'border-transparent text-muted hover:text-ink'}">{item.label}</a>
            {/each}
        </div>
    </nav>

    {#if phone && shownTab === 'overview'}
        <div class="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-4">
            {@render mobileInfo()}
            {#if data.attachments}
                <EventAttachments eventId={ev.id} initial={data.attachments}/>
            {/if}
        </div>
    {:else if data.tab === 'overview'}
        <div class="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-3">
            <a class="card card-body gap-2 hover:shadow-md" href="?tab=attendance">
                <h2 class="flex items-center gap-2 font-display text-base font-extrabold tracking-[.04em] text-ink uppercase">
                    <Users size={16} aria-hidden="true"/> {t('events.tab.attendance')}</h2>
                {#if ev.attendance.total}
                    <ul class="flex flex-wrap gap-1.5">
                        {#each ['present', 'selected', 'absent', 'excused', 'maybe', 'not_selected', 'no_response'] as s (s)}
                            {#if ev.attendance[s as keyof typeof ev.attendance]}
                                <li class="badge badge-sm border {statusStyle(s)}">{t(statusLabelKey(s))} · {ev.attendance[s as keyof typeof ev.attendance]}</li>
                            {/if}
                        {/each}
                    </ul>
                    <p class="text-sm text-muted">{t('events.att.invited_n', {n: ev.attendance.total})}</p>
                {:else}
                    <p class="text-sm text-muted">{t('events.att.none')}</p>
                {/if}
            </a>
            {#if ev.lineup.available}
                <a class="card card-body gap-2 hover:shadow-md" href="?tab=lineup">
                    <h2 class="flex items-center gap-2 font-display text-base font-extrabold tracking-[.04em] text-ink uppercase">
                        <Shirt size={16} aria-hidden="true"/> {t('events.tab.lineup')}</h2>
                    <p class="text-sm">{t(`events.lineup.status.${ev.lineup.status}`)}</p>
                    {#if ev.lineup.published_at}<p class="font-mono text-xs text-muted">{t('events.lineup.published_at', {when: formatDateTime(ev.lineup.published_at)})}</p>{:else if ev.lineup.scheduled_publish_at}<p
                            class="font-mono text-xs text-muted">{t('events.lineup.scheduled_at', {when: formatDateTime(ev.lineup.scheduled_publish_at)})}</p>{/if}
                </a>
            {/if}
            <a class="card card-body gap-2 hover:shadow-md" href="?tab=tasks">
                <h2 class="flex items-center gap-2 font-display text-base font-extrabold tracking-[.04em] text-ink uppercase">
                    <ClipboardList size={16} aria-hidden="true"/> {t('events.tab.tasks')}</h2>
                {#if data.tasks?.tasks.length}
                    <p class="text-sm">{t('events.tasks.summary', {n: data.tasks.tasks.length, open: data.tasks.tasks.reduce((n, x) => n + x.open_slots, 0)})}</p>
                {:else}
                    <p class="text-sm text-muted">{t('events.tasks.none')}</p>
                {/if}
            </a>
            <a class="card card-body gap-2 hover:shadow-md" href="?tab=files">
                <h2 class="flex items-center gap-2 font-display text-base font-extrabold tracking-[.04em] text-ink uppercase">
                    <Paperclip size={16} aria-hidden="true"/> {t('events.tab.files')}</h2>
                <p class="text-sm {ev.attachment_count ? '' : 'text-muted'}">{ev.attachment_count ? t('events.files.count', {n: ev.attachment_count}) : t('events.files.none')}</p>
            </a>
            {@render details(true)}
        </div>
    {:else if data.tab === 'attendance'}
        {#if data.attendance}
            {#if phone && data.attendance.can_manage}
                <CoachAttendance event={ev} list={data.attendance}/>
            {:else}
                <EventAttendance eventId={ev.id} initial={data.attendance} {past} cancelled={ev.cancelled}/>
            {/if}
        {:else}
            <Alert kind="error">{t('common.error.generic')}</Alert>
        {/if}
    {:else if data.tab === 'lineup'}
        {#if data.lineup}
            <EventLineup eventId={ev.id} initial={data.lineup} cancelled={ev.cancelled} mobile={phone}/>
        {:else}
            <Alert kind="error">{t('common.error.generic')}</Alert>
        {/if}
    {:else if data.tab === 'sheet'}
        {#if data.sheet}
            <EventGameSheet sheet={data.sheet} eventId={ev.id} canDebug={canManageSettings(data.me)} ourLogo={data.branding?.logo_url ?? ''} theirLogo={ev.opponent?.logo_url ?? ''} background={data.me?.event_background ?? null}/>
        {/if}
    {:else if data.tab === 'tasks'}
        {#if data.tasks}
            <EventTasks eventId={ev.id} initial={data.tasks}/>
        {:else}
            <Alert kind="error">{t('common.error.generic')}</Alert>
        {/if}
    {:else if data.tab === 'files'}
        {#if data.attachments}
            <EventAttachments eventId={ev.id} initial={data.attachments}/>
        {:else}
            <Alert kind="error">{t('common.error.generic')}</Alert>
        {/if}
    {/if}
</div>

<Modal bind:open={scoreOpen} title={t('events.score.title')}>
    <form method="POST" action="?/saveScore" class="grid gap-3" use:enhance={submitScore}>
        <p class="text-sm text-muted">{t('events.score.help')}</p>
        <div class="grid grid-cols-2 gap-3">
            <label class="grid gap-1 text-sm font-semibold text-ink">{t('events.score.ours')}
                <input class="input w-full font-normal" type="number" name="score_for" min="0" max="999" inputmode="numeric" bind:value={scoreFor}/>
            </label>
            <label class="grid gap-1 text-sm font-semibold text-ink">{ev.opponent?.name ?? t('events.opponent')}
                <input class="input w-full font-normal" type="number" name="score_against" min="0" max="999" inputmode="numeric" bind:value={scoreAgainst}/>
            </label>
        </div>
        <label class="flex cursor-pointer items-center gap-2 text-sm"><input type="checkbox" class="checkbox" name="is_live" bind:checked={scoreLive}/> {t('events.score.live')}</label>
        <div class="modal-action mt-2 flex justify-end gap-2">
            <button class="btn btn-outline" type="button" onclick={() => (scoreOpen = false)}>{t('common.back')}</button>
            <button class="btn btn-primary gap-2" type="submit" disabled={busy}><Flag size={16}/> {t('events.score.save')}</button>
        </div>
    </form>
</Modal>

<Modal bind:open={cancelOpen} title={ev.cancelled ? t('events.reactivate_title') : t('events.cancel_title')}>
    <form method="POST" action={ev.cancelled ? '?/uncancel' : '?/cancel'} class="grid gap-3" use:enhance={submit}>
        <p>{ev.cancelled ? t('events.reactivate_body', {name: ev.title}) : t('events.cancel_body', {name: ev.title})}</p>
        {#if ev.series_id && !ev.cancelled}<p class="text-sm text-muted">{t('events.cancel_series_note')}</p>{/if}
        <label class="flex cursor-pointer items-center gap-2 text-sm"><input type="checkbox" class="checkbox" name="notify" checked/> {t('events.notify_invited')}</label>
        <div class="modal-action mt-2 flex justify-end gap-2">
            <button class="btn btn-outline" type="button" onclick={() => (cancelOpen = false)}>{t('common.back')}</button>
            {#if ev.cancelled}
                <button class="btn btn-primary gap-2" type="submit" disabled={busy}>
                    <RotateCcw size={16}/> {t('events.reactivate')}</button>
            {:else}
                <button class="btn btn-error gap-2" type="submit" disabled={busy}>
                    <Ban size={16}/> {t('events.cancel')}</button>
            {/if}
        </div>
    </form>
</Modal>
