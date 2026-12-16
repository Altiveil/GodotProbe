// Behavioral tests for background refresh without requiring a desktop session
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const frontend = path.join(__dirname, '../desktop/frontend');

function fixture(practical = false, readBookmarks = false, readTimeline = false, readSignals = false, readPatches = false, storage = new Map()) {
  const changes = {disabled: 0, text: 0, replacements: 0};
  class Element {
    constructor(tag = 'div') {
      this.tag = tag; this.children = []; this.dataset = {}; this.style = {}; this.attributes = {};
      this.value = ''; this.title = ''; this.className = ''; this.hidden = false;
      this._text = ''; this._disabled = false; this.parent = null;
      this.classList = {
        toggle: (name, on) => { const set = new Set(this.className.split(' ').filter(Boolean)); if (on) set.add(name); else set.delete(name); this.className = [...set].join(' '); },
        add: name => this.classList.toggle(name, true), remove: name => this.classList.toggle(name, false)
      };
    }
    get textContent() { return this.children.length ? this.children.map(x => x.textContent).join('') : this._text; }
    set textContent(value) { changes.text++; this.children = []; this._text = String(value); }
    get disabled() { return this._disabled; }
    set disabled(value) { changes.disabled++; this._disabled = value; }
    append(...items) { for (const item of items) this.insertBefore(item, null); }
    insertBefore(item, before) {
      if (item.tag === 'fragment') { for (const child of [...item.children]) this.insertBefore(child, before); return; }
      item.remove(); const index = before ? this.children.indexOf(before) : this.children.length;
      this.children.splice(index, 0, item); item.parent = this;
    }
    remove() { if (this.parent) { this.parent.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; } }
    replaceChildren(...items) { changes.replacements++; for (const child of this.children) child.parent = null; this.children = []; this._text = ''; this.append(...items); }
    setAttribute(name, value) { this.attributes[name] = value; }
    getAttribute(name) { return this.attributes[name]; }
    click() { this.onclick?.(); }
    scrollIntoView() { this.scrolled = true; }
    focus() { this.focused = true; }
    select() {}
    getContext() { return {clearRect(){}, beginPath(){}, moveTo(){}, lineTo(){}, stroke(){}}; }
    querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
    querySelectorAll(selector) { return this.children.flatMap(child => [...(selector === '*' || child.className.split(' ').includes(selector.slice(1)) ? [child] : []), ...child.querySelectorAll(selector)]); }
  }
  const html = fs.readFileSync(path.join(frontend, 'index.html'), 'utf8');
  const elements = new Map([...html.matchAll(/id="([^"]+)"/g)].map(match => [match[1], new Element()]));
  elements.get('refreshInterval').value = '500';
  const server = {nodes: [['1','0','root','Window','',true,false],['2','1','Player','Node','',true,true]], calls: [], paused: false, get: () => 42};
  const context = vm.createContext({
    document: {
      documentElement: {lang: 'ja'},
      getElementById: id => { assert.ok(elements.has(id), 'Missing DOM ID '+id); return elements.get(id); },
      createElement: tag => new Element(tag), createDocumentFragment: () => new Element('fragment'),
      querySelectorAll: selector => [...elements.values()].flatMap(element =>
        [...(selector === '*' ? [element] : []), ...element.querySelectorAll(selector)])
    },
    localStorage: {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value)},
    setTimeout: () => {},
    window: {confirm: () => server.confirm !== false},
    fetch: async (url, options) => {
      if (url === '/app-info') {
        return {ok: true, json: async () => ({version: '2.4.1', github: 'https://github.com/Altiveil'})};
      }
      if (url === '/open-altiveil') {
        server.openedAltiveil = options.method === 'POST';
        return {ok: true};
      }
      if (url === '/timeline-export') {
        server.timelineExport = JSON.parse(options.body);
        return {json: async () => ({ok: true, path: 'timeline.json'})};
      }
      if (url === '/watch-export') {
        server.exported = JSON.parse(options.body);
        return {json: async () => ({ok: true, path: 'watch.csv'})};
      }
      const request = JSON.parse(options.body); server.calls.push(request.command);
      if (server.hook) await server.hook(request);
      if (server.failedCommand === request.command) return {json: async () => ({
        ok: false, code: 'outcome_unknown', recoverable: true, error: '操作結果不明'
      })};
      let result;
      if (request.command === 'snapshot') result = structuredClone(server.nodes);
      else if (request.command === 'inspect') result = server.properties || [];
      else if (request.command === 'inspect_batch') result = request.args.ids.map(id => server.batchProperties ? server.batchProperties(id) : server.properties || []);
      else if (request.command === 'snippets') result = {};
      else if (request.command === 'launch') { server.launch = request.args; result = {session:'new', version:'4.3', pid:17, launch_method:request.args.launch_method}; }
      else if (request.command === 'game_pane') result = server.gamePane(request.args);
      else if (request.command === 'bookmarks') result = server.bookmarks || [];
      else if (request.command === 'trace_read' || request.command === 'trace_stop') {
        result = server.trace || {events: [], cursor: request.args.cursor, dropped: 0};
      }
      else if (request.command === 'patch_list') result = server.patchNames ?? [];
      else if (request.command === 'patch_pick') result = {path:'/root/Player', class:'Node', scene:'',
        property:request.args.name, type:'Int', before:String(server.get(request.args)), after:request.args.after};
      else if (request.command === 'patch_preview') {
        server.previewed = request.args.patch;
        result = {token:'preview-ticket',reports:request.args.patch.operations.map(item => ({state:'ready', current:item.before}))};
      }
      else if (request.command === 'patch_apply') {
        server.patchUsedToken = request.args.token;
        result = {undoable:1,reports:[{state:'applied', current:'9'}]};
      }
      else if (request.command === 'patch_undo') result = {restored:1, pending:0};
      else if (request.command === 'reconnect') result = {version:'4.3', state:server.connections.shift()};
      else if (request.command === 'signals') result = server.signalSnapshots[request.args.id];
      else if (request.command === 'stop_status') result = server.stop || {rules:[],events:[]};
      else if (request.command === 'pick_status') result = server.pick || {ready:false,hits:[]};
      else if (request.command === 'exec') result = server.execution || {success:true,value:6,output:['total 6'],output_complete:true};
      else if (request.command === 'state') result = {paused: server.paused, time_scale: 1};
      else if (request.command === 'pause') { server.paused = request.args.paused; result = {}; }
      else if (request.command === 'get') {
        try { result = server.get(request.args); }
        catch (error) { return {json: async () => ({ok: false, error: error.message})}; }
      } else result = [];
      return {json: async () => ({ok: true, result})};
    }
  });
  vm.runInContext(fs.readFileSync(path.join(frontend, 'locale.js'), 'utf8'), context);
  vm.runInContext(fs.readFileSync(path.join(frontend, 'app.js'), 'utf8'), context);
  if (practical) vm.runInContext(fs.readFileSync(path.join(frontend, 'practical.js'), 'utf8'), context);
  if (readBookmarks) vm.runInContext(fs.readFileSync(path.join(frontend, 'bookmarks.js'), 'utf8'), context);
  if (readTimeline) vm.runInContext(fs.readFileSync(path.join(frontend, 'timeline.js'), 'utf8'), context);
  if (readSignals) vm.runInContext(fs.readFileSync(path.join(frontend, 'signals.js'), 'utf8'), context);
  if (readPatches) vm.runInContext(fs.readFileSync(path.join(frontend, 'patches.js'), 'utf8'), context);
  return {run: source => vm.runInContext(source, context), server, elements, changes};
}

