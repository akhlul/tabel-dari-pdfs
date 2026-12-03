import { expect, test } from 'bun:test';
import { ariaKeys, clashes, COMMANDS, conflict, isReserved, specOf, keyLabel, keysOf, matchCmd, matches, setOverrides, type KeyLike } from '../src/lib/keys';

const ev = (key: string, o: Partial<KeyLike> = {}): KeyLike => ({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...o });

test('no two commands share a key where both could fire (Windows/Linux and Mac)', () => {
  expect(clashes(false)).toEqual([]);
  expect(clashes(true)).toEqual([]);
});

test('Mod is Ctrl on Windows/Linux and Cmd on a Mac, never both', () => {
  expect(matches(ev('z', { ctrlKey: true }), 'Mod+Z', false)).toBe(true);
  expect(matches(ev('z', { metaKey: true }), 'Mod+Z', false)).toBe(false);
  expect(matches(ev('z', { metaKey: true }), 'Mod+Z', true)).toBe(true);
  expect(matches(ev('z', { ctrlKey: true }), 'Mod+Z', true)).toBe(false);
});

test('modifiers match exactly: Ctrl+R is not R, Mod+Shift+M is not Mod+M', () => {
  expect(matches(ev('r'), 'R', false)).toBe(true);
  expect(matches(ev('R'), 'R', false)).toBe(true); // caps lock
  expect(matches(ev('r', { ctrlKey: true }), 'R', false)).toBe(false);
  expect(matches(ev('r', { shiftKey: true }), 'R', false)).toBe(false);
  expect(matchCmd(ev('m', { ctrlKey: true }), ['grid'], false)?.id).toBe('cells.merge');
  expect(matchCmd(ev('M', { ctrlKey: true, shiftKey: true }), ['grid'], false)?.id).toBe('cells.unmerge');
  expect(matchCmd(ev('v', { metaKey: true }), ['workspace'], true)).toBeNull();
  expect(matchCmd(ev('j', { ctrlKey: true }), ['workspace'], false)).toBeNull();
});

test('Delete and Restore are the same key without and with Shift', () => {
  expect(matchCmd(ev('Delete'), ['workspace'], false)?.id).toBe('table.delete');
  expect(matchCmd(ev('Delete', { shiftKey: true }), ['workspace'], false)?.id).toBe('table.restore');
});

test('plus and minus work without a modifier only, so the browser keeps Ctrl+= and Ctrl+-', () => {
  expect(matchCmd(ev('+', { shiftKey: true }), ['workspace'], false)?.id).toBe('pdf.zoomIn');
  expect(matchCmd(ev('='), ['workspace'], false)?.id).toBe('pdf.zoomIn');
  expect(matchCmd(ev('-'), ['workspace'], false)?.id).toBe('pdf.zoomOut');
  expect(matchCmd(ev('=', { ctrlKey: true }), ['workspace'], false)).toBeNull();
  expect(matchCmd(ev('-', { ctrlKey: true }), ['workspace'], false)).toBeNull();
});

test('Alt+digit works on a Mac, where Option types another character', () => {
  expect(matchCmd({ ...ev('¡', { altKey: true }), code: 'Digit1' }, ['global'], true)?.id).toBe('pane.pdf');
  expect(matchCmd({ ...ev('1', { altKey: true }), code: 'Digit1' }, ['global'], false)?.id).toBe('pane.pdf');
  expect(matchCmd({ ...ev('‘', { altKey: true }), code: 'BracketRight' }, ['global'], true)?.id).toBe('tab.next');
});

test('Mac Merge Cells uses Option, so Cmd+M stays "minimize window"', () => {
  expect(keyLabel('cells.merge', true)).toBe('Option+Cmd+M');
  expect(keyLabel('cells.unmerge', true)).toBe('Option+Shift+Cmd+M');
  expect(matchCmd({ ...ev('µ', { metaKey: true, altKey: true }), code: 'KeyM' }, ['grid'], true)?.id).toBe('cells.merge');
  expect(matchCmd(ev('m', { metaKey: true }), ['grid'], true)).toBeNull();
  expect(keyLabel('cells.merge', false)).toBe('Ctrl+M');
});

test('labels and aria-keyshortcuts', () => {
  expect(keyLabel('table.restore', false)).toBe('Shift+Del');
  expect(keyLabel('pdf.zoomIn', false)).toBe('+');
  expect(keyLabel('edit.redo', false)).toBe('Ctrl+Y');
  expect(keyLabel('edit.redo', true)).toBe('Shift+Cmd+Z');
  expect(ariaKeys('edit.undo', false)).toBe('Control+Z');
  expect(ariaKeys('table.delete', false)).toBe('Delete');
});

test('own keys replace the defaults', () => {
  setOverrides({ 'table.valid': ['A'] });
  expect(keysOf('table.valid')).toEqual(['A']);
  expect(matchCmd(ev('a'), ['workspace'], false)?.id).toBe('table.valid');
  expect(matchCmd(ev('v'), ['workspace'], false)).toBeNull();
  setOverrides({});
});

test('every command has a Title Case label and at least one key', () => {
  for (const c of COMMANDS) {
    expect(c.keys.length).toBeGreaterThan(0);
    expect(/^[A-Z]/.test(c.label)).toBe(true);
  }
});

test('a recorded key press matches the spec it produces (round trip)', () => {
  const presses: [KeyLike, boolean][] = [
    [{ ...ev('z', { ctrlKey: true }), code: 'KeyZ' }, false],
    [{ ...ev('Z', { ctrlKey: true, shiftKey: true }), code: 'KeyZ' }, false],
    [{ ...ev('µ', { metaKey: true, altKey: true }), code: 'KeyM' }, true],
    [{ ...ev('¡', { altKey: true }), code: 'Digit1' }, true],
    [ev('Delete', { shiftKey: true }), false],
    [ev('ArrowDown', { shiftKey: true }), false],
    [ev('+', { shiftKey: true }), false],
    [ev('?', { shiftKey: true }), false],
    [ev('F10', { shiftKey: true }), false],
    [ev('ContextMenu'), false],
    [ev(' '), false],
    [ev('PageDown', { ctrlKey: true }), false],
  ];
  for (const [e, mac] of presses) {
    const spec = specOf(e, mac);
    expect(spec).not.toBeNull();
    expect(matches(e, spec!, mac)).toBe(true);
  }
  expect(specOf(ev('Shift', { shiftKey: true }), false)).toBeNull();
  expect(specOf(ev('Tab'), false)).toBeNull();
  expect(specOf({ ...ev('z', { ctrlKey: true }), code: 'KeyZ' }, false)).toBe('Mod+Z');
  expect(specOf({ ...ev('z', { ctrlKey: true }), code: 'KeyZ' }, true)).toBe('Mod+Z'.replace('Mod', 'Ctrl'));
});

test('a key already in use is reported where both would fire, not elsewhere', () => {
  expect(conflict('table.valid', 'X', false)?.id).toBe('table.invalid');
  expect(conflict('table.valid', 'Mod+Z', false)).toBeNull(); // grid only, the workspace never sees it
  expect(conflict('list.open', 'V', false)?.id).toBe('table.valid'); // workspace keys also fire on the list
  expect(conflict('cells.merge', 'Alt+1', false)?.id).toBe('pane.pdf'); // global fires everywhere
  expect(isReserved('Mod+R', false)).toBe(true);
  expect(isReserved('Mod+M', false)).toBe(false);
});
