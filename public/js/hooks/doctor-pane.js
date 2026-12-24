// Cupid.js /js:doctor as a pane, like Claude Code's /config: five tabs, one row per item, the selected row's long
// text in one place at the bottom. A Claude Code mod (plugin hooks module), standard JavaScript, no imports, no
// network. It reads `cupid state doctor --json` and changes only the settings below, through the same
// `cupid state settings set` command the skill uses. In the terminal it is driven by keys (ui.key); in the desktop
// app, VS Code and the phone, by Buttons and Selects (0.5.2), since no key reaches a pane there.
//
// What the pane can never do: approve. Trusting a folder, moving the home, installing a tool and skipping a step
// need the user's own typed yes in the chat (the helper checks it against the record of their messages). The pane
// only explains those steps: it has no row, key or button that runs them, and it never submits a prompt.
//
// The pane opens only for the user's own Enter at the terminal (origin composer) with no arguments. Anything else
// (claude -p, the bridge, another plugin, a scheduled run, /js:doctor with words after it) runs the skill, which
// prints the plain-text doctor.

const PANE = 'cupid-doctor'
const TABS = ['Health', 'Models', 'Tools', 'Folders', 'Settings']
const MODEL_CHOICES = ['auto', 'haiku:low', 'haiku:medium', 'haiku:high', 'sonnet:low', 'sonnet:medium',
  'sonnet:high', 'opus:medium', 'opus:high', 'opus:xhigh', 'inherit']
// Settings the pane changes: none of them is an approval or loosens a guard. Sandbox, check env and other agents
// are shown, not changed here (turning them needs more than a key press: Claude Code's sandbox settings, or names).
const CHANGEABLE = new Set(['auto_adapt', 'compress', 'handoff_format', 'write_less'])
const MARK = {
  ok: ['OK', 'success'], installed: ['OK', 'success'], missing: ['MISSING', 'warning'],
  broken: ['BROKEN', 'error'], 'not seen yet': ['NOT SEEN', 'inactive'], gone: ['GONE', 'error'],
  'changed since approved': ['CHANGED', 'warning'],
}
const GOOD = new Set(['ok', 'installed'])
const YES_IN_CHAT = 'This step needs your own typed yes in the chat, so the pane only explains it. '

let view = { tab: 0, sel: 0, data: null, error: '', busy: '', pick: null }
let python = null // the argv prefix that runs Python 3.9+, found once

// ---------------------------------------------------------------- the helper

async function findPython($, env) {
  if (python) return python
  for (const argv of [['python3'], ['python'], ['py', '-3']]) {
    try {
      const r = await $.process.run([...argv, '-c', 'import sys; print(sys.version_info >= (3, 9))'],
        { env, timeoutMs: 15000 })
      if (r.exitCode === 0 && r.stdout.trim() === 'True') return (python = argv)
    } catch (_) { /* not installed: try the next name */ }
  }
  throw new Error('Cupid.js needs Python 3.9 or newer on PATH')
}

async function helper($, args) {
  const env = await $.process.hookEnv()
  const lib = env.CLAUDE_PLUGIN_ROOT + '/lib/cupid_cli.py'
  const py = await findPython($, env)
  const r = await $.process.run([...py, lib, ...args],
    { cwd: env.CLAUDE_PROJECT_DIR || undefined, env, timeoutMs: 120000 })
  if (r.exitCode !== 0) throw new Error((r.stderr || r.stdout || `exit ${r.exitCode}`).trim().split('\n').pop())
  return r.stdout
}

async function load($) {
  try {
    view.data = JSON.parse(await helper($, ['state', 'doctor', '--json']))
    view.error = ''
  } catch (err) {
    view.error = String(err && err.message || err)
  }
  view.busy = ''
  $.ui.invalidate('ui.render')
}

async function save($, key, value, source) {
  view.busy = `saving ${key}...`
  $.ui.invalidate('ui.render')
  try {
    // Save where the value comes from: a project's own value wins over the global one, so change that one.
    await helper($, ['state', 'settings', 'set', key, value, ...(source === 'project' ? ['--project'] : [])])
  } catch (err) {
    view.error = String(err && err.message || err)
  }
  await load($)
}

// ---------------------------------------------------------------- rows per tab

// A fix written for Lead that needs the user's yes (it starts "on the user's yes:"): the pane only explains it.
const needsYes = (fix) => fix.startsWith("on the user's yes")
const priority = (r) => GOOD.has(r.status) ? 4 : r.status === 'broken' ? 0 : r.name === 'trusted folder' ? 1
  : r.status === 'not seen yet' ? 3 : 2

