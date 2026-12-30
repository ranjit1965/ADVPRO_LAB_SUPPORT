// Field checks used by every form. The server (server.py) repeats them, so a bad value can never be saved.
import { useState } from 'react';

const txt = v => String(v ?? '').trim();

export const need = (v, label, max = 120) => (!txt(v) ? label + ' is required' : txt(v).length > max ? label + ': at most ' + max + ' characters' : '');
export const short = (v, label, max = 80) => (txt(v).length > max ? label + ': at most ' + max + ' characters' : '');
export const isDate = (v, label, { required, max } = {}) => (!txt(v) ? (required ? label + ' is required' : '')
  : !/^\d{4}-\d{2}-\d{2}$/.test(v) || v < '1980-01-01' ? label + ' is not a valid date'
    : max && v > max ? label + ' cannot be in the future' : '');
export const amount = (v, label) => (txt(v) === '' ? '' : !(Number(v) >= 0) ? label + ' must be 0 or more' : Number(v) > 1e9 ? label + ' is too large' : '');
export const whole = (v, label, lo, hi, required) => (txt(v) === '' ? (required ? label + ' is required' : '')
  : !/^\d+$/.test(txt(v)) || +v < lo || +v > hi ? label + ' must be a whole number from ' + lo + ' to ' + hi.toLocaleString('en-IN') : '');
export const idCode = (v, label) => need(v, label, 30) || (/^[A-Za-z0-9][A-Za-z0-9._/-]*$/.test(txt(v)) ? '' : 'Use letters, numbers, dot, dash or slash, without spaces');
export const quantity = v => (!txt(v) ? 'Quantity is required' : /^(na|n\/a|nil|\d+(\.\d+)?(\s*(&|\+|,|x)\s*\d+)*\s*[a-z.]{0,12})$/i.test(txt(v)) ? '' : 'Enter a number (5, 4 & 2, 10 pcs) or NA');

// Errors show after the first press of Save, then update while the person types.
//   const check = useCheck({ name: need(f.name, 'Name') });   <Field error={check.err('name')}>   if (!check.ok()) return;
export function useCheck(errors) {
  const [on, setOn] = useState(false);
  const count = Object.values(errors).filter(Boolean).length;
  return {
    count: on ? count : 0,
    err: k => (on && errors[k]) || '',
    reset: () => setOn(false),
    ok: () => {
      setOn(true);
      if (count) setTimeout(() => { const el = document.querySelector('.invalid input, .invalid select, .invalid textarea, .invalid button'); if (el) el.focus(); }, 0);
      return !count;
    },
  };
}
