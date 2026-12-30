// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { MIN_GAP_MS, afterSending, endedMessage, isDue, newestPoint, tripToShow } from '../components/tripSharing.js';
import { TABLES } from '../components/i18n.js';

const at = (latitude, longitude) => ({ coords: { latitude, longitude } });
const trip = (id, extra) => ({ dispatch_id: id, hospital_name: 'City Hospital', sharing: false, ...extra });

test('the newest usable position is sent', () => {
  assert.deepEqual(newestPoint([at(1, 2), at(3, 4)]), { lat: 3, lng: 4 });
  assert.deepEqual(newestPoint([at(1, 2), at(NaN, 4), {}, null]), { lat: 1, lng: 2 });
  assert.equal(newestPoint([at(91, 0), at(0, 181)]), null);
  assert.equal(newestPoint(undefined), null);
});

test('positions are not sent too often, and a changed clock does not block them', () => {
  assert.equal(isDue(0, 5, MIN_GAP_MS), true);
  assert.equal(isDue(1000, 1000 + MIN_GAP_MS - 1, MIN_GAP_MS), false);
  assert.equal(isDue(1000, 1000 + MIN_GAP_MS, MIN_GAP_MS), true);
  assert.equal(isDue(5000, 1000, MIN_GAP_MS), true);
});

test('sending stops when the server says so', () => {
  assert.deepEqual(afterSending({ data: { sharing: true } }), { keep: true, reason: null });
  assert.deepEqual(afterSending({ data: { sharing: false, reason: 'arrived' } }), { keep: false, reason: 'arrived' });
  assert.deepEqual(afterSending({ data: {} }), { keep: false, reason: 'ended' });
});

test('sending stops when the donor may no longer share, but survives a bad connection', () => {
  for (const status of [401, 403, 404]) assert.equal(afterSending({ status }).keep, false);
  for (const status of [0, 429, 500, 503]) assert.equal(afterSending({ status }).keep, true);
});

test('a yes given on the phone call shows up as a trip', () => {
  assert.equal(tripToShow({ trips: [trip('a')], current: null }).dispatch_id, 'a');
  assert.equal(tripToShow({ trips: [], current: null }), null);
});

test('the trip on screen is kept, with what the server knows now', () => {
  const shown = tripToShow({ trips: [trip('b'), trip('a', { sharing: true })], current: trip('a', { eta_minutes: 12 }) });
  assert.deepEqual([shown.dispatch_id, shown.sharing, shown.eta_minutes, shown.ended], ['a', true, 12, false]);
});

test('a trip that is over says so and never looks shared', () => {
  const shown = tripToShow({ trips: [], current: trip('a', { sharing: true }) });
  assert.deepEqual([shown.ended, shown.sharing], [true, false]);
});

test('a hidden trip stays hidden, a new one appears', () => {
  assert.equal(tripToShow({ trips: [trip('a')], current: null, hiddenId: 'a' }), null);
  assert.equal(tripToShow({ trips: [trip('a'), trip('b')], current: null, hiddenId: 'a' }).dispatch_id, 'b');
});

test('every reason for stopping has words', () => {
  for (const reason of ['arrived', 'expired', 'ended', 'off']) assert.ok(TABLES.en[endedMessage(reason)], reason);
  assert.equal(endedMessage('anything else'), null);
});
