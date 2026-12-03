/**
 * Keyboard shortcuts of the workspace, in one place.
 * Handlers ask `matchCmd`, menus and tooltips ask `keyLabel`, so a hint can never disagree with the behaviour.
 *
 * A key is written `Mod+Shift+Z`:
 *  - `Mod` is Cmd on a Mac and Ctrl elsewhere; `Ctrl`, `Alt`, `Shift` and `Meta` are literal.
 *  - the last part is a letter, a digit or a name (`Del`, `Esc`, `Enter`, `Space`, `PageDown`, `Menu`, `Plus`…).
 *  - modifiers must match exactly: `R` is not triggered by Ctrl+R, and `Mod+M` not by Mod+Shift+M.
 */

/**
 * global: works everywhere, also while typing (panes, tabs);
 * workspace: the page, but not while typing in a field or with a dialog open;
 * list: the table list has focus; grid: a cell has focus.
 */
export type Scope = 'global' | 'workspace' | 'list' | 'grid';

export interface Cmd {
  id: string;
  label: string;
  scope: Scope;
  keys: string[];
  /** other keys on a Mac (the first one is shown) */
  mac?: string[];
  /** the browser already does it (paste); only listed, so menus can show the key */
  native?: boolean;
}

export const SCOPE_LABEL: Record<Scope, string> = { global: 'Everywhere', workspace: 'Workspace', list: 'Table List', grid: 'Cells' };

export const COMMANDS: Cmd[] = [
  { id: 'pane.pdf', label: 'Show PDF', scope: 'global', keys: ['Alt+1'] },
  { id: 'pane.list', label: 'Show Table List', scope: 'global', keys: ['Alt+2'] },
  { id: 'pane.details', label: 'Show Details', scope: 'global', keys: ['Alt+3'] },
  { id: 'pane.cells', label: 'Show Cells', scope: 'global', keys: ['Alt+4'] },
  { id: 'tab.next', label: 'Next Tab', scope: 'global', keys: ['Ctrl+PageDown', 'Alt+]'] },
  { id: 'tab.prev', label: 'Previous Tab', scope: 'global', keys: ['Ctrl+PageUp', 'Alt+['] },

  { id: 'focus.toggle', label: 'Single Pane (Focus Mode)', scope: 'workspace', keys: ['F'] },
  { id: 'pdf.draw', label: 'Draw Area', scope: 'workspace', keys: ['R'] },
  { id: 'pdf.text', label: 'Select Text', scope: 'workspace', keys: ['T'] },
  { id: 'pdf.cancel', label: 'Stop Drawing or Selecting', scope: 'workspace', keys: ['Esc'] },
  { id: 'pdf.zoomIn', label: 'Zoom In', scope: 'workspace', keys: ['Plus', 'Equal'] },
  { id: 'pdf.zoomOut', label: 'Zoom Out', scope: 'workspace', keys: ['Minus'] },
  { id: 'table.valid', label: 'Flag as Valid', scope: 'workspace', keys: ['V'] },
  { id: 'table.invalid', label: 'Flag as Not a Table', scope: 'workspace', keys: ['X'] },
  { id: 'table.delete', label: 'Delete', scope: 'workspace', keys: ['Del'] },
  { id: 'table.restore', label: 'Restore', scope: 'workspace', keys: ['Shift+Del'] },
  { id: 'table.next', label: 'Next Table', scope: 'workspace', keys: ['J'] },
  { id: 'table.prev', label: 'Previous Table', scope: 'workspace', keys: ['K'] },

  { id: 'list.open', label: 'Open in Editor', scope: 'list', keys: ['Enter'] },
  { id: 'list.toggle', label: 'Select or Unselect Table', scope: 'list', keys: ['Space'] },
  { id: 'list.selectAll', label: 'Select All Tables', scope: 'list', keys: ['Mod+A'] },
  { id: 'list.expand', label: 'Show Joined Parts', scope: 'list', keys: ['Right'] },
  { id: 'list.collapse', label: 'Hide Joined Parts', scope: 'list', keys: ['Left'] },
  { id: 'list.menu', label: 'More Actions', scope: 'list', keys: ['Menu', 'Shift+F10'] },

  { id: 'edit.undo', label: 'Undo', scope: 'grid', keys: ['Mod+Z'] },
  { id: 'edit.redo', label: 'Redo', scope: 'grid', keys: ['Mod+Y', 'Mod+Shift+Z'], mac: ['Mod+Shift+Z', 'Mod+Y'] },
  { id: 'cells.merge', label: 'Merge Cells', scope: 'grid', keys: ['Mod+M'], mac: ['Mod+Alt+M'] },
  { id: 'cells.unmerge', label: 'Unmerge Cells', scope: 'grid', keys: ['Mod+Shift+M'], mac: ['Mod+Alt+Shift+M'] },
  { id: 'cells.clear', label: 'Clear Contents', scope: 'grid', keys: ['Del', 'Backspace'] },
  { id: 'cells.copy', label: 'Copy', scope: 'grid', keys: ['Mod+C'] },
  { id: 'cells.paste', label: 'Paste', scope: 'grid', keys: ['Mod+V'], native: true },
  // arrows leave a cell only at the end of its text; before that they move the caret
  { id: 'cell.up', label: 'Cell Above', scope: 'grid', keys: ['Up', 'Mod+Up'] },
  { id: 'cell.down', label: 'Cell Below', scope: 'grid', keys: ['Down', 'Mod+Down'] },
  { id: 'cell.left', label: 'Cell to the Left', scope: 'grid', keys: ['Left'] },
  { id: 'cell.right', label: 'Cell to the Right', scope: 'grid', keys: ['Right'] },
  { id: 'cell.enter', label: 'Cell Below, Adds a Row at the End', scope: 'grid', keys: ['Enter'] },
  { id: 'cell.enterUp', label: 'Cell Above', scope: 'grid', keys: ['Shift+Enter'] },
  { id: 'cells.extendUp', label: 'Extend Selection Up', scope: 'grid', keys: ['Shift+Up'] },
  { id: 'cells.extendDown', label: 'Extend Selection Down', scope: 'grid', keys: ['Shift+Down'] },
  { id: 'cells.extendLeft', label: 'Extend Selection Left', scope: 'grid', keys: ['Shift+Left'] },
  { id: 'cells.extendRight', label: 'Extend Selection Right', scope: 'grid', keys: ['Shift+Right'] },
  { id: 'cells.selectRow', label: 'Select Row', scope: 'grid', keys: ['Alt+R'] },
  { id: 'cells.selectColumn', label: 'Select Column', scope: 'grid', keys: ['Alt+C'] },
  { id: 'cells.menu', label: 'More Actions', scope: 'grid', keys: ['Menu', 'Shift+F10'] },
  { id: 'cells.deselect', label: 'Clear Selection, Then Leave the Cells', scope: 'grid', keys: ['Esc'] },

  { id: 'help.open', label: 'Keyboard Shortcuts', scope: 'workspace', keys: ['?'] },
];

