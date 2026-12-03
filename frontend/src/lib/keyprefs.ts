/**
 * Where the user's own shortcuts are kept, and how the copies agree.
 *
 * This browser always keeps a copy (localStorage `tdp-keys`, read first so hints are right on the first paint).
 * The user may also keep the shortcuts in the account, so every browser follows. Rules, in order:
 *   - nothing to compare (not logged in, or "This Browser" chosen): nothing happens;
 *   - same keys: remember the account version;
 *   - only the account copy changed since the last sync: take it, silently;
 *   - only this browser changed (and the account is the chosen place): save it to the account, silently;
 *   - both changed (or never compared): ask, once, with "Remember my choice".
 * The server refuses a save made from an older copy (409), so one browser never overwrites another by accident.
 */
import { api, ApiError } from './api';
import { canEdit, me } from './auth';
import { COMMANDS, KEYS_STORE, command, keysOf, label, setOverrides } from './keys';
import { esc, h } from './ui';

export type Keys = Record<string, string[]>;
export type Store = 'browser' | 'account';
export type Choice = 'ask' | 'browser' | 'account';

export interface KeyState {
  /** this browser's own keys (only commands that differ from the defaults) */
  keys: Keys;
  /** where changes are saved; undefined until the user has chosen */
  store?: Store;
  /** version of the account copy this browser last agreed with */
  base?: number;
  /** the keys as they were at that moment (to tell who changed since) */
  synced?: Keys;
  /** what to do when both copies changed */
  choice: Choice;
}

export function keyState(): KeyState {
  try {
    const j = JSON.parse(localStorage.getItem(KEYS_STORE) || '{}');
    return { keys: j.keys ?? {}, store: j.store, base: j.base, synced: j.synced, choice: j.choice ?? 'ask' };
  } catch { return { keys: {}, choice: 'ask' }; }
}

function write(patch: Partial<KeyState>): KeyState {
  const s = { ...keyState(), ...patch };
  localStorage.setItem(KEYS_STORE, JSON.stringify(s));
  if ('keys' in patch) setOverrides(s.keys);
  dispatchEvent(new CustomEvent('tdp-keys'));
  return s;
}

/** only what differs from the defaults, in a stable order */
export function normal(k: Keys): Keys {
  const out: Keys = {};
  for (const c of COMMANDS) {
    const v = k[c.id];
    if (!Array.isArray(v)) continue;
    const def = c.keys.join(' ');
    if (v.join(' ') !== def) out[c.id] = v;
  }
  return out;
}
const same = (a: Keys, b: Keys) => JSON.stringify(normal(a)) === JSON.stringify(normal(b));
const empty = (k: Keys) => Object.keys(normal(k)).length === 0;

export function setChoice(choice: Choice) { write({ choice }); }

// ---------------------------------------------------------------- saving
/** save the keys here, and in the account when that is where they are kept; 'conflict' = the account changed elsewhere */
export async function saveKeys(next: Keys): Promise<'saved' | 'conflict' | 'offline'> {
  const keys = normal(next);
  const st = write({ keys });
  if (st.store !== 'account' || !canEdit()) return 'saved';
  try {
    const r = await api.putPref('keys', keys, st.base ?? 0);
    write({ base: r.version, synced: keys });
    return 'saved';
  } catch (e) {
    return e instanceof ApiError && e.status === 409 ? 'conflict' : 'offline';
  }
}

/** choose where the keys are kept; choosing the account compares both copies first */
export async function setStore(store: Store): Promise<void> {
  write({ store });
  if (store === 'account') await syncKeys();
}

// ---------------------------------------------------------------- comparing
async function push(keys: Keys, seen: number): Promise<boolean> {
  try {
    const r = await api.putPref('keys', normal(keys), seen);
    write({ store: 'account', base: r.version, synced: normal(keys) });
    return true;
  } catch { return false; }
}

function adopt(theirs: Keys, version: number) {
  write({ keys: normal(theirs), store: 'account', base: version, synced: normal(theirs) });
}

