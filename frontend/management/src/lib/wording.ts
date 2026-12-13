/**
 * What a club calls the documents it sends: invoices, or (with "official invoices" off) payment slips. Messages are written
 * with "invoice" and passed through `relabel` by `t()`. The server has the same list in `club/wording.py`.
 */
type Lang = 'en' | 'nl' | 'fr';

// Longest form first. Dutch "factuur" and French "facture" keep their gender in the new words, so the sentences around them stay right.
// The French list ends words with `(?![\p{L}])`: `\b` does not see a boundary after "é".
const TERMS: Record<Lang, [RegExp, string][]> = {
	en: [
		// Where "invoice" is a verb, the general words below would not do.
		[/\bto invoice\b/giu, 'to bill'],
		[/\binvoice someone\b/giu, 'bill someone'],
		[/\binvoice days\b/giu, 'bill days'],
		[/\ban invoice\b/giu, 'a payment slip'],
		[/\binvoicing\b/giu, 'billing'],
		[/\binvoiced\b/giu, 'billed'],
		[/\binvoices\b/giu, 'payment slips'],
		[/\binvoice\b/giu, 'payment slip']
	],
	nl: [
		[/te factureren/giu, 'aan te rekenen'],
		[/factureer iemand/giu, 'vraag betaling aan iemand'],
		[/gefactureerd/giu, 'aangerekend'],
		[/factureren/giu, 'aanrekenen'],
		[/factureer/giu, 'reken aan'],
		[/facturatie/giu, 'betalingen'],
		[/facturen/giu, 'betaalnota’s'],
		[/factuur/giu, 'betaalnota']
	],
	fr: [
		[/\bne peut pas être facturée(?![\p{L}])/giu, 'ne peut pas faire l’objet d’une note de paiement'],
		[/\bpersonnes facturées(?![\p{L}])/giu, 'personnes qui paient'],
		[/\bfacturation(?![\p{L}])/giu, 'gestion des paiements'],
		[/\bfacturées(?![\p{L}])/giu, 'demandées'],
		[/\bfacturée(?![\p{L}])/giu, 'demandée'],
		[/\bfacturés(?![\p{L}])/giu, 'demandés'],
		[/\bfacturé(?![\p{L}])/giu, 'demandé'],
		[/\bfacturez(?![\p{L}])/giu, 'demandez un paiement à'],
		[/\bfacturer(?![\p{L}])/giu, 'demander'],
		[/\bfactures(?![\p{L}])/giu, 'notes de paiement'],
		[/\bfacture(?![\p{L}])/giu, 'note de paiement']
	]
};

const matchingCase = (found: string, word: string) => (found[0] === found[0].toUpperCase() ? word[0].toUpperCase() + word.slice(1) : word);

/** `{invoice_number}` and friends are filled in later: they are names, not words. */
export function relabel(message: string, lang: Lang): string {
	return message
		.split(/(\{[^{}]*\})/)
		.map((part, i) => (i % 2 ? part : TERMS[lang].reduce((text, [pattern, word]) => text.replace(pattern, (found) => matchingCase(found, word)), part)))
		.join('');
}
