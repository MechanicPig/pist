import assert from 'node:assert/strict';
import test from 'node:test';
import { EditState } from '../../src/pist/map_preview/static/edit_state.js';
import { MapOverlays } from '../../src/pist/map_preview/static/overlays.js';
import { RoomList } from '../../src/pist/map_preview/static/room_list.js';
import { MapGeometry } from '../../../berries/src/berries/map_preview/static/geometry.js';

function state(readOnly = false) {
  return { readOnly, selected: ['start'], excludedEntities: ['two'],
    statistics: [{ aggregation: 'count', label: '草莓', entries: [{ key: 'one' }, { key: 'two' }] }],
    rooms: [
    { name: 'start', x: 0, y: 0, width: 100, height: 100, roomCount: 2,
      background: [], solids: [], respawns: [], firstClearTime: '00:01', firstClearCumulativeTime: '00:01',
      entities: [{ x: 10, y: 10, kind: 'strawberry', key: 'one' }] },
    { name: 'end', x: 100, y: 0, width: 100, height: 100,
      background: [], solids: [], respawns: [], firstClearTime: '00:02', firstClearCumulativeTime: '00:03',
      entities: [{ x: 10, y: 10, kind: 'strawberry', key: 'two' }] },
  ], firstClearRooms: ['start', 'end'], entrances: [] };
}

test('edits track selection, counts and exclusions, and load restores the saved snapshot', async () => {
  const edit = new EditState();
  assert.equal(edit.dirty, false);
  edit.load(state());
  assert.equal(edit.dirty, false);
  assert.equal(edit.roomCount, 2);
  edit.toggleRoom('end');
  edit.setRoomCount('end', 3);
  edit.toggleEntity('two');
  assert.equal(edit.dirty, true);
  assert.deepEqual(edit.payload(), { rooms: ['start', 'end'], roomCounts: { start: 2, end: 3 }, excludedEntities: [] });
  await edit.save(async () => {});
  assert.equal(edit.dirty, false);
  edit.toggleRoom('start');
  edit.load(state());
  assert.deepEqual(edit.payload(), { rooms: ['start'], roomCounts: { start: 2 }, excludedEntities: ['two'] });
  assert.equal(edit.dirty, false);
});

test('selection order is not an edit; changing an unselected count is not an edit until selected', () => {
  const edit = new EditState();
  const next = state();
  next.selected = ['start', 'end'];
  edit.load(next);
  edit.toggleRoom('start');
  edit.toggleRoom('start');
  assert.equal(edit.dirty, false);
  edit.load(state());
  edit.setRoomCount('end', 5);
  assert.equal(edit.dirty, false);
  edit.toggleRoom('end');
  assert.equal(edit.dirty, true);
});

test('box selection supports add, subtract and symmetric difference; counts stay positive integers', () => {
  const edit = new EditState();
  edit.load(state());
  edit.selectRooms(edit.rooms, {});
  assert.deepEqual([...edit.selected], ['start', 'end']);
  edit.selectRooms([edit.rooms[0]], { ctrlKey: true });
  assert.deepEqual([...edit.selected], ['end']);
  edit.selectRooms(edit.rooms, { ctrlKey: true, shiftKey: true });
  assert.deepEqual([...edit.selected], ['start']);
  for (const value of [0, -2, 1.5, NaN]) {
    edit.setRoomCount('start', value);
    assert.equal(edit.roomCount, 1);
  }
});

test('read-only state is never dirty and summary changes follow exclusions', () => {
  const edit = new EditState();
  edit.load(state(true));
  assert.equal(edit.collectibleSummaryText(), '草莓 1/2');
  edit.toggleEntity('two');
  assert.equal(edit.collectibleSummaryText(), '草莓 2/2');
  assert.equal(edit.dirty, false);
});

test('exist and select summaries preserve absence and conflicting values', () => {
  const edit = new EditState();
  const next = state();
  next.statistics = [
    { aggregation: 'exist', label: '磁带', entries: [{ key: 'cassette' }] },
    { aggregation: 'select', label: '心', absentValue: '无', entries: [
      { key: 'end-heart', value: 'end' }, { key: 'extra-heart', value: 'extra' },
    ] },
  ];
  edit.load(next);
  assert.equal(edit.collectibleSummaryText(), '磁带 有（1/1） · 心 冲突（end / extra）');
  edit.toggleEntity('cassette');
  edit.toggleEntity('extra-heart');
  assert.equal(edit.collectibleSummaryText(), '磁带 无（0/1） · 心 end（1/2）');
  edit.toggleEntity('end-heart');
  assert.equal(edit.collectibleSummaryText(), '磁带 无（0/1） · 心 无');
});

