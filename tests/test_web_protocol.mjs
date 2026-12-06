// Runs the protocol block of web/know-your-blue-tool.html against the vectors shared with Python.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8").replaceAll("\r\n", "\n");

const html = read("../web/know-your-blue-tool.html");
const block = (name) => html.split(`// BEGIN ${name}\n`)[1].split(`// END ${name}`)[0];
const GCY = new Function(`${block("protocol")}; return GCY;`)();
const STP = new Function(`${block("stp")}; return STP;`)();
const MODELS = new Function(`${block("models")}; return MODELS;`)();
const vectors = JSON.parse(read("./vectors.json"));

const hex = (bytes) => [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join(" ");
const bytes = (text) => Uint8Array.from(text.split(" ").filter(Boolean), (part) => parseInt(part, 16));

// The page uses camelCase keys, the vectors use the snake_case of Python.
function snakeCase(value) {
  if (Array.isArray(value)) return value.map(snakeCase);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value).map(([key, item]) =>
    [key.replace(/[A-Z]/g, (letter) => `_${letter.toLowerCase()}`), snakeCase(item)]));
}

test("read frames", () => {
  for (const { command, frame } of vectors.read_frames) {
    const { service, objectId } = GCY.COMMANDS[command];
    assert.equal(hex(GCY.buildReadFrame(service, objectId)), frame, command);
  }
});

test("write frames", () => {
  for (const { command, value, slot, frame } of vectors.write_frames) {
    assert.equal(hex(GCY.buildWriteFrame(command, value, slot)), frame, command);
  }
});

test("invalid writes are rejected", () => {
  for (const { command, value, slot } of vectors.invalid_writes) {
    assert.throws(() => GCY.buildWriteFrame(command, value, slot), `${command} ${JSON.stringify(value)}`);
  }
});

test("decoding", () => {
  for (const { command, payload, value } of vectors.decode) {
    assert.deepEqual(snakeCase(GCY.decodeValue(command, bytes(payload))), value, `${command} ${payload}`);
  }
});

test("short payloads are rejected", () => {
  for (const { command, payload } of vectors.short_payloads) {
    assert.throws(() => GCY.decodeValue(command, bytes(payload)), `${command} ${payload}`);
  }
});

test("catalogue matches the Python package", () => {
  assert.deepEqual(MODELS, JSON.parse(read("../src/know_your_blue_tool/data/models.json")));
  assert.equal(GCY.findModel(MODELS, "7136227062")?.category, "charger");
  assert.equal(GCY.findModel(MODELS, ""), null);
});

test("all page scripts parse", () => {
  const scripts = [...html.matchAll(/<script>\n(.*?)<\/script>/gs)];
  assert.equal(scripts.length, 4);
  for (const [, source] of scripts) new Function(source);
});

const TRANSLATIONS = new Function(`${block("translations")}; return TRANSLATIONS;`)();
const placeholders = (value) => (value.match(/\{\w+\}/g) ?? []).sort();

test("every language is complete", () => {
  const english = TRANSLATIONS.en;
  for (const [language, entries] of Object.entries(TRANSLATIONS)) {
    assert.deepEqual(Object.keys(entries).sort(), Object.keys(english).sort(), language);
    for (const [key, value] of Object.entries(entries)) {
      assert.ok(value.trim(), `${language} ${key} is empty`);
      assert.deepEqual(placeholders(value), placeholders(english[key]), `${language} ${key}`);
    }
    assert.ok(html.includes(`<option value="${language}">`), `${language} cannot be selected`);
  }
});