const BY_ID = new Map(COMMANDS.map((c) => [c.id, c]));
export const command = (id: string) => BY_ID.get(id);

export const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || '');

let overrides: Record<string, string[]> = {};
/** the user's own keys, by command id (a command missing here keeps its defaults) */
export function setOverrides(o: Record<string, string[]>) { overrides = o; }
export const getOverrides = () => overrides;

/** where this browser keeps the user's keys (see keyprefs.ts for the account copy) */
export const KEYS_STORE = 'tdp-keys';
/** read the stored keys once, before any page draws a hint */
export function applyStoredKeys() {
  try {
    const k = JSON.parse(localStorage.getItem(KEYS_STORE) || '{}')?.keys;
    setOverrides(k && typeof k === 'object' ? k : {});
  } catch { setOverrides({}); }
}
if (typeof localStorage !== 'undefined') applyStoredKeys();

export function keysOf(id: string, mac = isMac): string[] {
  const c = BY_ID.get(id);
  if (!c) return [];
  return overrides[id] ?? (mac && c.mac ? c.mac : c.keys);
}

// ---------------------------------------------------------------- parsing and matching
export interface KeyLike { key: string; code?: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean; shiftKey: boolean }

interface Chord { ctrl: boolean; meta: boolean; alt: boolean; shift: boolean; key: string }

