# Test of luxos_battery_time.lsl without a display and bus (test_lsl_tools.py): lines "ok NAME" / "FAIL NAME ..."
load luxos_battery_time as battery_time

function expect(name, got, want):
    if got == want:
        print "ok " + name
    else:
        print "FAIL " + name + " got " + String(got) + " want " + String(want)
    end
    return 0
end

function update(shown, state, clock, seconds):
    return battery_time.steady(shown, {"State": state, "UpdateTime": clock, "TimeToEmpty": seconds, "TimeToFull": seconds * 2})
end

shown = update({}, 2, 3000, 7200)
call expect("first", battery_time.describe(shown), "On battery · 2 h 0 min remaining")
for second in range(1, 30):
    shown = update(shown, 2, 3000 + second, 7200 - second * 100)
end
call expect("same-window", battery_time.describe(shown), "On battery · 2 h 0 min remaining")
call expect("next-window", battery_time.describe(update(shown, 2, 3030, 1500)), "On battery · 25 min remaining")
call expect("charger-at-once", battery_time.describe(update(shown, 1, 3001, 1500)), "Charging · 50 min until full")
unknown = update({}, 2, 3000, 0)
call expect("unknown", battery_time.describe(unknown), "On battery")
call expect("known-at-once", battery_time.describe(update(unknown, 2, 3001, 1500)), "On battery · 25 min remaining")
call expect("full", battery_time.describe(update(shown, 4, 3001, 0)), "Fully charged")