test('the About panel displays the app version before launch and opens the official GitHub link', async () => {
  const f = fixture();
  const dialog = f.elements.get('appInfo');
  dialog.showModal = () => { dialog.open = true; };
  f.elements.get('appInfoButton').click();
  await f.run('jobs');
  assert.equal(dialog.open, true);
  assert.equal(f.elements.get('appVersion').textContent, '2.4.1');
  const link = f.elements.get('altiveilGitHub');
  assert.equal(link.href, 'https://github.com/Altiveil');
  let cancelled = false;
  link.onclick({preventDefault: () => { cancelled = true; }});
  await f.run('jobs');
  assert.equal(cancelled, true);
  assert.equal(f.server.openedAltiveil, true);
  assert.deepEqual(f.server.calls, []);
});

test('switching language updates UI copy while preserving the current node and unsaved inputs', async () => {
  const storage = new Map();
  const f = fixture(true, true, true, true, true, storage);
  f.server.nodes[1][2] = 'ノードを選択';
  await f.run('connected = true; updateSnapshot()');
  await f.run('inspect("2", nodes[1][2], true)');
  f.elements.get('expression').value = 'print("実行結果")';
  f.run('status(msg("操作中", "Working"))');
  const row = f.elements.get('tree').children[1];
  const requests = f.server.calls.length;
  f.elements.get('languageSwitch').click();
  assert.equal(f.elements.get('languageSwitch').textContent, '日本語');
  assert.equal(f.elements.get('propertiesTab').getAttribute('aria-label'), 'Properties');
  assert.equal(f.elements.get('status').textContent, 'Working');
  assert.equal(f.elements.get('title').textContent, 'ノードを選択');
  assert.equal(f.elements.get('expression').value, 'print("実行結果")');
  assert.equal(f.elements.get('tree').children[1], row);
  assert.equal(f.server.calls.length, requests);
  assert.equal(fixture(false, false, false, false, false, storage).run('document.documentElement.lang'), 'en');
  f.elements.get('languageSwitch').click();
  assert.equal(f.elements.get('status').textContent, '操作中');
  assert.equal(f.elements.get('languageSwitch').textContent, 'English');
});

