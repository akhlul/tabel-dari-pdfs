/** bun test tests/title.test.ts */
import { expect, test } from 'bun:test';
import { displayTitle } from '../src/lib/title';

test('splits a region glued to a connector word', () => {
  expect(displayTitle('Penduduk Provinsi Lampunghasil Sensus Penduduk 2010')).toBe('Penduduk Provinsi Lampung hasil Sensus Penduduk 2010');
  expect(displayTitle('Statistik Bali dan Jawa')).toBe('Statistik Bali dan Jawa');
  expect(displayTitle('Indonesiadalam Angka')).toBe('Indonesia dalam Angka');
  expect(displayTitle('LampungHasil Sensus')).toBe('Lampung Hasil Sensus');
});

test('leaves ordinary words alone', () => {
  for (const t of ['Pemerintah Berhasil', 'Menghasilkan Data', 'Kota Bandung dan Padang', 'Dalam Angka 2024', 'Hasil Long Form'])
    expect(displayTitle(t)).toBe(t);
});
