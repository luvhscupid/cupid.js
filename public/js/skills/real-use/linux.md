# real use on Linux (bash, run by Test's script in accept/)

Needs a desktop session (`$DISPLAY` or `$WAYLAND_DISPLAY`) and `xdotool` on X11 (`ydotool` on Wayland). If neither is there, the check prints why and exits 1: say so in the verdict, never PASS without it.

```bash
set -u
start="$PWD/win-picker.sh"                      # the spec's start: file, as the user double-clicks it
setsid "$start" >/tmp/app.out 2>&1 & pid=$!
cleanup() { pkill -TERM -P "$pid" 2>/dev/null; kill -TERM "$pid" 2>/dev/null; }
trap cleanup EXIT
for i in $(seq 100); do grep -q 'running' /tmp/app.out && break; sleep 0.1; done   # its own "running" sign
grep -q 'running' /tmp/app.out || { echo "not ready after 10 s"; exit 1; }
xdotool key --clearmodifiers ctrl+alt+p          # a real key press through the X server
for i in $(seq 30); do
  win=$(xdotool search --onlyvisible --pid "$pid" 2>/dev/null | head -1)
  [ -n "$win" ] && [ "$(xdotool getactivewindow)" = "$win" ] && { echo "window $win visible and in front"; exit 0; }
  sleep 0.1
done
echo "no visible window in front within 3 s"; exit 1
```

- A `.desktop` start: run its `Exec=` line the same way (`gtk-launch` needs it installed in `~/.local/share/applications`).
- Pick with `xdotool key Down`, read the selection back, open only a harmless program.
