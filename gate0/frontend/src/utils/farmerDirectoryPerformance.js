// Pure functions shared by the Farmer Directory and its regression tests.
// Each non-test call is grouped once per distinct farmer, preserving list order.
export function indexCallsByFarmer(callLogs) {
  const result = new Map();
  for (const call of callLogs) {
    if (call.is_test) continue;
    const ids = new Set((call.farmer_ids || [call.farmer_id]).map(id => String(id).trim()));
    for (const id of ids) {
      let items = result.get(id);
      if (!items) result.set(id, items = []);
      items.push(call);
    }
  }
  return result;
}

export function paginateRows(rows, requestedPage, pageSize = 50) {
  if (!Number.isInteger(pageSize) || pageSize < 1) throw new RangeError('pageSize must be a positive integer');
  const pageCount = Math.max(1, Math.ceil(rows.length / pageSize));
  const page = Math.min(pageCount, Math.max(1, Number.isInteger(requestedPage) ? requestedPage : 1));
  const start = (page - 1) * pageSize;
  const end = Math.min(rows.length, start + pageSize);
  return { rows: rows.slice(start, end), page, pageCount, start, end };
}
