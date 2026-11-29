// A score is stored from the club's side ("ours", "theirs") but shown the way a scoreboard reads: home team first.
// A game whose side is unknown counts as a home game.

/** `[home, away]`. */
export const homeFirst = <T>(ours: T, theirs: T, home: boolean | undefined = true): [T, T] => (home ? [ours, theirs] : [theirs, ours]);

/** "5–2", home team first; '' without a score. */
export function scoreLine(ours: number | null | undefined, theirs: number | null | undefined, home?: boolean, separator = '–'): string {
	return ours == null || theirs == null ? '' : homeFirst(ours, theirs, home).join(separator);
}

/** An already formatted "ours–theirs" text turned home team first. */
export const flipScore = (value: string | null | undefined, home: boolean | undefined = true): string =>
	!value ? '' : home ? value : value.replace(/^\s*(.*?)\s*([–-])\s*(.*?)\s*$/, '$3$2$1');