test('save confirms only the submitted snapshot and failed requests leave the baseline intact', async () => {
  const edit = new EditState();
  edit.load(state());
  edit.toggleEntity('one');
  const pending = Promise.withResolvers();
  const saving = edit.save(payload => {
    assert.deepEqual(payload.excludedEntities, ['one', 'two']);
    return pending.promise;
  });
  edit.toggleEntity('two');
  pending.resolve();
  await saving;
  assert.ok(edit.dirty);
  await assert.rejects(edit.save(async () => { throw Error('write failed'); }), /write failed/);
  assert.ok(edit.dirty);
  edit.toggleEntity('two');
  assert.equal(edit.dirty, false);
});

test('unkeyed instances still count and unmapped select values do not indicate absence', () => {
  const edit = new EditState();
  const next = state();
  next.statistics[0].entries.push({});
  next.statistics.push({ aggregation: 'select', label: '心', entries: [{}], absentValue: '无' });
  edit.load(next);
  assert.equal(edit.collectibleSummaryText(), '草莓 2/3 · 心 未确定');
});

test('canvas labels switch between room and cumulative time without changing list data', () => {
  const texts = [];
  const boxes = [];
  const ctx = new Proxy({}, { get: (target, key) => target[key] ?? (() => {}), set: (target, key, value) => { target[key] = value; return true; } });
  ctx.fillText = text => texts.push(text);
  ctx.strokeRect = (...box) => boxes.push(box);
  ctx.measureText = () => ({ width: 20 });
  const renderer = { ctx, bounds: rooms => ({ rooms, minX: 0, minY: 0, maxX: 200, maxY: 100 }),
    tileRows() {}, respawn() {}, drawSprite: () => true };
  const viewport = { scale: 1, beginFrame() {} };
  const next = state();
  next.firstClearRooms = ['start', null, 'end'];
  next.entrances = [{ room: 'end', x: 10, y: 20, width: 30, height: 40, targetTitle: 'target', available: true }];
  const geometry = new MapGeometry();
  geometry.load(next.rooms, next.entrances);
  const overlays = new MapOverlays(renderer, viewport, geometry);
  const edit = new EditState();
  edit.load(next);
  overlays.draw({ state: next, mode: 'preview', edit, showRoute: true, showTime: true, timeMode: 'room' });
  assert.ok(texts.includes('00:02'));
  assert.deepEqual(texts.filter(text => /^\d+$/.test(text)), ['1', '3']);
  assert.ok(texts.includes('target'));
  assert.ok(boxes.some(box => box.join(',') === '110,20,30,40'));
  texts.length = 0;
  overlays.draw({ state: next, mode: 'preview', edit, showRoute: true, showTime: true, timeMode: 'cumulative' });
  assert.ok(texts.includes('00:03'));
  assert.equal(next.rooms[1].firstClearTime, '00:02');
});

test('room list displays backend time text verbatim, preserving zero and missing values', t => {
  const previous = globalThis.document;
  t.after(() => { globalThis.document = previous; });
  function element() {
    return { children: [], classList: { toggle() {} },
      append(...children) { this.children.push(...children); },
      replaceChildren() { this.children.length = 0; }, addEventListener() {} };
  }
  globalThis.document = { createElement: element };
  const node = element();
  const next = state();
  next.rooms[0].firstClearTime = '-1:02:03';
  next.rooms[1].firstClearTime = '00:00';
  next.rooms.push({ name: 'deaths-only', firstClearDeath: 0 }, { name: 'missing' });
  const list = new RoomList(node, { value: '' }, {});
  list.render({ rooms: next.rooms, mode: 'preview' });
  const data = index => node.children[index].children[0].children[1];
  assert.equal(data(0).children[0].textContent, '-1:02:03');
  assert.equal(data(1).children[0].textContent, '00:00');
  assert.equal(data(2).children[0].textContent, '');
  assert.equal(data(2).children[1].textContent, '0');
  assert.equal(node.children[3].children[0].children.length, 1);
});