test('dropping an EXE launches with the selected embedding, storage and save settings', async () => {
  const f = fixture();
  const game = 'C:/Games/日本語名/DebugGame.EXE';
  f.run('const gamePaneController = {prepare() {}, bounds: () => [0, .2, .5, .8], activate() {}}');
  f.run('sessionDirectory = "D:/Sessions"');
  f.elements.get('launchMode').value = 'embedded';
  f.elements.get('persistSave').checked = true;
  f.elements.get('linkedPack').checked = true;
  await f.run('launchDroppedGame(' + JSON.stringify({path: game}) + ')');
  assert.equal(f.elements.get('path').value, game);
  assert.deepEqual(f.server.launch, {
    path: game, embedded: true, bounds: [0, .2, .5, .8],
    session_dir: 'D:/Sessions', persist_save: true, launch_method: 'linked'
  });
  assert.equal(f.run('currentSession'), 'new');
});

test('rejected or busy drops leave the selected executable and pending save import intact', async () => {
  const f = fixture();
  const game = 'C:/Games/DebugGame.exe';
  f.elements.get('path').value = game;
  f.elements.get('persistSave').checked = true;
  f.run('pendingSaveImport = {game: "C:/Games/DebugGame.exe", path: "D:/Save"}');
  f.run('launchDroppedGame({error:"ゲームのEXEを1つだけドロップしてください"})');
  assert.match(f.elements.get('status').textContent, /1つだけ/);
  f.run('busy = true; launchDroppedGame({path:"C:/Games/Another.exe"}); busy = false');
  assert.match(f.elements.get('status').textContent, /操作が終わってから/);
  await f.run('launchDroppedGame({path:"C:/Games/Another.exe"})');
  assert.match(f.elements.get('status').textContent, /セーブ取り込み/);
  assert.equal(f.elements.get('path').value, game);
  assert.equal(f.run('pendingSaveImport.path'), 'D:/Save');
  assert.ok(!f.server.calls.includes('launch'));
});

test('the game pane sends its latest bounds and hides before opening a confirmation', async () => {
  const f = fixture();
  f.run(`
    window.addEventListener = () => {};
    document.addEventListener = () => {};
    globalThis.ResizeObserver = class { constructor(callback) { globalThis.resizePane = callback; } observe() {} };
    globalThis.setInterval = () => {};
    globalThis.innerWidth = 1000;
    globalThis.innerHeight = 800;
    globalThis.devicePixelRatio = 1;
    let gameRect = {left:200, top:100, right:700, bottom:760};
    $('gameViewport').getBoundingClientRect = () => gameRect;
  `);
  f.run(fs.readFileSync(path.join(frontend, 'game-pane.js'), 'utf8'));
  const updates = [];
  let unblock;
  f.server.hook = request => request.command === 'game_pane' && updates.length === 0
    ? new Promise(resolve => { unblock = resolve; }) : undefined;
  f.server.gamePane = args => {
    updates.push(args);
    return {input_mode: 'game', visible: args.visible};
  };
  f.run('gamePaneController.prepare(true); gamePaneController.activate(17)');
  f.run('gameRect = {left:230,top:100,right:680,bottom:760}; resizePane()');
  const hidden = f.run('gamePaneController.suspendForModal()');
  unblock();
  await hidden;
  assert.equal(updates[0].visible, true);
  assert.equal(updates[1].visible, false);
  assert.deepEqual(updates[1].bounds, [.23, .125, .68, .95]);
  f.run('gamePaneController.resumeAfterModal()');
  await new Promise(setImmediate);
  assert.equal(updates.at(-1).visible, true);
});