test("every used translation key exists", () => {
  const patterns = [
    /data-i18n="([\w.]+)"/g,
    /\b(?:t|message|LocalizedError|TimeoutError)\("([\w.]+)"/g,
    /\btranslated\("\w+", "([\w.]+)"/g,
    /\brow\(\w+, "([\w.]+)"/g,
    /addPanel\("([\w.]+)"/g,
  ];
  const used = patterns.flatMap((pattern) => [...html.matchAll(pattern)].map((match) => match[1]));
  // Keys assembled at run time from identifiers of the protocol.
  used.push(
    ...Object.values(GCY.CHARGING_MODES).map((name) => `mode.${name}`),
    ...GCY.SLOT_STATES.map((name) => `state.${name}`),
    ...[...GCY.SLOT_ERRORS, ...GCY.TOOL_STATUS].map((name) => `flag.${name}`),
  );
  const events = [STP.POWERTRAIN_EVENTS, STP.BATTERY_EVENTS, STP.MCU_EVENTS]
    .flatMap((names) => Object.values(names)).filter((name) => name !== "ok");
  used.push(...events.map((name) => `event.${name}`),
    ...["powertrain", "battery", "mcu"].map((name) => `source.${name}`),
    ...["battery_level", "status", "speed_level_count", "speed_rpm"].map((name) => `reading.${name}`),
    ...[...html.split("const STATISTICS = [")[1].split("\n];")[0].matchAll(/"(reading\.\w+)"/g)]
      .map((match) => match[1]));
  // Labels of rejected writes.
  used.push(...Object.keys(STP.VALUES).filter((name) => STP.VALUES[name].encode)
    .map((name) => `setting.${name}`));
  const table = (name) => html.split(`const ${name} = {`)[1].split("\n};")[0];
  used.push(
    ...[...table("SETTINGS").matchAll(/^ {2}(\w+):/gm)].map((match) => `setting.${match[1]}`),
    ...[...table("READINGS").matchAll(/\["(\w+)",/g)].map((match) => `reading.${match[1]}`),
  );
  assert.ok(used.length > 100);
  assert.deepEqual([...new Set(used)].filter((key) => !(key in TRANSLATIONS.en)), []);
});

test("STP frames", () => {
  for (const { id, access, type, payload, frame } of vectors.stp.build) {
    assert.equal(hex(STP.buildFrame(id, access, type, bytes(payload))), frame);
  }
  assert.equal(hex(STP.greetingReply()), "24 11 02 ac 30 02");
  for (const frame of ["24 11", "24 11 05 a8 30 0a", "64 11 02 00 a8 30 0a"]) {
    assert.throws(() => STP.parseFrame(bytes(frame)), frame);
  }
});

test("STP values captured from a tool", () => {
  for (const { name, frame, value } of vectors.stp.values) {
    const { messageId, payload } = STP.parseFrame(bytes(frame));
    assert.equal(messageId, STP.VALUES[name].messageId, name);
    assert.deepEqual(STP.decodeValue(name, payload), value, name);
  }
  const { payload } = STP.parseFrame(bytes(vectors.stp.status.frame));
  assert.deepEqual(STP.decodeStatus(payload), vectors.stp.status.value);
});

test("STP settings are encoded and validated", () => {
  const { ui_brightness: brightness, ui_afterglow: afterglow } = STP.VALUES;
  assert.equal(hex(brightness.encode({ automatic: true, level: null })), "30 00");
  assert.equal(hex(brightness.encode({ automatic: false, level: 40 })), "30 01 38 28");
  assert.equal(hex(afterglow.encode(10)), "30 0a");
  assert.throws(() => afterglow.encode(4));
  assert.throws(() => brightness.encode({ automatic: false, level: 101 }));
});

test("STP usage counters", () => {
  const { raw, value } = vectors.stp.counters;
  const camel = (key) => key.replace(/_([a-z])/g, (_, letter) => letter.toUpperCase());
  const expected = Object.fromEntries(Object.entries(value).map(([key, item]) => [camel(key), item]));
  assert.deepEqual(STP.statistics(raw), expected);
  assert.equal(STP.statistics({}).motorRuntime, null);
  assert.equal(hex(STP.buildCounterFrame(128)), "24 09 04 b0 32 02 80 01");
  assert.deepEqual(STP.decodeCounter(bytes("32 01 50 3a 03 fd aa 20")), { address: 80, value: 529789 });
});

test("STP speeds, work light and factory reset", () => {
  assert.equal(hex(STP.factoryResetFrame()), "24 09 02 ba 08 01");
  assert.equal(hex(STP.VALUES.speed_rpm.encode([2800, 5500])), "32 04 98 02 a6 04");
  assert.equal(hex(STP.VALUES.work_light_brightness.encode({ enabled: true, level: 30 })), "30 01 38 1e");
  assert.equal(hex(STP.VALUES.work_light_brightness.encode({ enabled: false, level: 30 })), "30 00");
  assert.deepEqual(STP.checkSpeeds([2800, 5500], 2, [2800, 5500]), [2800, 5500]);
  for (const speeds of [[2700, 5500], [2800, 5600], [5500, 2800], [2850, 5500], [2800]]) {
    assert.throws(() => STP.checkSpeeds(speeds, 2, [2800, 5500]), `${speeds}`);
  }
  assert.throws(() => STP.VALUES.speed_level_count.encode(7));
});

test("STP authorization frames", () => {
  assert.equal(hex(STP.buildTokenFrame(5, true)), "24 09 04 c6 08 02 30 05");
  assert.equal(hex(STP.buildTokenFrame(5, false)), "24 09 04 c6 08 01 30 05");
  assert.deepEqual(STP.decodeTokenReply(bytes("08 02 10 01 30 05")), { granted: true, token: 5 });
  assert.equal(STP.decodeTokenReply(bytes("08 02 10 02")).granted, false);
  assert.equal(STP.decodeTokenReply(bytes("08 02")).granted, undefined);
});

test("STP favourite mode", () => {
  const written = [...STP.selectorPayload("favorite_forward"),
    ...STP.VALUES.favorite_forward.encode({ performance: 85, rampUpMs: 500 })];
  assert.equal(hex(STP.buildFrame(119, STP.Access.WRITE, STP.MessageType.REQUEST, written)),
    "24 09 0a dd 08 04 10 01 18 02 30 55 38 32");
  const chiseling = bytes("08 04 10 02 18 03 30 64 38 0f");
  assert.ok(STP.matchesSelector("favorite_chiseling", chiseling));
  assert.ok(!STP.matchesSelector("favorite_forward", chiseling));
  assert.deepEqual(STP.decodeValue("favorite_chiseling", chiseling), { performance: 100, rampUpMs: 150 });
  assert.deepEqual(STP.decodeValue("favorite_kickback", bytes("08 04 10 01 18 7f 30 01 38 00")),
    { enabled: true, early: false });
  assert.throws(() => STP.VALUES.favorite_kickback.encode({ enabled: false, early: true }));
});

test("STP time by mode needs matching counters", () => {
  const counters = { 80: 395101, 160: 357499, 161: 37564, 162: 38 };
  assert.deepEqual(STP.statistics(counters).modeTimes, [35749.9, 3756.4, 3.8]);
  assert.equal(STP.statistics({ ...counters, 162: 900 }).modeTimes, null);
  assert.equal(STP.statistics({ 80: 500, 160: 500, 161: 0, 162: 0 }).modeTimes, null);
  assert.equal(STP.statistics({}).modeTimes, null);
});

test("STP runs by duration need to fit the switch cycles", () => {
  const counters = { 87: 5997, 107: 2622, 108: 1829, 109: 418, 110: 341, 111: 393, 112: 189 };
  assert.deepEqual(STP.statistics(counters).runLengths, [2622, 1829, 418, 341, 393, 189]);
  assert.equal(STP.statistics({ ...counters, 87: 100 }).runLengths, null);
  assert.equal(STP.statistics({}).runLengths, null);
});

test("STP gear ratio needs the same factor at every level", () => {
  const speeds = [3400, 4600, 6000];
  const counters = { 148: 7310, 149: 9890, 150: 12900 };
  assert.equal(STP.gearRatio(counters, speeds), 2.15);
  assert.equal(STP.gearRatio({ ...counters, 150: 9000 }, speeds), null);
  assert.equal(STP.gearRatio({ 148: 0, 149: 0, 150: 0 }, [0]), null);
  assert.equal(STP.gearRatio({}, speeds), null);
  assert.equal(STP.gearRatio(counters, undefined), null);
});

test("STP time with eco mode", () => {
  const counters = { 80: 534309, 158: 430948, 159: 103361 };
  assert.deepEqual(STP.statistics(counters).ecoTimes, [43094.8, 10336.1]);
  assert.equal(STP.statistics({ 80: 406141, 158: 406141, 159: 0 }).ecoTimes, null);
  assert.equal(STP.statistics({}).ecoTimes, null);
});

test("STP product number", () => {
  const { payload } = { payload: bytes("32 0a 32 09 a2 51 04 10 11 22 33 44") };
  assert.equal(STP.decodeValue("product_number", payload), "3601FB4000");
  assert.equal(STP.decodeValue("product_number", bytes("32 0a 3c 0a 91 51 04 10 11 22 33 44")), "3611J14000");
  assert.throws(() => STP.decodeValue("product_number", bytes("32 06 00 00 00 00 00 00")));
});
