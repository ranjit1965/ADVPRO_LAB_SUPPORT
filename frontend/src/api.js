export async function api(method, path, body) {
  const res = await fetch('/api/' + path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = {};
  try { data = await res.json(); } catch (e) { /* ignore */ }
  if (!res.ok || data.ok === false) { const e = new Error(data.error || 'Server error (' + res.status + ')'); e.status = res.status; throw e; }
  return data;
}

export const enc = encodeURIComponent;

// The Excel / CSV file of an <input type="file"> as {name, data}; refuses what the server cannot read
export function readSheet(e, max = 10 * 1024 * 1024) {
  const f = e.target.files[0]; e.target.value = '';
  return new Promise((ok, no) => {
    if (!f) return ok(null);
    if (/\.xls$/i.test(f.name)) return no(new Error('This is an old .xls file. Open it in Excel, choose Save As > Excel Workbook (.xlsx), then choose that file.'));
    if (!/\.(xlsx|xlsm|csv)$/i.test(f.name)) return no(new Error('Choose an Excel (.xlsx) or CSV file'));
    if (f.size > max) return no(new Error('The file is larger than ' + Math.round(max / 1048576) + ' MB'));
    const rd = new FileReader();
    rd.onerror = () => no(new Error('The file could not be read. Close it in Excel and try again.'));
    rd.onload = () => ok({ name: f.name, data: rd.result });
    rd.readAsDataURL(f);
  });
}