test('saved property opens with a new node ID and can be watched from the pin', async () => {
  const f = fixture(false, true);
  f.server.bookmarks = [{path: "/root/Main/Player", kind: "Node2D", scene: "res://main.tscn", property: "position"}];
  f.server.nodes = [
    ["10", "0", "root", "Window", "", true, false],
    ["11", "10", "Main", "Node2D", "res://main.tscn", true, true],
    ["42", "11", "Player", "Node2D", "", true, true]
  ];
  f.server.properties = [{name: "position", type: "Vector2", value: "20, 50", editable: true}];
  await f.run('connected=true; loadBookmarks()');
  f.elements.get('search').value = 'hidden by filter';
  f.elements.get('propertySearch').value = 'hidden by filter';
  f.elements.get('bookmarkRows').children[0].children[1].onclick();
  await f.run('jobs');
  assert.equal(f.run('selected.id'), "42");
  assert.equal(f.run('property.name'), "position");
  assert.equal(f.elements.get('value').focused, true);
  assert.equal(f.elements.get('search').value, "");
  assert.equal(f.elements.get('propertySearch').value, "");
  assert.equal(f.run('watches.get("42:position").value'), "20, 50");

  f.server.nodes[1][4] = "res://different.tscn";
  f.server.calls.length = 0;
  f.elements.get('bookmarkRows').children[0].children[0].onclick();
  await f.run('jobs');
  assert.equal(f.server.calls.includes('inspect'), false);
  assert.match(f.elements.get('status').textContent, /現在のシーンにありません/);
});

test('diagnostics keep polling armed rules with automatic tree refresh off', async () => {
  const f = fixture(true); await f.run('jobs');
  f.server.calls.length = 0;
  f.server.stop = {rules:[{key:1,id:'2',code:'true',active:true,error:''}], events:[]};
  f.run('connected=true; autoRefresh=false; rulePolling=true');
  await f.run('poll()');
  assert.deepEqual(f.server.calls, ['stop_status', 'state']);
  f.server.calls.length = 0; Object.keys(f.changes).forEach(key => f.changes[key] = 0);
  await f.run('poll()');
  assert.deepEqual(f.server.calls, ['stop_status']);
  assert.deepEqual(f.changes, {disabled:0,text:0,replacements:0});
  f.server.stop.rules[0].active = false; f.server.stop.events = [{id:'2',time:100,code:'true'}];
  await f.run('poll()');
  assert.equal(f.run('rulePolling'), false);
  assert.match(f.elements.get('stopEvent').textContent, /100ms/);
});

test('manual watch sampling skips frozen rows and exports their earlier history', async () => {
  const f = fixture(true);
  await f.run('jobs');
  f.run('connected = true; autoRefresh = false; selected = {id:"2",title:"Player"}; property = {name:"hp",value:4}');
  f.elements.get('watch').onclick();
  f.server.get = () => 3;
  f.elements.get('sampleWatches').onclick();
  await f.run('jobs');
  assert.equal(f.run('watches.get("2:hp").samples.length'), 1);

  f.elements.get('watchValue').children[0].children[2].onclick();
  f.run('property = {name:"text",value:""}'); f.elements.get('watch').onclick();
  f.server.calls.length = 0;
  f.server.get = ({name}) => {
    assert.equal(name, 'text');
    return "x".repeat(2047) + "🐱y";
  };
  f.elements.get('sampleWatches').onclick();
  await f.run('jobs');
  assert.deepEqual(f.server.calls, ['get']);
  assert.equal(f.run('watches.get("2:hp").samples.length'), 1);

  f.elements.get('exportWatches').onclick();
  await f.run('jobs');
  assert.equal(f.server.exported.length, 2);
  assert.equal(f.server.exported[0].value, '3');
  assert.equal(f.server.exported[0].numeric, true);
  assert.equal(f.server.exported[1].truncated, true);
  assert.equal(f.server.exported[1].value, 'x'.repeat(2047));
});