const NAMED: Record<string, string> = {
  Del: 'Delete', Esc: 'Escape', Enter: 'Enter', Space: ' ', Backspace: 'Backspace', Tab: 'Tab', Home: 'Home', End: 'End',
  PageUp: 'PageUp', PageDown: 'PageDown', Up: 'ArrowUp', Down: 'ArrowDown', Left: 'ArrowLeft', Right: 'ArrowRight', Menu: 'ContextMenu', F10: 'F10',
};
/** keys whose own character already tells them apart: Shift is not part of the match (+ is Shift+= on some layouts) */
const SYMBOL: Record<string, string> = { Plus: '+', Minus: '-', Equal: '=', '[': '[', ']': ']', '?': '?' };
const SYMBOL_CODE: Record<string, string> = { '[': 'BracketLeft', ']': 'BracketRight' };
const SHOWN: Record<string, string> = { Plus: '+', Minus: '-', Equal: '=', Menu: 'Menu' };

export function parse(spec: string, mac = isMac): Chord {
  const parts = spec.split('+');
  const key = parts.pop()!; // the plus key is spelled `Plus`, so splitting on + is safe
  const c: Chord = { ctrl: false, meta: false, alt: false, shift: false, key };
  for (const p of parts) {
    if (p === 'Mod') mac ? (c.meta = true) : (c.ctrl = true);
    else if (p === 'Ctrl') c.ctrl = true;
    else if (p === 'Meta' || p === 'Cmd') c.meta = true;
    else if (p === 'Alt') c.alt = true;
    else if (p === 'Shift') c.shift = true;
  }
  return c;
}

export function matches(e: KeyLike, spec: string, mac = isMac): boolean {
  const c = parse(spec, mac);
  if (e.ctrlKey !== c.ctrl || e.metaKey !== c.meta || e.altKey !== c.alt) return false;
  const sym = SYMBOL[c.key];
  if (!sym && e.shiftKey !== c.shift) return false;
  if (sym) return SYMBOL_CODE[c.key] ? e.code === SYMBOL_CODE[c.key] || e.key === sym : e.key === sym;
  if (/^[0-9]$/.test(c.key)) return e.code ? e.code === `Digit${c.key}` : e.key === c.key; // Option+1 types ¡ on a Mac
  if (/^[A-Za-z]$/.test(c.key)) {
    if (e.key.toLowerCase() === c.key.toLowerCase()) return true;
    return !/^[A-Za-z]$/.test(e.key) && e.code === `Key${c.key.toUpperCase()}`; // Option+M types µ, other layouts type other letters
  }
  return e.key === (NAMED[c.key] ?? c.key);
}

/** the command a key press means in these scopes (first one wins; the registry has no clashes) */
export function matchCmd(e: KeyLike, scopes: Scope[], mac = isMac): Cmd | null {
  for (const c of COMMANDS) {
    if (c.native || !scopes.includes(c.scope)) continue;
    if (keysOf(c.id, mac).some((k) => matches(e, k, mac))) return c;
  }
  return null;
}

// ---------------------------------------------------------------- display
export function label(spec: string, mac = isMac): string {
  const c = parse(spec, mac);
  const mods = [c.ctrl && 'Ctrl', c.alt && (mac ? 'Option' : 'Alt'), c.shift && 'Shift', c.meta && 'Cmd'].filter(Boolean);
  const key = SHOWN[c.key] ?? (/^[a-z]$/.test(c.key) ? c.key.toUpperCase() : c.key);
  return [...mods, key].join('+');
}

/** the first key of a command, as written in menus and tooltips; '' when it has none */
export function keyLabel(id: string, mac = isMac): string {
  const k = keysOf(id, mac)[0];
  return k ? label(k, mac) : '';
}

/** `aria-keyshortcuts` value of a command */
export function ariaKeys(id: string, mac = isMac): string {
  return keysOf(id, mac).map((k) => {
    const c = parse(k, mac);
    const key = ({ Del: 'Delete', Esc: 'Escape', Plus: '+', Minus: '-', Equal: '=', Menu: 'ContextMenu', Space: ' ' } as Record<string, string>)[c.key] ?? (/^[a-z]$/i.test(c.key) ? c.key.toUpperCase() : c.key);
    return [c.ctrl && 'Control', c.alt && 'Alt', c.shift && 'Shift', c.meta && 'Meta', key].filter(Boolean).join('+');
  }).join(' ');
}

