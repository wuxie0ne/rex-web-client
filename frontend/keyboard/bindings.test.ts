import { test } from "node:test";
import assert from "node:assert/strict";
import { allowed, conflict, defaults, groups, ids, label, restore, serialize, stroke } from "./bindings.ts";

function event(chord: string): Parameters<typeof stroke>[0] {
  const parts = chord.split("+");
  return {
    code: parts.at(-1)!, key: "k", isComposing: false, keyCode: 0,
    ctrlKey: parts.includes("Ctrl"), metaKey: parts.includes("Cmd"),
    shiftKey: parts.includes("Shift"), altKey: parts.includes("Alt"),
    getModifierState: () => false,
  };
}

test("every action has one settings row and only Quick switch is bound by default", () => {
  assert.deepEqual(Object.values(groups).flat().sort(), [...ids].sort());
  for (const mac of [true, false]) {
    const keys = defaults(mac);
    assert.deepEqual(ids.filter(id => keys[id]), ["switcher"]);
    assert.equal(label(keys.switcher), mac ? "⌃⌘K" : "Ctrl+Shift+.");
    assert.ok(allowed(keys.switcher, mac));
    assert.equal(stroke(event(keys.switcher), mac), keys.switcher);
  }
});

test("protect OS keys, Option text, shell keys, tree preview and clipboard", () => {
  for (const mac of [true, false]) {
    for (const chord of ["KeyK", "Ctrl+KeyC", "Cmd+KeyV", "Ctrl+Alt+KeyI", "Alt+ArrowLeft",
      "Ctrl+Shift+KeyV", "Cmd+Shift+KeyT", "Cmd+Shift+Digit4", "Alt+F4", "Alt+KeyP", "Ctrl+Cmd+KeyP",
      ...(mac ? ["Alt+KeyN", "Alt+Shift+KeyI", "Ctrl+Shift+KeyK"] : ["Cmd+Shift+KeyK", "Ctrl+Cmd+KeyI"])])
      assert.equal(allowed(chord, mac), false, chord);
    const valid = event(defaults(mac).switcher);
    for (const patch of [{isComposing: true}, {keyCode: 229}, {key: "Dead"}, {getModifierState: () => true}])
      assert.equal(stroke({...valid, ...patch}, mac), "");
  }
});

test("custom keys and explicit disable survive reload without freezing other defaults", () => {
  for (const mac of [true, false]) {
    const keys = defaults(mac);
    keys.switcher = "";
    keys.paths = mac ? "Ctrl+Cmd+KeyJ" : "Alt+KeyJ";
    const config = { keys, passthrough: true };
    const raw = serialize(config, mac);
    assert.deepEqual(JSON.parse(raw).keys, { switcher: null, paths: keys.paths });
    assert.deepEqual(restore(raw, mac), config);
    assert.equal(conflict(keys, "palette", keys.paths), "paths");
    assert.equal(conflict(keys, "paths", keys.paths), undefined);
    assert.equal(conflict(keys, "palette", ""), undefined);
  }
});

test("reject malformed entries independently and keep custom keys over new defaults", () => {
  const key = defaults(false).switcher;
  const keys = { paths: key, palette: "Ctrl+KeyC", back: 123, inbox: "Alt+KeyI", zoom: "Alt+KeyI" };
  const restored = restore(JSON.stringify({keys, passthrough: true}), false);
  assert.deepEqual(restored, {
    keys: {...defaults(false), switcher: "", paths: key, inbox: "Alt+KeyI"},
    passthrough: true,
  });
  assert.deepEqual(restore("{", false), restore(null, false));
});