test('watch history is bounded and preserves nonnumeric samples without inventing values', async () => {
  const f = fixture(true); await f.run('jobs');
  f.run('connected=true; selected={id:"2",title:"Player"}; property={name:"hp",value:1}');
  f.elements.get('watch').onclick();
  f.run('for (let i=0;i<310;i++){const e=watches.values().next().value;e.value=i;sampleWatch(e)}');
  assert.equal(f.run('watches.values().next().value.samples.length'), 300);
  assert.equal(f.run('watches.values().next().value.samples[0].number'), 10);
  f.run('watches.values().next().value.value="removed";sampleWatch(watches.values().next().value)');
  assert.equal(f.run('watches.values().next().value.samples.at(-1).number'), null);
  assert.equal(f.run('watches.values().next().value.samples.at(-1).value'), 'removed');
});

test('condition stop displays the matching capture and can reopen older stops', async () => {
  const f = fixture(true); await f.run('jobs');
  f.run('connected=true; autoRefresh=false; rulePolling=true; tab("diagnostics");');
  const requests = [];
  f.run('const realApi=api; api=(command,args)=>command==="capture_diff"?diffStub(args):realApi(command,args)');
  f.run('let diffStub');
  const sandbox = f.run('settings => { diffStub = settings; }');
  sandbox(async args => {
    requests.push(args.event);
    return {truncated: false, changes: [
      {id: "3", path: "/Other", property: "hp", kind: "changed", before: 1, after: 2},
      {id: "2", path: "/Player", property: "visible", kind: "changed", before: true, after: false}
    ]};
  });
  f.server.stop = {rules: [], events: [
    {rule: 1, id: "3", path: "/Other", code: "target.hp < 2", scope: "target", time: 10},
    {rule: 2, id: "2", path: "/Player", code: "target.visible == false", scope: "scene", time: 20}
  ]};
  await f.run('poll()');
  assert.deepEqual(requests, [2]);
  assert.match(f.elements.get('captureStatus').textContent, /Player/);
  assert.match(f.elements.get('captureChanges').children[0].textContent, /Player/);
  f.elements.get('stopHistory').value = '1';
  f.elements.get('stopHistory').onchange();
  await f.run('jobs');
  assert.deepEqual(requests, [2, 1]);
  assert.match(f.elements.get('captureStatus').textContent, /Other/);
  f.elements.get('captureSearch').value = 'visible';
  f.elements.get('captureSearch').oninput();
  assert.equal(f.elements.get('captureChanges').children.length, 1);
});

test('loading saved code never executes it', async () => {
  const f = fixture(true); await f.run('jobs'); f.server.calls.length=0;
  f.run('renderSnippets({saved:{code:"return 42",mode:"exec"}})');
  f.elements.get('snippets').value='saved'; f.elements.get('snippets').onchange();
  assert.equal(f.elements.get('expression').value, 'return 42');
  assert.deepEqual(f.server.calls, []);
});

test('steady polling never toggles controls or rewrites visible text', async () => {
  const f = fixture(); f.run('connected = true'); await f.run('poll()');
  const rows = [...f.elements.get('tree').children];
  Object.keys(f.changes).forEach(key => f.changes[key] = 0);
  for (let i = 0; i < 12; i++) await f.run('poll()');
  assert.deepEqual(f.changes, {disabled: 0, text: 0, replacements: 0});
  assert.deepEqual(f.elements.get('tree').children, rows);
});

test('rename and state updates preserve row identity, including selected title', async () => {
  const f = fixture(); f.run('connected = true; selected = {id: "2", title: "Player", node: true}');
  await f.run('poll()'); const row = f.elements.get('tree').children[1];
  f.server.nodes[1][2] = 'Renamed'; f.server.nodes[1][5] = false;
  await f.run('poll()');
  assert.equal(f.elements.get('tree').children[1], row);
  assert.equal(row.children[1].textContent, 'Renamed');
  assert.equal(row.children[2].textContent, 'OFF');
  assert.equal(f.elements.get('title').textContent, 'Renamed');
});

test('an action arriving during a poll is queued and is not dropped', async () => {
  const f = fixture(); f.run('connected = true');
  let release, started;
  const entered = new Promise(resolve => { started = resolve; });
  const block = new Promise(resolve => { release = resolve; });
  f.server.hook = async request => { if (request.command === 'snapshot') { started(); await block; } };
  const poll = f.run('poll()'); await entered;
  const action = f.run('action(async () => { await api("pause", {paused: true}); })');
  release(); await Promise.all([poll, action]);
  assert.deepEqual(f.server.calls, ['snapshot', 'pause']);
  assert.equal(f.server.paused, true);
});