function rows(d, tab) {
  if (!d) return { top: 'Reading the doctor...', rows: [] }
  if (tab === 0) {
    const h = [...d.health].sort((a, b) => priority(a) - priority(b))
    const first = h.find((r) => !GOOD.has(r.status) && r.status !== 'not seen yet' && r.fix)
    return {
      top: first ? `First: ${first.step || first.name}` : 'Ready: /js:think to plan something, /js:exec for a quick fix',
      rows: h.map((r) => ({
        status: r.status, name: r.name, value: r.value ?? r.detail,
        detail: [r.detail, r.fix && (needsYes(r.fix) ? YES_IN_CHAT + `Ask me in the chat to ${r.step}.` : `Fix: ${r.fix}`)]
          .filter(Boolean).join('\n'),
      })),
    }
  }
  if (tab === 1) {
    const out = [{ name: 'lead', value: "session's model",
      detail: "Lead is the session's model, your own trusted assistant watching the roles: change it with /model. A free or weak one still works; it just spots less." }]
    for (const [role, m] of Object.entries(d.models.roles)) {
      const shown = m.auto ? `auto (${m.model}${m.effort ? ':' + m.effort : ''})` : `${m.model}${m.effort ? ':' + m.effort : ''}`
      const per = m.by_command ? ' With auto: ' + Object.entries(m.by_command).map(([k, v]) => `${k} ${v}`).join(', ') + '.' : ''
      out.push({
        name: role, value: shown, source: m.source, choices: MODEL_CHOICES, key: `models.${role}`,
        current: m.auto ? 'auto' : `${m.model}${m.effort ? ':' + m.effort : ''}`,
        detail: `Saved: ${m.source}.${per} Enter picks another model.`,
      })
    }
    return { top: "Enter changes a role's model. Lead uses the session's /model.", rows: out }
  }
  if (tab === 2) {
    const out = d.tools.map((t) => ({
      status: t.status, name: t.name, value: t.status === 'installed' ? (t.version || 'installed') : 'not installed',
      detail: [t.what, t.install && `Command: ${t.install}`, t.status === 'missing' && !t.install && t.guide,
        t.status === 'missing' && (t.install ? YES_IN_CHAT + `Ask me in the chat: install ${t.name}.` : '')].filter(Boolean).join('\n'),
    }))
    for (const s of d.skills) out.push({ status: s.status, name: s.name, value: 'skill', detail: `${s.what}\nFor: ${s.roles.join(', ')}` })
    if (!d.skills.length) out.push({ name: 'skills', value: 'none', detail: 'Add one with /js:install <its source>.' })
    return { top: 'Installing runs a command on your computer, so it waits for your yes in the chat.', rows: out }
  }
  if (tab === 3) {
    const here = d.health.find((r) => r.name === 'trusted folder') || {}
    const out = [{ name: 'this project', value: d.project, status: here.status,
      detail: [here.detail, here.fix && (needsYes(here.fix) ? YES_IN_CHAT + 'Ask me in the chat to trust it.'
        : `Fix: ${here.fix}`)].filter(Boolean).join('\n') }]
    for (const t of d.trusted) out.push({ name: 'trusted', value: t, detail: 'Cupid.js runs only in trusted folders and the folders inside them.' })
    if (!d.trusted.length) out.push({ name: 'trusted', value: 'none yet', detail: 'Cupid.js runs only in trusted folders.' })
    out.push({ name: 'home', value: d.home, detail: YES_IN_CHAT + 'Moving the home moves the seal and the record of your messages with it. Ask me in the chat to move it.' })
    out.push({ name: 'workspace', value: d.workspace || 'not set', detail: 'Where new projects go. Ask me in the chat to set it.' })
    return { top: 'Trusting a folder and moving the home need your typed yes in the chat.', rows: out }
  }
  const out = (d.settings || []).map((s) => ({
    name: s.name, value: s.value, source: s.source, key: s.key,
    choices: CHANGEABLE.has(s.key) ? s.choices : null, current: s.value,
    detail: !s.key ? [`${s.what}.`, s.fix].filter(Boolean).join('\n') // read from Claude Code, never written
      : `${s.what}. Saved: ${s.source}.` + (CHANGEABLE.has(s.key) ? ' Enter changes it.'
        : ' Shown here; ask me in the chat to change it.'),
  }))
  return { top: 'Enter changes a setting. It saves where the current value comes from.', rows: out }
}

// ---------------------------------------------------------------- keys

function act($) {
  const list = rows(view.data, view.tab).rows
  const r = list[view.sel]
  if (!r || !r.choices || view.busy) return
  if (r.choices.length === 2) { // a toggle: on <-> off
    save($, r.key, r.current === r.choices[0] ? r.choices[1] : r.choices[0], r.source)
    return
  }
  view.pick = { key: r.key, source: r.source, choices: r.choices, at: Math.max(0, r.choices.indexOf(r.current)) }
}

