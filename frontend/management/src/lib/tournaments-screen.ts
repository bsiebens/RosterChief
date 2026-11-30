/** What a venue screen shows: the public tournament data cut into pages that fit a screen without scrolling. */
import { dayLabel, ties, type PublicSchedule, type StandingRow, type Tie, type TournamentDetail } from '#lib/tournaments-public.ts';

export type ScreenView = 'upcoming' | 'results' | 'standings';
export type ScreenTableDoc = { key: string; title: string } & ({ rows: StandingRow[] } | { final: TournamentDetail['final_standings'] });
export type Slide = { view: ScreenView; title: string } & ({ kind: 'games'; games: Tie[]; rows: number } | { kind: 'tables'; tables: ScreenTableDoc[] });

const GAMES = 7;
const TABLE_ROWS = 10;
/** How far ahead and back the screen goes: this many pages of games. */
const PAGES = 2;

const chunks = <T>(list: T[], size: number): T[][] => Array.from({ length: Math.ceil(list.length / size) }, (_, i) => list.slice(i * size, (i + 1) * size));

function gameSlides(view: ScreenView, games: Tie[]): Slide[] {
	return chunks(games.slice(0, GAMES * PAGES), GAMES).map((page) => ({ view, title: '', kind: 'games', games: page, rows: GAMES }));
}

function tableSlides(detail: TournamentDetail): Slide[] {
	const tables: ScreenTableDoc[] = [];
	if (detail.final_standings.length) {
		chunks(detail.final_standings, TABLE_ROWS).forEach((final, i) => tables.push({ key: `final-${i}`, title: '', final }));
	}
	for (const stage of detail.standings) {
		for (const table of stage.tables) {
			const title = table.group ? `${stage.stage.name} · ${table.group.name}` : stage.stage.name;
			chunks(table.rows, TABLE_ROWS).forEach((rows, i) => tables.push({ key: `${stage.stage.id}-${table.group?.id ?? ''}-${i}`, title, rows }));
		}
	}
	const slides: Slide[] = chunks(tables, 2).map((page) => ({ view: 'standings', title: '', kind: 'tables', tables: page }));
	for (const bracket of detail.brackets) {
		const games = ties(bracket.rounds.flatMap((r) => r.matches));
		for (const page of chunks(games, GAMES)) slides.push({ view: 'standings', title: bracket.stage.name, kind: 'games', games: page, rows: GAMES });
	}
	return slides;
}

/** The pages of `view`, or of everything in turn. */
export function screenSlides(detail: TournamentDetail, schedule: PublicSchedule, view: ScreenView | ''): Slide[] {
	const all = ties(schedule.stages.flatMap((s) => s.rounds.flatMap((r) => r.matches)));
	const upcoming = all.filter((x) => x.live || (!x.done && x.start && x.m.status === 'scheduled'));
	upcoming.sort((a, b) => Number(b.live) - Number(a.live) || (a.start ?? '9').localeCompare(b.start ?? '9'));
	const results = all.filter((x) => x.done).reverse();
	const parts: Record<ScreenView, () => Slide[]> = { upcoming: () => gameSlides('upcoming', upcoming), results: () => gameSlides('results', results), standings: () => tableSlides(detail) };
	return view ? parts[view]() : [...parts.upcoming(), ...parts.results(), ...parts.standings()];
}

/** "Sat 19 Sep" when a game is not today. */
export const otherDay = (iso: string) => (new Date(iso).toDateString() === new Date().toDateString() ? '' : dayLabel(iso, 'short'));