test('multiple watches keep working when one object disappears', async () => {
  const f = fixture(); f.run('connected = true; selected = {id:"2",title:"Player",node:true}; property={name:"health",value:42}');
  f.elements.get('watch').onclick();
  f.run('property={name:"score",value:7}'); f.elements.get('watch').onclick();
  f.server.get = args => { if (args.name === 'health') throw Error('Object no longer exists'); return 99; };
  await f.run('poll()');
  const rows = f.elements.get('watchValue').children;
  assert.match(rows[0].children[0].textContent, /監視終了/);
  assert.match(rows[1].children[0].textContent, /99/);
  assert.equal(f.run('connected'), true);
  rows[0].children[1].onclick(); assert.equal(f.run('watches.size'), 1);
});

test('disabling automatic refresh sends no background requests', async () => {
  const f = fixture(); f.run('connected = true'); f.elements.get('autoRefresh').onclick();
  await f.run('poll()'); assert.equal(f.server.calls.length, 0);
});

test('tool-authored UI copy has no Japanese full stops', () => {
  for (const name of ['app.js', 'practical.js', 'index.html']) assert.ok(!fs.readFileSync(path.join(frontend, name), 'utf8').includes('。'), name);
});

test('value search finds scalar properties and opens the actual property for editing', async () => {
  const f = fixture(); f.run('connected = true');
  f.server.properties = [{name:'hp',type:'Int',editable:true,value:100},{name:'items',type:'Array',value:[100]}];
  f.elements.get('valueQuery').value = '100'; f.elements.get('valueMode').value = 'exact';
  await f.elements.get('findValues').onclick();
  const hits = f.elements.get('valueResults').children;
  assert.equal(hits.length, 2);
  assert.match(hits[1].textContent, /Player \/ hp = 100/);
  await hits[1].onclick();
  assert.equal(f.run('selected.id'), '2'); assert.equal(f.run('property.name'), 'hp');
  assert.equal(f.elements.get('value').value, '100');
});

test('value search supports property names and cancellation between objects', async () => {
  const f = fixture(); f.run('connected = true');
  f.server.properties = [{name:'health',type:'Int',value:75}];
  f.elements.get('valueQuery').value = 'heal'; f.elements.get('valueMode').value = 'name';
  f.server.hook = async request => { if (request.command === 'inspect_batch') f.elements.get('cancelValues').onclick(); };
  await f.elements.get('findValues').onclick();
  assert.equal(f.elements.get('valueResults').children.length, 1);
  assert.match(f.elements.get('valueProgress').textContent, /停止/);
});

test('pause interrupts a value search after its current batch', async () => {
  const f = fixture(); f.run('connected = true');
  f.server.nodes = Array.from({length:65}, (_, i) => [String(i + 1),'0','Node'+i,'Node','',true,true]);
  f.elements.get('valueQuery').value = 'hp';
  f.elements.get('valueMode').value = 'name';
  f.server.hook = request => {
    if (request.command === 'inspect_batch') {
      assert.equal(request.args.names_only, true);
      assert.equal(f.elements.get('pause').disabled, false);
      f.elements.get('pause').onclick();
    }
  };
  await f.elements.get('findValues').onclick();
  assert.deepEqual(f.server.calls, ['snapshot','inspect_batch','pause','state']);
  assert.equal(f.server.paused, true);
  assert.match(f.elements.get('valueProgress').textContent, /停止/);
});

test('value search scans beyond 2000 nodes and pages all hits', async () => {
  const f = fixture(); f.run('connected = true');
  f.server.nodes = Array.from({length:2101}, (_, i) => [String(i + 1),'0','Item' + (i + 1),'Node','',true,true]);
  f.server.batchProperties = id => Number(id) > 1950 ? [{name:'victory',type:'Int',value:42}] : [];
  f.elements.get('valueQuery').value = 'victory'; f.elements.get('valueMode').value = 'name';
  await f.elements.get('findValues').onclick();
  assert.equal(f.elements.get('valueResults').children.length, 100);
  assert.match(f.elements.get('valueProgress').textContent, /2101\/2101 ノード · 151 件/);
  f.elements.get('valuePageNext').onclick();
  assert.equal(f.elements.get('valueResults').children.length, 51);
  assert.match(f.elements.get('valueResults').children.at(-1).textContent, /Item2101/);
});

