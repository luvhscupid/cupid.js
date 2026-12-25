// Tests for src/hooks/doctor-pane.js with a stand-in for Claude Code's `$` and `on`.
//
// What this checks: the mod's own logic (which commands open the pane, the rows of each tab, the keys, which
// helper commands it runs) against the real Python helper in a throwaway project. What it can't check: how
// Claude Code draws the pane. The draw calls return plain objects here, flattened to text by a tiny renderer.
//
// Run: node tools/doctor_pane_test.mjs <project dir> <data dir>   (tools/selftest.py does, when node is there)
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const pluginRoot = join(here, '..', 'src')
const [project, data] = process.argv.slice(2)
assert.ok(project && data, 'usage: node tools/doctor_pane_test.mjs <project dir> <data dir>')

const source = readFileSync(join(pluginRoot, 'hooks', 'doctor-pane.js'), 'utf8')
const code = source.replace(/^\s*\/\/.*$/gm, '') // what runs, comments left out
for (const banned of ['prompt.submit', '--approved', "'trust'", "'install'", "'skip'", "'adapt'", 'fetch(',
  'http', 'command.run(']) {
  assert.ok(!code.includes(banned), `the pane's code must not contain ${banned}`)
}
assert.ok(code.includes("const CHANGEABLE = new Set(['auto_adapt', 'compress', 'handoff_format', 'write_less'])"))
assert.ok(!/^\s*import\b/m.test(code), 'no imports')
// It runs the helper in exactly two ways: read the doctor, set a plain setting.
assert.deepEqual(code.match(/helper\(\$, \[[^\]]*/g), ["helper($, ['state', 'doctor', '--json'", "helper($, ['state', 'settings', 'set', key, value, ...(source === 'project' ? ['--project'"])

const { register } = await import(pathToFileURL(join(pluginRoot, 'hooks', 'doctor-pane.js')))
const hooks = {}
register((name, a, b) => {
  const fn = typeof a === 'function' ? a : b
  hooks[name] = fn
  return { catch: (c) => { hooks[name + ':catch'] = c } }
})
assert.deepEqual(Object.keys(hooks).sort(), ['command.run', 'command.run:catch', 'ui.key', 'ui.render'])

const ran = []
let opened = null
let invalidated = 0
const $ = {
  process: {
    hookEnv: async () => ({ ...process.env, CLAUDE_PLUGIN_ROOT: pluginRoot, CLAUDE_PROJECT_DIR: project,
      CUPID_DATA_DIR: data }),
    run: async (argv, init) => {
      const at = argv.findIndex((x) => x.endsWith('cupid_cli.py'))
      if (at >= 0) ran.push(argv.slice(at + 1)) // the Python version probe isn't a helper command
      const r = spawnSync(argv[0], argv.slice(1), { cwd: init.cwd, env: init.env, encoding: 'utf8' })
      if (r.error) throw r.error
      return { exitCode: r.status, stdout: r.stdout, stderr: r.stderr }
    },
  },
  ui: {
    open: async (o) => { opened = o; return { isPlaced: true } },
    close: async () => {},
    invalidate: () => { invalidated += 1 },
    resolve: () => ({ Box: (p) => ({ type: 'Box', ...p }), Text: (p) => ({ type: 'Text', ...p }),
      Button: (p) => ({ type: 'Button', ...p }), Select: (p) => ({ type: 'Select', ...p }) }),
  },
}
const next = (e) => ({ ranSkill: e.command })
const settle = () => new Promise((r) => setTimeout(r, 50))
async function waitFor(cond) {
  for (let i = 0; i < 200 && !cond(); i++) await new Promise((r) => setTimeout(r, 50))
}

// Who opens the pane: only the user's own Enter, with nothing after the name.
const cmd = (kind, args = '') => hooks['command.run']($, { command: 'js:doctor', args, origin: { kind } }, next)
for (const kind of ['sdk', 'bridge', 'plugin', 'peer', 'scheduled-trigger', 'task-notification']) {
  assert.deepEqual(await cmd(kind), { ranSkill: 'js:doctor' }, `origin ${kind} runs the text skill`)
}
assert.deepEqual(await cmd('composer', 'install codanna'), { ranSkill: 'js:doctor' }, 'words after it: the skill')
assert.deepEqual(await hooks['command.run']($, { command: 'js:think', args: '', origin: { kind: 'composer' } }, next),
  { ranSkill: 'js:think' })
assert.equal(opened, null)
assert.deepEqual(await cmd('composer'), {})
assert.equal(opened.id, 'cupid-doctor')
assert.equal(opened.closeOnEscape, true)

// Drawing, flattened to text.
function text(node) {
  if (node == null) return ''
  if (typeof node === 'string') return node
  const kids = (node.children || []).map(text)
  if (node.type === 'Box' && node.flexDirection === 'column') return kids.join('\n')
  if (node.type === 'Box' && node.justifyContent === 'space-between') return kids.join('  ')
  if (node.type === 'Box') return kids.join(node.columnGap ? ' '.repeat(node.columnGap) : '')
  if (node.type === 'Button') return kids.length ? kids.join('') : `[${node.label}]`
  if (node.type === 'Select') return `[${node.value} v]`
  return kids.join('')
}
const render = async (columns = 90) => text(await hooks['ui.render']($, { component: 'Pane', requestId: 'cupid-doctor',
  props: { bodyColumns: columns } }, next))
const key = async (k) => { assert.deepEqual(hooks['ui.key']($, { key: k, component: 'Pane', requestId: 'cupid-doctor' }, () => 'passed'), {}) }

assert.match(await render(), /Reading the doctor/)
await waitFor(() => ran.some((a) => a.join(' ') === 'state doctor --json'))
await settle()
const shown = {}
for (let t = 0; t < 5; t++) {
  shown[t] = await render()
  await key('right')
}
assert.match(shown[0], /Health\s+Models\s+Tools\s+Folders\s+Settings/)
assert.match(shown[0], /First: /)
assert.match(shown[0], /MISSING\s+git commit permission/)
assert.match(shown[0], /hooks/)
assert.match(shown[1], /brain/)
assert.match(shown[1], /Lead uses the session's \/model/)
assert.match(shown[2], /codanna/)
assert.match(shown[2], /typed yes in the chat|yes in the chat/)
assert.match(shown[3], /this project/)
assert.match(shown[3], /trusted/)
assert.match(shown[4], /auto-adapt/)
assert.match(shown[4], /compress/)
assert.match(shown[4], /auto-update/)

// Enter on rows that need the user's yes runs nothing: Health, Tools, Folders.
for (const tab of ['1', '3', '4']) {
  await key(tab)
  for (let i = 0; i < 20; i++) { await key('return'); await key('down') }
}
await settle()
assert.deepEqual(ran.filter((a) => a[0] !== 'state' || a[1] !== 'doctor'), [], 'no change from Health, Tools, Folders')

// Models: Enter opens the picker, Esc leaves it, Enter on a choice saves it.
await key('2')
await key('down') // brain
await key('return')
assert.match(await render(), /Pick brain:/)
await key('escape')
assert.doesNotMatch(await render(), /Pick brain:/)
await key('return')
await key('down')
await key('return')
await waitFor(() => ran.some((a) => a[0] === 'state' && a[1] === 'settings'))
await settle()
const set = ran.find((a) => a[1] === 'settings')
assert.deepEqual(set.slice(0, 4), ['state', 'settings', 'set', 'models.brain'])
assert.ok(['haiku:low', 'haiku:medium'].includes(set[4]), set.join(' '))
assert.match(await render(), new RegExp('brain\\s+' + set[4]))

// Settings: Enter flips compress; sandbox only shows.
await key('5')
await key('down') // compress
const before = ran.length
await key('return')
await waitFor(() => ran.length > before + 1)
await settle()
assert.ok(ran.some((a) => a.join(' ') === 'state settings set compress off'), JSON.stringify(ran))
await key('down') // sandbox
const before2 = ran.length
await key('return')
await settle()
assert.equal(ran.length, before2, 'sandbox is shown, not changed')

// Esc with no picker open passes through, so closeOnEscape closes the pane.
assert.equal(hooks['ui.key']($, { key: 'escape', component: 'Pane', requestId: 'cupid-doctor' }, () => 'passed'), 'passed')

// Narrow terminals: every line fits.
await key('1')
const narrow = await render(44)
for (const line of narrow.split('\n\u2500')[0].split('\n')) assert.ok(line.length <= 44 + 2, `too wide at 44 columns: ${line}`)

// A failure in the hook falls back to the text skill.
assert.deepEqual(await hooks['command.run:catch']($, { command: 'js:doctor', args: '' }, next), { ranSkill: 'js:doctor' })

// ---------------------------------------------------------------- outside the terminal (0.5.2)
// No key reaches a pane in the desktop app, VS Code or the phone, so every action there must be a control.
const tree = async (surface = 'desktop') => hooks['ui.render']($, { component: 'Pane', requestId: 'cupid-doctor',
  surface, props: { bodyColumns: 90 } }, next)
function controls(node, out = []) {
  if (node && typeof node === 'object') {
    if (node.type === 'Button' || node.type === 'Select') out.push(node)
    for (const c of node.children || []) controls(c, out)
  }
  return out
}
const byKey = async (k) => controls(await tree()).find((c) => c.key === k)
const tabs = ['Health', 'Models', 'Tools', 'Folders', 'Settings']
assert.equal(controls(await tree('terminal')).length, 0, 'the terminal keeps its key-driven look')
const before3 = ran.length
for (let t = 0; t < tabs.length; t++) {
  await (await byKey('tab-' + tabs[t])).onPress({ surface: 'desktop' })
  const t2 = await tree()
  const cs = controls(t2)
  const keys = cs.map((c) => c.key)
  assert.equal(new Set(keys).size, keys.length, `${tabs[t]}: every control has its own key`)
  for (const name of tabs) assert.ok(keys.includes('tab-' + name), `${tabs[t]}: tab ${name} is a Button`)
  const rowButtons = keys.filter((k) => k.startsWith(`row-${t}-`))
  assert.ok(rowButtons.length > 0, `${tabs[t]}: rows are Buttons`)
  // a value that keys change in the terminal is a control here too: nothing exists only as ui.key
  const n = rowButtons.length
  for (let i = 0; i < n; i++) {
    await (await byKey(`row-${t}-${i}`)).onPress({ surface: 'desktop' })
    assert.match(text(await tree()), /\u276f/)
  }
  const changeable = cs.filter((c) => c.key.startsWith('set-'))
  if (t === 1) assert.deepEqual(changeable.map((c) => c.key), ['set-models.brain', 'set-models.work', 'set-models.test', 'set-models.digger'])
  if (t === 4) assert.deepEqual(changeable.map((c) => c.key).sort(), ['set-auto_adapt', 'set-compress', 'set-handoff_format', 'set-write_less'])
  if (t === 0 || t === 2 || t === 3) assert.equal(changeable.length, 0, `${tabs[t]} changes nothing`)
}
// Pressing every Button on Health, Tools and Folders runs no helper command.
for (const t of [0, 2, 3]) {
  await (await byKey('tab-' + tabs[t])).onPress({ surface: 'desktop' })
  for (const c of controls(await tree()).filter((c) => c.type === 'Button')) await c.onPress({ surface: 'desktop' })
}
await settle()
assert.equal(ran.length, before3, 'tabs and rows only show; Health, Tools and Folders change nothing')
// Models: the Select saves the picked model; Settings: the Button flips compress, the Select sets the format.
await (await byKey('tab-Models')).onPress({ surface: 'desktop' })
;(await byKey('set-models.work')).onSelect('sonnet:medium')
await waitFor(() => ran.some((a) => a.join(' ') === 'state settings set models.work sonnet:medium'))
await settle()
assert.equal((await byKey('set-models.work')).value, 'sonnet:medium')
await (await byKey('tab-Settings')).onPress({ surface: 'desktop' })
const flipFrom = (await byKey('set-compress')).label
await (await byKey('set-compress')).onPress({ surface: 'desktop' })
await waitFor(() => ran.some((a) => a.join(' ') === `state settings set compress ${flipFrom === 'on' ? 'off' : 'on'}`))
await settle()
;(await byKey('set-handoff_format')).onSelect('json')
await waitFor(() => ran.some((a) => a.join(' ') === 'state settings set handoff_format json'))
await settle()
await (await byKey('set-write_less')).onPress({ surface: 'desktop' }) // on by default: one press turns it off
await waitFor(() => ran.some((a) => a.join(' ') === 'state settings set write_less off'))
await settle()
// A saved model outside the list shows as itself, not as "auto".
{
  const r = spawnSync(...(process.platform === 'win32' ? ['python'] : ['python3']), [join(pluginRoot, 'lib', 'cupid_cli.py'),
    'state', 'settings', 'set', 'models.test', 'opus:low'], { cwd: project, env: { ...process.env, CUPID_DATA_DIR: data,
    CLAUDE_PROJECT_DIR: project }, encoding: 'utf8' })
  assert.equal(r.status, 0, r.stderr)
}
await (await byKey('tab-Models')).onPress({ surface: 'desktop' })
const reads = ran.filter((a) => a.join(' ') === 'state doctor --json').length
await hooks['command.run']($, { command: 'js:doctor', args: '', origin: { kind: 'composer' } }, next) // reopen: reads again
await waitFor(() => ran.filter((a) => a.join(' ') === 'state doctor --json').length > reads)
await settle()
await (await byKey('tab-Models')).onPress({ surface: 'desktop' })
const testSel = await byKey('set-models.test')
assert.equal(testSel.value, 'opus:low')
assert.ok(testSel.options.some((o) => o.value === 'opus:low'))
const allowed = /^state (doctor --json|settings set (models\.(brain|work|test|digger)|auto_adapt|compress|handoff_format|write_less) \S+( --project)?)$/
for (const a of ran) assert.match(a.join(' '), allowed, 'the pane runs only these helper commands')
const appText = text(await tree())
assert.doesNotMatch(appText, /[\u2191\u2193\u2190\u2192]|esc close/, 'no key hints where keys do nothing')
assert.match(appText, /Press a tab or a row/)

if (process.env.SHOW_PANE) {
  for (let t = 0; t < 5; t++) { await key(String(t + 1)); console.log((await render(Number(process.env.SHOW_PANE))) + '\n') }
  for (const t of tabs) { await (await byKey('tab-' + t)).onPress({}); console.log(text(await tree()) + '\n') }
}
console.log('doctor pane: ok')