/** compare this browser's keys with the account's; changes the keys in place. Call once per page, after load. */
export async function syncKeys(): Promise<void> {
  await me();
  const st0 = keyState();
  if (!canEdit() || st0.store === 'browser') return;
  let acc: { value: Keys; version: number } | null;
  try { acc = (await api.prefs()).groups.keys as any ?? null; } catch { return; } // offline: keep going with this browser's keys
  const st = keyState();
  const mine = normal(st.keys);
  const localChanged = !same(mine, st.synced ?? {});
  if (!acc) {
    if (st.store === 'account' && localChanged) await push(mine, 0);
    return;
  }
  const theirs = normal(acc.value);
  if (same(mine, theirs)) { write({ store: 'account', base: acc.version, synced: mine }); return; }
  if (!localChanged) { adopt(theirs, acc.version); return; }
  if (st.store === 'account' && st.base === acc.version) { await push(mine, acc.version); return; }
  // both changed, or the two were never compared
  if (st.choice === 'browser') { await push(mine, acc.version); return; }
  if (st.choice === 'account') { adopt(theirs, acc.version); return; }
  const r = await askWhichKeys(mine, theirs);
  if (r.pick === 'browser') await push(mine, acc.version);
  else if (r.pick === 'account') adopt(theirs, acc.version);
  else if (r.pick === 'separate') write({ store: 'browser' });
  if (r.remember && (r.pick === 'browser' || r.pick === 'account')) write({ choice: r.pick });
}

// ---------------------------------------------------------------- the question
function shown(k: Keys, id: string): string {
  const keys = k[id] ?? command(id)?.keys ?? [];
  return keys.length ? keys.map((s) => `<kbd class="kbd">${esc(label(s))}</kbd>`).join(' ') : '<span class="text-ink-400">none</span>';
}

function askWhichKeys(mine: Keys, theirs: Keys): Promise<{ pick: 'browser' | 'account' | 'separate' | null; remember: boolean }> {
  return new Promise((resolve) => {
    const back = document.activeElement as HTMLElement | null;
    const ids = COMMANDS.filter((c) => (mine[c.id] ?? c.keys).join(' ') !== (theirs[c.id] ?? c.keys).join(' ')).map((c) => c.id);
    const rows = ids.slice(0, 8).map((id) => `<tr class="border-t border-ink-100"><td class="py-1 pr-3 text-ink-800">${esc(command(id)!.label)}</td>`
      + `<td class="py-1 pr-3">${shown(mine, id)}</td><td class="py-1">${shown(theirs, id)}</td></tr>`).join('');
    const more = ids.length > 8 ? `<p class="text-[12px] text-ink-500 mt-1">and ${ids.length - 8} more</p>` : '';
    const dlg = h(`<dialog aria-labelledby="kd-t" class="panel p-0 shadow-2xl backdrop:bg-black/40 w-[560px] max-w-[92vw] m-auto border-ink-300">
      <div class="px-5 pt-4 pb-2"><h3 id="kd-t" class="font-semibold text-ink-900">Your Shortcuts Differ</h3></div>
      <div class="px-5 pb-3 text-[13px] text-ink-600">
        <p class="mb-2">This browser and your account have different keyboard shortcuts. Which should be used?</p>
        <table class="w-full text-[12.5px] text-left"><thead><tr class="text-ink-500"><th class="font-normal pb-1">Action</th><th class="font-normal pb-1">This browser</th><th class="font-normal pb-1">My account</th></tr></thead><tbody>${rows}</tbody></table>${more}
        <label class="flex items-center gap-lg mt-3 text-ink-800"><input id="kd-rem" type="checkbox" class="accent-brand-700" />Remember my choice <span class="text-ink-500">(change it later in Settings)</span></label>
      </div>
      <div class="flex flex-wrap justify-end gap-lg px-5 py-3 bg-ink-50 border-t border-ink-200">
        <button class="btn-ghost" value="separate" title="Each keeps its own; changes here are no longer saved in your account">Keep Both Separate</button>
        <button class="btn-line" value="browser" autofocus>Use This Browser's</button>
        <button class="btn-primary" value="account">Use My Account's</button>
      </div></dialog>`) as HTMLDialogElement;
    document.body.append(dlg);
    dlg.addEventListener('click', (e) => {
      const v = (e.target as HTMLElement).closest('button')?.value;
      if (v) dlg.close(v);
    });
    dlg.addEventListener('close', () => {
      const pick = ['browser', 'account', 'separate'].includes(dlg.returnValue) ? dlg.returnValue as 'browser' | 'account' | 'separate' : null;
      resolve({ pick, remember: (dlg.querySelector('#kd-rem') as HTMLInputElement).checked });
      dlg.remove();
      back?.focus();
    });
    dlg.showModal();
  });
}

export { keysOf };
