import { test } from 'node:test';
import assert from 'node:assert/strict';
import { relabel } from './wording.ts';

test('invoice becomes payment slip in every language, keeping case and article', () => {
	assert.equal(relabel('Send an invoice', 'en'), 'Send a payment slip');
	assert.equal(relabel('Invoices not sent yet', 'en'), 'Payment slips not sent yet');
	assert.equal(relabel('Deze factuur en die facturen', 'nl'), 'Deze betaalnota en die betaalnota’s');
	assert.equal(relabel('Saldofactuur', 'nl'), 'Saldobetaalnota');
	assert.equal(relabel('Facturé sur la facture.', 'fr'), 'Demandé sur la note de paiement.');
});

test('placeholders are left alone', () => {
	assert.equal(relabel('Invoice {invoice} of {invoice_number}', 'en'), 'Payment slip {invoice} of {invoice_number}');
});
