# Contributing to LuxOS

Thanks for helping. Bugs and ideas go to [GitHub issues](https://github.com/luxopes/LuxOS-Arch/issues)
or the Feedback app in LuxOS; code goes in as a pull request against `main`.

## How LuxOS is developed: AI-assisted, human-reviewed

LuxOS is built with heavy use of AI coding assistants. We say it openly because it is how the project
moves as fast as it does.

What that means in practice:

- **A person is responsible for every change.** The maintainer reads, builds and tries every change
  before it is released, and answers for its quality — no matter who or what wrote it.
- **Every change comes with tests**, and a test must fail without the change. "It compiles" is not a test.
- **Every change is used for real before a release:** in a VM or on hardware, by clicking through it,
  not only by automated tests.
- **Security-sensitive parts get a manual review line by line:** the compositor (`packages/luxcomp`,
  `packages/luxwm`), login and lock (PAM, `luxos-greetd`, `luxos-lock`), the app sandbox, `lux` and
  updates, Lux Guard, drivers and signing.
- **Releases go through `staging` first**, and only then to `stable`.
- **Every larger update passes the VM tests** (`.github/workflows/vm-test.yml`) before it goes to `stable`:
  a clean installation (UEFI, BIOS, encrypted disk, over another Linux), unplugging the USB drive of the live system, signing in, the touch screen and the update from the
  previous version, all in QEMU. The tests run with the packages of `staging`,
  and `scripts/promote-staging.sh` refuses to publish a release that did not pass them.
- **Commits name a human author.** Tools are tools; they are not co-authors.

## Rules for every change

These rules apply to everyone, the maintainer and AI assistants included. Existing code that does
not follow them yet will be rewritten later; new and changed code follows them now.

### Check everything related

A fix that breaks something else is worse than no fix. Before a change is committed:

- Run the code path you changed, not only the build. LSL and shell code can compile and still fail
  at run time (a missing function is found only when the line runs).
- Find everything that uses the changed code (callers, other programs, scripts, hooks, tests) and
  run their tests too: at least all test suites of the changed package and of every package that
  uses it.
- Add a test that fails without the change and passes with it. Run it against the old code once
  to prove it.
- Think about what happens around the change: login and logout, sleep, updates, first boot, X11
  and Wayland, live session.

### Commits

The history must be easy to read. One commit = one topic.

```
[FIX]: Short title

What changed and why, in a few sentences.

- [path/to/file]: what was changed
- [path/to/other-file]: what was changed
```

- Tags: `[FIX]` bug fix, `[ADD]` new feature, `[CHANGE]` changed behaviour, `[REMOVE]` removed
  feature, `[DOCS]` documentation only, `[TEST]` tests only.
- The title is **short**: at most 60 characters, no package versions, no lists.
- The description says what changed and why, in plain words. Package versions go here.
- Then one line per changed file: `- [file]: what was changed`, the file path from the repository root
  in square brackets.

Example:

```
[FIX]: Black screen after signing out

The sign-in screen crashed after a Wayland session ended because it called
glib.unlink, which does not exist in the greeter. greetd restarted it six
times and gave up. luxos-greetd 1.1.0-17.

- [packages/luxos-greetd/files/lsl/luxos-greeter.lsl]: lglib.unlink for the start marker
- [packages/luxos-greetd/tests/test_luxos_greeter_wl.py]: test for signing out after a started session
- [packages/luxos-greetd/PKGBUILD]: pkgrel 17
- [CHANGELOG.md]: entry for the fix
```

### Code style

Code must be readable by a person and easy to maintain for years.

- **Comments are in English.**
- Every file starts with a few lines that say briefly what the code does.
- Write the simplest code that works. No needless functions, no needless `return`, no clever
  one-liners.
- Functions are short and do one thing. Names say what things are (`graph`, `start`, not `g`, `a`).
- Comments explain *why*, not *what*.

These rules apply to **everything**: LSL, Python, C, shell, HTML, templates, CSS, configuration and
tests. They also apply to code inside strings, such as CSS in a program. "It works" or "AI can read
it" is not enough: a person must understand it at first sight.

- One statement, one CSS declaration and one selector per line. Nothing runs off the screen.
- Leave out what is not needed: no extra options, wrappers, attributes or fallbacks "just in case".
- Templates only loop and print. Links, names and conditions are prepared in the code that calls them.
- Give an element its own class instead of a long selector that depends on the page structure.

Readable:

```python
def find_path(graph, start, end, visited=None):
    if visited is None:
        visited = set()

    visited.add(start)

    if start == end:
        return [start]

    for neighbor in graph[start]:
        if neighbor not in visited:
            path = find_path(graph, neighbor, end, visited)

            if path is not None:
                return [start] + path

    return None
```

Not readable (not maintainable):

```python
def find_path(g, a, b, p=None):
    return [a] if a == b else next(([a]+c for v in g[a] if v != p and (c := find_path(g,v,b,a))), None)
```

The same in CSS. Readable:

```css
.app-launch img {
  width: min(54vw, 220px);
  height: auto;
}
```

Not readable:

```css
.app-launch img{width:min(54vw,220px);height:auto}.app-launch{display:grid;place-items:center}
```

And in a template. Readable:

```html
{% for product in group.products %}
<a class="product-card" href="{{ product.url }}">
  <img src="{{ product.photo }}" alt="">
  <h3>{{ product.name }}</h3>
</a>
{% endfor %}
```

Not readable:

```html
{% for key in group['items'] %}{% set product = products[key] %}
<a class="product-card" href="{{ product_url(key) }}"><img src="{{ url_for('static', path='products/' ~ key ~ '-480.webp') }}" {% if loop.index > 3 %}loading="lazy"{% endif %} alt=""><strong>{{ product.name if product.name else names[key] }}</strong></a>
{% endfor %}
```

## Pull requests from contributors

You are welcome to use AI tools too. The same rules apply to you:

1. You are responsible for what you submit. Understand your change and be able to explain it.
2. Keep it focused: one problem per pull request, no unrelated reformatting.
3. Add or update tests, and say what you tested and how (VM, hardware, which LuxOS version).
4. Follow [Rules for every change](#rules-for-every-change): check everything related, commit
   format and code style.
5. Never add telemetry, network calls, new dependencies or binaries without saying so in the
   description.
6. New desktop code is written in [LSL](https://lsl.lux-ai.cz); C only where LSL cannot do it.
   No new Python in the desktop.

Every pull request is reviewed and approved by the maintainer before it is merged. Changes to
security-sensitive parts (list above) need a closer review and may take longer.

## Reporting a security problem

Please do not open a public issue. Write to <info@lux-ai.cz> with the details; you will get an answer.