function onKey($, key, shift = false) {
  const redraw = () => $.ui.invalidate('ui.render')
  if (view.pick) {
    const p = view.pick
    if (key === 'up') p.at = (p.at + p.choices.length - 1) % p.choices.length
    else if (key === 'down') p.at = (p.at + 1) % p.choices.length
    else if (key === 'return') { view.pick = null; save($, p.key, p.choices[p.at], p.source); return true }
    else if (key === 'escape' || key === 'left' || key === 'right') view.pick = null
    else return false
    redraw()
    return true
  }
  const n = rows(view.data, view.tab).rows.length
  if (key === 'left' || key === 'right' || key === 'tab') {
    view.tab = (view.tab + (key === 'left' || shift ? TABS.length - 1 : 1)) % TABS.length
    view.sel = 0
  } else if (/^[1-5]$/.test(key)) {
    view.tab = Number(key) - 1
    view.sel = 0
  } else if (key === 'up') view.sel = n ? (view.sel + n - 1) % n : 0
  else if (key === 'down') view.sel = n ? (view.sel + 1) % n : 0
  else if (key === 'return') act($)
  else return false
  redraw()
  return true
}

// ---------------------------------------------------------------- drawing

function cut(text, width, end = false) {
  text = String(text ?? '')
  if (text.length <= width) return text
  if (end) return text.slice(0, Math.max(1, width - 1)) + '\u2026'
  const keep = Math.max(1, width - 3)
  return text.slice(0, keep - Math.floor(keep / 2)) + '...' + text.slice(text.length - Math.floor(keep / 2))
}

function draw(el, columns) {
  const { Box, Text } = el
  const narrow = columns < 60
  const { top, rows: list } = rows(view.data, view.tab)
  if (view.sel >= list.length) view.sel = Math.max(0, list.length - 1)
  const tabs = Box({
    flexDirection: 'row', columnGap: 2,
    children: TABS.map((t, i) => Text({ bold: i === view.tab, inverse: i === view.tab, dimColor: i !== view.tab,
      children: [i === view.tab ? ` ${t} ` : t] })),
  })
  const markW = 9 // the status word always shows: color is never the only sign
  const nameW = narrow ? 17 : 22
  const valueW = Math.max(8, columns - 2 - markW - nameW - 2)
  const line = (r, i) => {
    const on = i === view.sel
    const [word, color] = MARK[r.status] || ['', undefined]
    return Box({
      flexDirection: 'row', justifyContent: 'space-between',
      children: [
        Box({ flexDirection: 'row', children: [
          Text({ color: on ? 'suggestion' : undefined, children: [on ? '\u276f ' : '  '] }),
          Text({ color, bold: true, children: [word.padEnd(markW)] }),
          Text({ bold: on, color: on ? 'suggestion' : undefined, children: [cut(r.name, nameW - 1, true).padEnd(nameW)] }),
        ] }),
        Text({ bold: on, dimColor: !on, children: [cut(r.value, valueW, !/[\\/]/.test(String(r.value)))] }),
      ],
    })
  }
  let body
  if (view.pick) {
    const p = view.pick
    body = [Text({ bold: true, children: [`Pick ${p.key.replace('models.', '')}:`] }),
      ...p.choices.map((c, i) => Text({ bold: i === p.at, color: i === p.at ? 'suggestion' : undefined,
        children: [(i === p.at ? '\u276f ' : '  ') + c] }))]
  } else {
    body = list.map(line)
  }
  const sel = list[view.sel]
  const detail = view.pick ? 'Enter saves it, Esc goes back.' : (sel ? sel.detail || '' : '')
  const hint = view.pick ? '\u2191\u2193 pick \u00b7 enter save \u00b7 esc back'
    : `\u2191\u2193 move \u00b7 \u2190\u2192 or tab: tabs${sel && sel.choices ? ' \u00b7 enter change' : ''} \u00b7 esc close`
  return Box({
    flexDirection: 'column',
    children: [
      tabs,
      Text({ children: [' '] }),
      Text({ color: view.error ? 'error' : undefined, bold: !view.error,
        children: [view.busy || (view.error ? 'Error: ' + view.error : top)] }),
      Text({ children: [' '] }),
      ...body,
      Text({ dimColor: true, children: ['\u2500'.repeat(Math.max(1, Math.min(columns - 2, 60)))] }),
      ...detail.split('\n').map((t, i) => Text({ children: [t || ' '] })),
      Text({ children: [' '] }),
      Text({ dimColor: true, children: [hint] }),
    ],
  })
}