test('mouse selection still polls with auto refresh disabled and opens a candidate', async () => {
  const f = fixture(); f.run('connected = true; autoRefresh = false');
  await f.elements.get('pick').onclick();
  f.server.pick = {ready:true,hits:[{id:'2',name:'Player',path:'/root/Player',kind:'UI bounds'}]};
  await f.run('poll()');
  assert.deepEqual(f.server.calls, ['pick_arm','pick_status']);
  assert.equal(f.run('picking'), false);
  await f.elements.get('pickResults').children[0].onclick();
  assert.equal(f.run('selected.id'), '2');
});

test('multiline runs retain code, output, failures and recall mode', async () => {
  const f = fixture(); f.run('connected=true; selected={id:"2",title:"Player",node:true}');
  f.elements.get('consoleMode').value = 'exec';
  f.elements.get('expression').value = 'var total = 6\nprint(total)\nreturn total';
  await f.elements.get('evaluate').onclick();
  assert.match(f.elements.get('consoleHistory').textContent, /total 6/);
  assert.equal(f.run('consoleRuns[0].ok'), true);
  f.server.execution = {success:false,value:null,message:'compile error',output:['SCRIPT ERROR: line 3']};
  f.elements.get('expression').value = 'var broken =';
  await f.elements.get('evaluate').onclick();
  assert.equal(f.run('consoleRuns.length'), 2);
  assert.equal(f.run('consoleRuns[0].ok'), false);
  assert.match(f.elements.get('consoleHistory').textContent, /SCRIPT ERROR/);
  f.elements.get('expressionHistory').value = '1'; f.elements.get('expressionHistory').onchange();
  assert.match(f.elements.get('expression').value, /return total/);
  f.elements.get('clearConsole').onclick(); assert.equal(f.run('consoleRuns.length'), 0);
});

test('timeline records with tree refresh off, keeps row identity, and exports its filter after disconnect', async () => {
  const f = fixture(false, false, true);
  f.run('connected = true; autoRefresh = false; currentSession = "session"');
  f.elements.get('timelineTab').click();
  f.server.trace = {events: [{seq: 4, ms: 15, kind: 'exit', id: '210', title: 'Enemy', before: '', after: 'Node'}], cursor: 4, dropped: 3};
  f.elements.get('timelineRecord').click();
  await f.run('jobs');
  const first = f.elements.get('timelineEntries').children[0];
  f.server.calls.length = 0;
  f.server.trace = {events: [{seq: 5, ms: 22, kind: 'overwrite', id: '2', title: 'Player speed', before: '9', after: '3'}], cursor: 5, dropped: 0};
  await f.run('poll()');
  assert.deepEqual(f.server.calls, ['trace_read']);
  const rows = f.elements.get('timelineEntries').children;
  assert.equal(rows[1], first);
  rows[0].click();
  assert.match(f.elements.get('timelineValues').textContent, /9\n後  3/);
  f.elements.get('timelineKind').value = 'overwrite';
  f.elements.get('timelineKind').onchange();
  assert.equal(f.elements.get('timelineEntries').children.length, 1);
  f.run('disconnect("test")');
  assert.match(f.elements.get('timelineStatus').textContent, /接続切断/);
  f.elements.get('timelineExport').click();
  await f.run('jobs');
  assert.equal(f.server.timelineExport.interrupted, true);
  assert.equal(f.server.timelineExport.dropped, 3);
  assert.deepEqual(f.server.timelineExport.events.map(event => event.seq), [5]);
  f.run('resetTimeline()');
  assert.equal(f.elements.get('timelineEntries').children.length, 0);
});

