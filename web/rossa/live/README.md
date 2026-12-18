# Live 3D documents

A `.blend` open in ROSSA is one live document on the environment, shared by every person's panel and every
agent (docs/internals/18_live-editors.md in rossaai/rossa). This folder is its core, the host's side, and its
page's side. The release ships it as `core/`.

## How it works

Since Blender 5 every address in a file is a hash of its datablock's name (`addressOf` in `blend.mjs` is the same
hash), so one content is the same bytes in any instance of one build. The document is therefore the file's
datablocks as bytes, held by the host outside Blender:

- After an undo step (or a script, in the core), a Blender writes its state; `Follower` finds the datablocks that
  changed and puts them in a canonical form (what is selected and active, the mode, the outliner's order and
  addresses that move from save to save are cleared).
- The host orders whole changes (`orderChange`): a datablock both changed is merged by member, its lists
  (modifiers, constraints, nodes, links, vertex groups, custom properties, what a collection or view layer holds)
  item by item, its material slots by slot. When the earlier change to a scene or collection only added or removed
  what it holds, its lists are merged by what each member points at, and the rest is the later change's
  (`mergeMembers`). That gives the same bytes in a ninth of the time for 10,000 objects. Two things made under one
  name get two names. A deleted datablock wins over an edit of it. When two people change how many points one mesh
  has, the later shape is kept whole and its maker is told.
- Others take a change in by reading those datablocks from a small library file (`writeLibrary`); whatever they
  point at that did not change is a stand-in pointed back at the real one. A scene or collection that only holds
  other things links and unlinks them, which keeps the person's mode, selection and windows.

Each participant has one change on the way at a time (`replica.mjs`). A participant that comes back resumes from
the host's log, or gets the document again and sends what was not confirmed with the bytes it was made on. What
does not fit after the file changed on disk is kept as `<name> (offline copy).web.blend`.

## Viewers

Someone who only watches (a phone, or a person who has not started editing) does not need Blender. A hello with
`view: true` takes a seat that gets no datablocks: the core's Blender works out the evaluated scene (modifiers,
geometry nodes, instances) and the core sends each shape once, named by a hash of its triangles, then for each change
only the objects whose matrix, colours or shape changed (`view` messages). Blender's own depsgraph says which shapes
changed, so a move costs a few hundred bytes. `view.mjs` draws it with WebGL 2. While anyone watches, the core's
Blender stays.

## Characters and add-ons

`core.py` hands `character.*`, `groom.*`, `wardrobe.*`, `performance.*` and `qc.*` to `rossa_character.command(op, params)`,
as it hands `solid.*` to `rossa_solid`. The module is the add-on `scripts/addons_core/rossa_character/`, and its work is
all in `engine.py`. A module of that name that the host adds (`python` in `initSync`) comes first and replaces it whole.
Every command still has to be in the host's `commands`. An object that carries the custom property `rossa_character` is a
character: `document.inspect` then gives its rigs, shape keys and actions.

`addon.list`, `addon.enable` and `addon.disable` (`rossa_addons.py`) are the only way an add-on of the project starts.
Opening a document runs no Python in it or beside it. `addon.enable {"path"}` takes a `.py` file or a folder inside `/work`,
with links followed, whose name is no module of the editor, of Blender or of Python. It is not a sandbox: an enabled
add-on can do what `python.run` can, so a host that lists these commands asks the person before `addon.enable` with a
`path`. An add-on is enabled in the core's Blender only, not in people's panels, and only until that Blender is let go
after a few idle minutes.

## Files

| | |
|---|---|
| `blend.mjs` | The file format: reading, canonical form, deltas, merging, writing a file or a library. No Blender, no Node. |
| `wire.mjs`, `replica.mjs` | Messages, and one participant's copy of the document. |
| `core.js` | The host's core (`LiveCore`). People's changes are ordered here without Blender; Blender (`engine.mjs`, `core.py`) is where agents' Python runs, and it goes after a few minutes nobody used it. |
| `panel.mjs`, `page.mjs`, `panel.py` | The page's side: writes after each undo step, holds others' changes while a tool runs or a button is held (in edit mode only for the edited object), shows others' selection and pointer. |
| `live.py`, `side.mjs` | What both Blenders run: writing, taking in, and how JavaScript asks Python. |
| `rossa_addons.py` | `addon.list`, `addon.enable` and `addon.disable` in the core's Blender. |
| `view.mjs` | A viewer without Blender: shapes and matrices from the core, drawn with WebGL 2. |
| `testpanel.mjs` | A participant without Blender for ROSSA's stress and chaos harnesses. |
| `stamp.mjs` | Run when the release is built: `dna.bin` and `build.json`, which a panel of another build is refused by. |

## Building

`scripts/link_blender_core.sh` links the core for Node from the browser build's objects, without wink and with
four threads, and puts this folder beside it (`make blender-release-gl` runs it after the browser link).

## Testing

With a release folder `R` that has `core/` and `assets.tar`:

```sh
node test/pair.mjs   R/core file.blend 30 1   # a core and a person's Blender edit at random and at once
node test/cases.mjs  R/core file.blend        # what must come out of each pair of simultaneous edits
node test/bytes.mjs  R/core file.blend        # the test client's edits, read back by Blender
node test/view.mjs   R/core file.blend 10     # what a viewer gets, and how soon, for an agent's and a person's edits
node test/character.mjs R/core file.blend     # where characters' commands go, which add-ons may load, and that opening runs nothing
node test/subdivide.mjs R/core                # that the build has OpenSubdiv: without it subdivision does nothing and nothing fails
node test/members.mjs R/core                  # what a scene or collection holds after two people change it at once, and how long
```

## Limits

- Undo is one shared history, as it was before.
- A file with more than 150,000 blocks opens the usual way: Blender writes one per weighted vertex, so a rigged
  character takes about a second a change until writing and reading only what changed is done in Blender itself.
- Linked libraries and library overrides are not tried.
- Each open file's core holds about 0.5 GB for a small scene and 2 GB for a 100 MB one.
