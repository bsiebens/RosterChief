import { mock, test } from 'node:test';
import assert from 'node:assert/strict';
import { searchBox } from './search-box.ts';

function setup() {
	mock.timers.enable({ apis: ['setTimeout'] });
	const searched: string[] = [];
	return { searched, box: searchBox('', (q) => searched.push(q)) };
}

test('results of an earlier search never overwrite what is being typed', () => {
	const { box, searched } = setup();
	box.type('jan');
	mock.timers.tick(400);
	box.type('janss'); // still typing when the results for "jan" arrive
	assert.equal(box.external('jan'), null);
	mock.timers.tick(400);
	assert.deepEqual(searched, ['jan', 'janss']);
	assert.equal(box.external('jan'), null); // the page reloads while "janss" is on its way
	assert.equal(box.external('janss'), null);
	mock.timers.reset();
});

test('erasing before the results arrive still searches again', () => {
	const { box, searched } = setup();
	box.type('jan');
	mock.timers.tick(400);
	box.type('');
	mock.timers.tick(400);
	assert.deepEqual(searched, ['jan', '']);
	mock.timers.reset();
});

test('a change from elsewhere takes over the box and drops the pending search', () => {
	const { box, searched } = setup();
	box.type('jan');
	mock.timers.tick(400);
	box.external('jan');
	box.type('janss');
	assert.equal(box.external(''), ''); // Clear filters
	mock.timers.tick(400);
	assert.deepEqual(searched, ['jan']);
	mock.timers.reset();
});