/** can a key of `a` fire where a key of `b` does? (global fires before everything, workspace also fires on a focused list) */
const sees = (a: Cmd, b: Cmd) => a.scope === b.scope || a.scope === 'global' || b.scope === 'global'
  || (a.scope === 'workspace' && b.scope === 'list') || (a.scope === 'list' && b.scope === 'workspace');

function sameChord(ka: string, kb: string, mac: boolean): boolean {
  const x = parse(ka, mac), y = parse(kb, mac);
  const sx = SYMBOL[x.key] ? '' : String(x.shift), sy = SYMBOL[y.key] ? '' : String(y.shift);
  return x.ctrl === y.ctrl && x.meta === y.meta && x.alt === y.alt && sx === sy && x.key.toLowerCase() === y.key.toLowerCase();
}

/** commands that share a key in a scope where both could fire (used by the test, and by the Settings page) */
export function clashes(mac = isMac): [string, string, string][] {
  const out: [string, string, string][] = [];
  for (let i = 0; i < COMMANDS.length; i++) for (let j = i + 1; j < COMMANDS.length; j++) {
    const a = COMMANDS[i]!, b = COMMANDS[j]!;
    if (!sees(a, b)) continue;
    for (const ka of keysOf(a.id, mac)) for (const kb of keysOf(b.id, mac)) if (sameChord(ka, kb, mac)) out.push([a.id, b.id, ka]);
  }
  return out;
}

/** the other command that already uses `spec` where it would fire, if any */
export function conflict(id: string, spec: string, mac = isMac): Cmd | null {
  const me = BY_ID.get(id);
  if (!me) return null;
  for (const c of COMMANDS) {
    if (c.id === id || !sees(me, c)) continue;
    if (keysOf(c.id, mac).some((k) => sameChord(k, spec, mac))) return c;
  }
  return null;
}

// ---------------------------------------------------------------- recording a key (Settings)
const NAME_OF: Record<string, string> = {
  Delete: 'Del', Escape: 'Esc', ' ': 'Space', ArrowUp: 'Up', ArrowDown: 'Down', ArrowLeft: 'Left', ArrowRight: 'Right',
  ContextMenu: 'Menu', '+': 'Plus', '-': 'Minus', '=': 'Equal',
};
const MODIFIER_KEYS = new Set(['Shift', 'Control', 'Alt', 'Meta', 'AltGraph', 'CapsLock', 'Dead', 'Process', 'Unidentified', 'Tab']);

/** the spec of a key press (`Mod+Shift+Z`), or null for a bare modifier or a key that cannot be a shortcut (Tab) */
export function specOf(e: KeyLike, mac = isMac): string | null {
  if (MODIFIER_KEYS.has(e.key)) return null;
  let key: string;
  if (/^Digit[0-9]$/.test(e.code ?? '')) key = e.code!.slice(5);
  else if (/^Key[A-Z]$/.test(e.code ?? '') && !/^[A-Za-z]$/.test(e.key)) key = e.code!.slice(3);
  else if (/^[A-Za-z]$/.test(e.key)) key = e.key.toUpperCase();
  else key = NAME_OF[e.key] ?? e.key;
  if (!key || key.length > 1 && !(key in NAMED) && !/^F\d{1,2}$/.test(key) && !(key in SYMBOL)) return null;
  const mods: string[] = [];
  if (mac ? e.metaKey : e.ctrlKey) mods.push('Mod');
  if (mac ? e.ctrlKey : e.metaKey) mods.push(mac ? 'Ctrl' : 'Meta');
  if (e.altKey) mods.push('Alt');
  if (e.shiftKey && !SYMBOL[key]) mods.push('Shift');
  return [...mods, key].join('+');
}

/** keys the browser keeps for itself: a page cannot take them (or should not) */
const RESERVED = ['Mod+T', 'Mod+W', 'Mod+N', 'Mod+Shift+N', 'Mod+Q', 'Mod+R', 'Mod+Shift+R', 'Mod+L', 'Mod+Shift+T', 'Mod+Shift+W', 'F5', 'F11', 'F12', 'Mod+X', 'Mod+V', 'Mod+Shift+V', 'Alt+F4'];
export const isReserved = (spec: string, mac = isMac) => RESERVED.some((r) => sameChord(r, spec, mac));
