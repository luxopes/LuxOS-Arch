// LuxOS - pravidlo polkitu Sporice a Vykonu (files/power/50-luxos-powersaver.rules) s napodobenym polkitem.
//   node packages/luxos-tweaks/tests/test-performance-rules.js
const fs = require("fs"), path = require("path"), vm = require("vm");
let rule;
const polkit = { Result: { YES: "yes", NOT_HANDLED: null }, addRule: f => { rule = f; } };
vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../files/power/50-luxos-powersaver.rules"), "utf8"), { polkit });
const M = "org.freedesktop.systemd1.manage-units";
const here = { local: true, active: true }, away = { local: true, active: false }, ssh = { local: false, active: true };
let fail = 0;
function t(want, subject, id, unit, verb, what) {
    const got = rule({ id, lookup: k => ({ unit, verb })[k] }, subject) === "yes";
    console.log((got === want ? "ok    " : "FAIL  ") + what);
    if (got !== want) fail++;
}
t(true, here, M, "luxos-performance.service", "start", "Vykon: start");
t(true, here, M, "luxos-performance.service", "stop", "Vykon: stop");
t(true, here, M, "luxos-powersaver.service", "start", "Sporic: start");
t(false, here, M, "luxos-performance.service", "restart", "Vykon: jine sloveso ne");
t(false, here, M, "sshd.service", "start", "jina jednotka ne");
t(false, away, M, "luxos-performance.service", "start", "neaktivni relace ne");
t(false, ssh, M, "luxos-performance.service", "start", "vzdalena relace ne");
t(false, here, "org.freedesktop.systemd1.manage-unit-files", "luxos-performance.service", "start", "jina akce ne");
process.exit(fail ? 1 : 0);