// Outside the terminal (the desktop app, VS Code, the phone) no key reaches the pane (`ui.key` is terminal-only), so
// every action there is a control: a Button per tab and per row (pressing a row shows its details), a Button for an
// on/off setting and a Select for a model or the handoff format. They reach the same save() as the terminal's keys,
// for the same settings, and nothing else.
function drawApp(el, $) {
  const { Box, Text, Button, Select } = el
  const redraw = () => $.ui.invalidate('ui.render')
  const { top, rows: list } = rows(view.data, view.tab)
  if (view.sel >= list.length) view.sel = Math.max(0, list.length - 1)
  const tabs = Box({
    flexDirection: 'row', columnGap: 2,
    children: TABS.map((t, i) => Button({ key: 'tab-' + t, label: t, plain: true, dimColor: i !== view.tab,
      onPress: () => { view.tab = i; view.sel = 0; view.pick = null; redraw() } })),
  })
  const line = (r, i) => {
    const on = i === view.sel
    const [word, color] = MARK[r.status] || ['', undefined]
    const pick = Button({
      key: `row-${view.tab}-${i}`, label: `${word ? word + ' ' : ''}${r.name}`, plain: true,
      children: [
        Text({ color: on ? 'suggestion' : undefined, children: [on ? '\u276f ' : '  '] }),
        ...(word ? [Text({ color, bold: true, children: [word.padEnd(9)] })] : []),
        Text({ bold: on, color: on ? 'suggestion' : undefined, children: [r.name] }),
      ],
      onPress: () => { view.sel = i; redraw() },
    })
    let value = Text({ bold: on, dimColor: !on, children: [String(r.value ?? '')] })
    if (r.choices && r.choices.length === 2) {
      value = Button({ key: `set-${r.key}`, label: String(r.current), dimColor: !!view.busy,
        onPress: () => { if (!view.busy) save($, r.key, r.current === r.choices[0] ? r.choices[1] : r.choices[0], r.source) } })
    } else if (r.choices) {
      // a saved value outside the list (opus:low, a full model id) shows as itself, never as the first choice
      const opts = r.choices.includes(r.current) ? r.choices : [String(r.current), ...r.choices]
      value = Select({ key: `set-${r.key}`, value: String(r.current),
        options: opts.map((c) => ({ value: c, label: c })),
        onSelect: (v) => { if (!view.busy && v !== r.current) save($, r.key, v, r.source) } })
    }
    return Box({ flexDirection: 'row', justifyContent: 'space-between', children: [pick, value] })
  }
  const sel = list[view.sel]
  const changes = list.some((r) => r.choices)
  const hint = 'Press a tab or a row to see its details' + (changes ? '; change a value with its button or list.' : '.')
  return Box({
    flexDirection: 'column',
    children: [
      tabs,
      Text({ children: [' '] }),
      Text({ color: view.error ? 'error' : undefined, bold: !view.error,
        children: [view.busy || (view.error ? 'Error: ' + view.error : top)] }),
      Text({ children: [' '] }),
      ...list.map(line),
      Text({ dimColor: true, children: ['\u2500'.repeat(40)] }),
      ...(sel ? sel.detail || '' : '').split('\n').map((t) => Text({ children: [t || ' '] })),
      Text({ children: [' '] }),
      Text({ dimColor: true, children: [hint] }),
    ],
  })
}

// ---------------------------------------------------------------- hooks

export function register(on) {
  on('command.run', async ($, e, next) => {
    if (e.command !== 'js:doctor') return next(e)
    // Only the user's own Enter at the terminal, with nothing after the name, opens the pane.
    if (!e.origin || e.origin.kind !== 'composer' || (e.args || '').trim()) return next(e)
    const opened = await $.ui.open({ id: PANE, title: 'Cupid.js doctor', focus: true, closeOnEscape: true })
    if (!opened || !opened.isPlaced) { // nothing draws panes here: the plain-text doctor instead
      await $.ui.close({ id: PANE })
      return next(e)
    }
    view = { tab: 0, sel: 0, data: null, error: '', busy: '', pick: null }
    load($)
    return {}
  }).catch(($, e, next) => next(e)) // anything goes wrong: the skill's plain-text doctor runs as before

  on('ui.render', { component: 'Pane' }, async ($, e, next) => {
    if (e.requestId !== PANE) return next(e)
    const el = $.ui.resolve(e)
    // The terminal keeps its keys (ui.key) and its look; every other surface gets controls it can press.
    if (e.surface && e.surface !== 'terminal') return drawApp(el, $)
    return draw(el, (e.props && e.props.bodyColumns) || 80)
  })

  on('ui.key', { component: 'Pane', requestId: PANE }, ($, e, next) => {
    // Esc in the picker goes back; anywhere else it falls through and closes the pane (closeOnEscape).
    if (e.ctrl || e.meta) return next(e)
    return onKey($, e.key, !!e.shift) ? {} : next(e)
  })
}
