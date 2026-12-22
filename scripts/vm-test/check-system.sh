#!/bin/bash
# Checks an installed LuxOS from inside: scripts/vm-test/run.py copies it to the VM and runs it as root.
#   check-system.sh VERSION USER
# Prints one line per check ("ok ..." or "FAIL ...") and ends with 1 when any check failed.
version=$1
user=$2
uid=$(id -u "$user")
failed=0

check() {  # check NAME COMMAND..
    local name=$1 output
    shift
    if output=$("$@" 2>&1); then
        echo "ok    $name"
    else
        echo "FAIL  $name"
        sed 's/^/        /' <<<"$output" | tail -n 20
        failed=1
    fi
}

as_user() {
    runuser -u "$user" -- env XDG_RUNTIME_DIR="/run/user/$uid" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" "$@"
}

is_version() {
    . /etc/os-release
    echo "VERSION_ID=$VERSION_ID"
    [[ $VERSION_ID == "$version"* ]]
}

is_luxos_kernel() {
    uname -r
    [[ $(uname -r) == *luxos* ]]
}

no_failed_units() {
    local units
    units=$("$@" list-units --failed --plain --no-legend)
    echo "$units"
    [[ -z $units ]]
}

no_crashes() {
    local crashes
    crashes=$(coredumpctl list --no-legend 2>/dev/null)
    echo "$crashes"
    [[ -z $crashes ]]
}

is_running() {
    pgrep -u "$user" -x "$1"
}

is_active() {
    as_user systemctl --user is-active "$1"
}

is_up_to_date() {  # Arch can release a package between the update and this check, LuxOS packages have to be current
    local updates
    updates=$(lux check 2>&1)
    echo "$updates"
    ! grep -qE '^ *(lux|linux-luxos)[a-z0-9-]* .*→' <<<"$updates"
}

check "LuxOS $version" is_version
check "LuxOS kernel" is_luxos_kernel
check "no failed system services" no_failed_units systemctl
check "no failed user services" no_failed_units as_user systemctl --user
check "no crashed programs" no_crashes
check "compositor runs" is_running luxwm
check "desktop runs" is_active luxos-backdrop.service
check "menu bar runs" is_active luxos-bar.service
check "Dock runs" is_active luxos-dock.service
check "Launchpad runs" is_active luxos-launchpad.service
check "background service runs" is_active luxos-hub.service
check "network and DNS" curl -fsS -o /dev/null --retry 3 https://luxos.lux-ai.cz/repo/luxos/x86_64/luxos.db
check "system is up to date" is_up_to_date
check "firewall runs" systemctl is-active luxos-firewall.service
exit "$failed"