test('signal inspector filters directions, follows another object, and clears when its node leaves', async () => {
  const f = fixture(false, false, false, true);
  f.server.nodes.push(['3', '1', 'HUD', 'Control', '', true, true]);
  const link = {name: 'health_changed', method: 'refresh', flags: 1, bound: 1,
    peer: {id: '3', label: '/root/HUD', node: true}};
  f.server.signalSnapshots = {
    '2': {incoming: [], outgoing: [link], definitions: [{name:'health_changed',arguments:['new_health'],argument_count:1}], blocked:false, partial:[]},
    '3': {incoming: [{...link, peer:{id:'2',label:'/root/Player',node:true}}], outgoing: [], definitions: [], blocked:true, partial:[]}
  };
  await f.run('connected = true; currentSession = "s"; updateSnapshot()');
  await f.run('inspect("2", "Player", true)');
  f.elements.get('signalsTab').click();
  await f.run('jobs');
  const list = f.elements.get('signalRows');
  assert.match(list.textContent, /health_changed.*HUD.*refresh.*遅延/);
  f.elements.get('signalDirection').value = 'definitions';
  f.elements.get('signalDirection').onchange();
  assert.match(list.textContent, /new_health/);

  f.elements.get('signalDirection').value = 'both';
  f.elements.get('signalSearch').value = 'hud';
  f.elements.get('signalSearch').oninput();
  assert.equal(list.children.length, 1);
  list.children[0].children[1].children[1].click();
  await f.run('jobs');
  assert.equal(f.run('selected.id'), '3');
  assert.equal(f.run('history.at(-1).id'), '2');
  f.elements.get('signalSearch').value = '';
  f.elements.get('signalSearch').oninput();
  assert.match(list.textContent, /受信.*Player.*refresh/);
  assert.match(f.elements.get('signalStatus').textContent, /ブロック中/);

  f.server.nodes.pop();
  await f.run('updateSnapshot()');
  assert.equal(list.children.length, 0);
  assert.match(f.elements.get('signalStatus').textContent, /オブジェクトを選択/);
});

test('editing a patch invalidates the check and keeps the original expected value', async () => {
  const f = fixture(false, false, false, false, true);
  f.server.properties = [{name:'hp',type:'Int',value:42,editable:true}];
  await f.run('connected = true; currentSession = "s"; updateSnapshot()');
  await f.run('inspect("2", "Player", true)');
  f.elements.get('properties').children[0].click();
  f.elements.get('value').value = '7';
  f.elements.get('patchPick').click();
  await f.run('jobs');
  f.elements.get('patchTab').click();
  await f.run('jobs');
  f.elements.get('patchPreview').click();
  await f.run('jobs');
  assert.equal(f.elements.get('patchApply').disabled, false);

  const label = f.elements.get('patchRows').children[0].children[1].children[1];
  const input = label.children.at(-1);
  f.elements.get('languageSwitch').click();
  assert.equal(label.children[0].textContent, 'New value · Int');
  assert.equal(label.children.at(-1), input);
  f.elements.get('languageSwitch').click();
  input.value = '9';
  input.oninput();
  assert.equal(f.elements.get('patchApply').disabled, true);
  f.elements.get('patchPreview').click();
  await f.run('jobs');
  assert.equal(f.server.previewed.operations[0].after, '9');
  assert.equal(f.server.previewed.operations[0].before, '42');
  f.elements.get('patchApply').click();
  await f.run('jobs');
  assert.equal(f.server.patchUsedToken, 'preview-ticket');
  assert.match(f.elements.get('patchStatus').textContent, /1 件を適用/);
  assert.equal(f.elements.get('patchUndo').disabled, false);
  f.elements.get('patchUndo').click();
  await f.run('jobs');
  assert.match(f.elements.get('patchStatus').textContent, /1 件を復元/);
});

test('link recovery preserves the session and never replays an unacknowledged mutation', async () => {
  const f = fixture();
  const requested = [];
  f.server.hook = async request => requested.push({command:request.command,session:request.session});
  f.server.failedCommand = 'edit';
  f.server.connections = ['waiting', 'connected'];
  f.run('connected = true; currentSession = "session-A"; autoRefresh = false');
  await assert.rejects(f.run('api("edit", {id:"2",name:"hp",text:"7"})'), /操作結果不明/);
  assert.equal(f.run('connected'), false);
  assert.equal(f.run('currentSession'), 'session-A');
  await f.run('poll()');
  assert.equal(f.run('connected'), false);
  await f.run('poll()');
  assert.equal(f.run('connected'), true);
  assert.deepEqual(requested.map(request => request.command), ['edit','reconnect','reconnect','snapshot','state']);
  assert.ok(requested.every(request => request.session === 'session-A'));
  assert.match(f.elements.get('status').textContent, /復帰.*操作結果不明/);
});
