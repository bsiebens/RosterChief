import { api } from '#lib/management-api.ts';
import { failed } from '#lib/shop.ts';

/** The server side of `SendInvoice`: release a held invoice (`confirm_automatic` in the posted form) at an invoice's release endpoint. */
export async function releaseInvoice(form: FormData, path: string, f: typeof fetch) {
	const res = await api('POST', path, { body: { confirm_automatic: form.get('confirm_automatic') === 'true' }, f });
	return res.ok ? { done: 'release' } : failed('release', res);
}

/** The server side of `InvoiceNumberEdit`: PUT the new number (`number` in the posted form) to an invoice's number endpoint. */
export async function changeInvoiceNumber(form: FormData, path: string, f: typeof fetch) {
	const res = await api('PUT', path, { body: { number: String(form.get('number') ?? '').trim() }, f });
	return res.ok ? { done: 'changeNumber' } : failed('changeNumber', res);
}
