import { test } from 'node:test';
import assert from 'node:assert/strict';
import { performance } from 'node:perf_hooks';
import { indexCallsByFarmer, paginateRows } from '../src/utils/farmerDirectoryPerformance.js';

test('matches legacy filtering: ignores test calls, preserves history order and deduplicates grouped membership', () => {
  const calls = [
    { call_id: '1', farmer_id: 'A' },
    { call_id: '2', farmer_id: 'B', is_test: true },
    { call_id: '3', farmer_ids: [' A ', 'B', 'A'] },
    { call_id: '4', farmer_id: 'B' },
    { call_id: '5', farmer_id: 'A', farmer_ids: [] },
    { call_id: '6', farmer_id: 7 },
  ];
  const index = indexCallsByFarmer(calls);
  for (const id of ['A', 'B', 'C', '7']) {
    const expected = calls.filter(c => !c.is_test && (c.farmer_ids || [c.farmer_id]).some(fid => String(fid).trim() === id));
    assert.deepEqual(index.get(id) || [], expected);
  }
});

test('pages keep order, bound rendered records and clamp after filters or deletion', () => {
  const rows = Array.from({ length: 123 }, (_, id) => ({ id }));
  assert.deepEqual(paginateRows(rows, 1).rows, rows.slice(0, 50));
  assert.deepEqual(paginateRows(rows, 2).rows, rows.slice(50, 100));
  assert.deepEqual(paginateRows(rows, 99).rows, rows.slice(100));
  assert.equal(paginateRows(rows, 99).page, 3);
  assert.deepEqual(paginateRows([], 4), {rows: [], page: 1, pageCount: 1, start: 0, end: 0});
  assert.throws(() => paginateRows(rows, 1, 0), RangeError);
});

test('indexes 100,000 synthetic call logs and pages 100,000 synthetic farmer records', () => {
  const count = 100_000;
  const farmers = Array.from({ length: count }, (_, id) => ({farmer_id: String(id)}));
  const calls = farmers.map((f, id) => ({farmer_id: f.farmer_id, call_id: String(id)}));
  const start = performance.now();
  const grouped = indexCallsByFarmer(calls);
  assert.equal(grouped.size, count);
  assert.equal(grouped.get('99999')[0].call_id, '99999');
  assert.equal(paginateRows(farmers, 2000).rows.length, 50);
  assert.equal(paginateRows(farmers, 2000).rows[49].farmer_id, '99999');
  console.log('Synthetic indexing and pagination elapsed:', Math.round(performance.now() - start), 'ms');
});
