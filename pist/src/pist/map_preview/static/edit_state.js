// Personal route, room counts and exclusions, independent of DOM and HTTP.
export class EditState {
  constructor() {
    this.selected = new Set();
    this.roomCounts = new Map();
    this.excludedEntities = new Set();
  }

  load(state) {
    this.rooms = state.rooms;
    this.readOnly = state.readOnly;
    this.selected = new Set(state.selected);
    this.roomCounts = new Map(state.rooms.map(room => [room.name, room.roomCount ?? 1]));
    this.excludedEntities = new Set(state.excludedEntities);
    this.statistics = state.statistics;
    this.collectibleKeys = new Set(this.statistics.flatMap(group => group.entries.map(entry => entry.key)));
    this.savedState = JSON.stringify(this.payload());
  }

  payload() {
    const rooms = this.rooms.filter(room => this.selected.has(room.name));
    return {
      rooms: rooms.map(room => room.name),
      roomCounts: Object.fromEntries(rooms.map(room => [room.name, this.roomCounts.get(room.name) ?? 1])),
      excludedEntities: [...this.excludedEntities].sort(),
    };
  }

  async save(send) {
    const submitted = this.payload();
    await send(submitted);
    this.savedState = JSON.stringify(submitted);
  }

  get dirty() {
    return this.rooms !== undefined && !this.readOnly && JSON.stringify(this.payload()) !== this.savedState;
  }

  get roomCount() {
    return [...this.selected].reduce((total, name) => total + (this.roomCounts.get(name) ?? 1), 0);
  }

  setRoomCount(name, count) {
    this.roomCounts.set(name, Number.isInteger(count) ? Math.max(1, count) : 1);
  }

  toggleRoom(name) {
    if (this.selected.has(name)) this.selected.delete(name);
    else this.selected.add(name);
  }

  selectRooms(rooms, { ctrlKey, shiftKey }) {
    for (const room of rooms) {
      if (ctrlKey && shiftKey) this.toggleRoom(room.name);
      else if (ctrlKey) this.selected.delete(room.name);
      else this.selected.add(room.name);
    }
  }

  toggleEntity(key) {
    if (this.excludedEntities.has(key)) this.excludedEntities.delete(key);
    else this.excludedEntities.add(key);
  }

  collectibleSummaryText() {
    return this.statistics.map(({ label, aggregation, entries, absentValue }) => {
      const active = entries.filter(entry => !this.excludedEntities.has(entry.key));
      const count = '' + active.length + '/' + entries.length;
      if (aggregation === 'count') return label + ' ' + count;
      if (aggregation === 'exist') return label + (active.length ? ' 有（' : ' 无（') + count + '）';
      const values = [...new Set(active.map(entry => entry.value).filter(Boolean))];
      if (!active.length) return label + ' ' + (absentValue ?? '未确定');
      if (!values.length) return label + ' 未确定';
      if (values.length === 1) return label + ' ' + values[0] + '（' + count + '）';
      return label + ' 冲突（' + values.join(' / ') + '）';
    }).join(' · ');
  }
}
