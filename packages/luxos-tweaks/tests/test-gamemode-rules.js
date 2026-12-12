// LuxOS - pravidlo polkitu pro GameMode (files/power/50-luxos-gamemode.rules) s napodobenym polkitem.
//   node packages/luxos-tweaks/tests/test-gamemode-rules.js
const fs = require("fs"), path = require("path"), vm = require("vm");
let rule;
const polkit = { Result: { YES: "yes", NOT_HANDLED: null }, addRule: f => { rule = f; } };
vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../files/power/50-luxos-gamemode.rules"), "utf8"), { polkit });
const G = "com.feralinteractive.GameMode.", L = "/usr/lib/gamemode/";
const here = { local: true, active: true }, away = { local: true, active: false }, ssh = { local: false, active: false };
let fail = 0;
function t(want, subject, id, cmd, what) {
    const got = rule({ id, lookup: k => k == "command_line" ? cmd : undefined }, subject) === "yes";
    console.log((got === want ? "ok    " : "FAIL  ") + what);
    if (got !== want) fail++;
}
t(true, here, G + "governor-helper", L + "cpugovctl set performance", "aktivni uzivatel: plny vykon");
t(true, here, G + "procsys-helper", L + "procsysctl split_lock_mitigate 0", "aktivni uzivatel: split lock");
t(true, here, G + "cpu-helper", L + "cpucorectl offline 0-3", "aktivni uzivatel: jadra");
t(true, here, G + "gpu-helper", L + "gpuclockctl 0 set high", "aktivni uzivatel: grafika");
t(true, away, G + "governor-helper", L + "cpugovctl set powersave", "neaktivni relace: navrat governoru");
t(true, away, G + "governor-helper", L + "cpugovctl set schedutil", "neaktivni relace: navrat schedutil");
t(true, ssh, G + "procsys-helper", L + "procsysctl split_lock_mitigate 1", "po odhlaseni: navrat split lock");
t(true, away, G + "cpu-helper", L + "cpucorectl online 0-3,8", "neaktivni relace: zapnuti jader");
t(false, away, G + "governor-helper", L + "cpugovctl set performance", "neaktivni relace: plny vykon ne");
t(false, ssh, G + "procsys-helper", L + "procsysctl split_lock_mitigate 0", "vzdaleny uzivatel: split lock ne");
t(false, away, G + "cpu-helper", L + "cpucorectl offline 0-3", "neaktivni relace: vypnuti jader ne");
t(false, away, G + "gpu-helper", L + "gpuclockctl 0 set high", "neaktivni relace: grafika ne");
t(false, away, G + "governor-helper", L + "cpugovctl set powersave\nx", "neaktivni relace: pridany text ne");
t(false, away, G + "governor-helper", undefined, "neaktivni relace: bez prikazu ne");
t(false, here, "org.freedesktop.policykit.exec", L + "cpugovctl set performance", "obecny pkexec pravidlo neresi");
t(false, here, "toString", "", "jina akce");
process.exit(fail ? 1 : 0);
