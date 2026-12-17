#!/usr/bin/env python3
"""Falesna AccountsService na (soukrome systemove) sbernici D-Bus pro testy stranky Uzivatele.

Vlastni jmeno org.freedesktop.Accounts. Pocatecni uzivatele: User1000 (anna, spravce), User1001 (petr).
CreateUser prida dalsiho uzivatele (User1002...). Kazde volani zapise do $FAKE_ACCOUNTS_LOG jako JSON
radek: {"method", "path", "args", "active"}; "active" je pocet volani, ktera v tu chvili bezi (soubeh).
$FAKE_ACCOUNTS_DELAY_MS zdrzi CreateUser/SetAccountType/DeleteUser/SetPassword (test soubehu).
Po ziskani jmena vypise "ready".
"""
import json
import os
import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

LOG = os.environ.get("FAKE_ACCOUNTS_LOG", "")
DELAY = int(os.environ.get("FAKE_ACCOUNTS_DELAY_MS", "0"))
ACCOUNTS_PATH = "/org/freedesktop/Accounts"

XML = """<node>
  <interface name="org.freedesktop.Accounts">
    <method name="ListCachedUsers"><arg type="ao" direction="out"/></method>
    <method name="CreateUser">
      <arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="i" direction="in"/>
      <arg type="o" direction="out"/>
    </method>
    <method name="DeleteUser"><arg type="x" direction="in"/><arg type="b" direction="in"/></method>
    <method name="FindUserByName"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
  </interface>
  <interface name="org.freedesktop.Accounts.User">
    <method name="SetAccountType"><arg type="i" direction="in"/></method>
    <method name="SetPassword"><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
    <property name="UserName" type="s" access="read"/>
    <property name="RealName" type="s" access="read"/>
    <property name="AccountType" type="i" access="read"/>
    <property name="Uid" type="t" access="read"/>
    <property name="SystemAccount" type="b" access="read"/>
  </interface>
</node>"""

NODE = Gio.DBusNodeInfo.new_for_xml(XML)
ACC_IFACE = [i for i in NODE.interfaces if i.name == "org.freedesktop.Accounts"][0]
USER_IFACE = [i for i in NODE.interfaces if i.name == "org.freedesktop.Accounts.User"][0]

USERS = {
    ACCOUNTS_PATH + "/User1000": {"UserName": "anna", "RealName": "Anna Nováková", "AccountType": 1,
                                  "Uid": 1000, "SystemAccount": False},
    ACCOUNTS_PATH + "/User1001": {"UserName": "petr", "RealName": "Petr", "AccountType": 0,
                                  "Uid": 1001, "SystemAccount": False},
}
PATHS = list(USERS)
NEXT_UID = [1002]
ACTIVE = [0]
CONN = [None]
PROPS = {"UserName": "s", "RealName": "s", "AccountType": "i", "Uid": "t", "SystemAccount": "b"}


def note(method, path, args):
    ACTIVE[0] += 1
    if LOG:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"method": method, "path": path, "args": args, "active": ACTIVE[0]},
                               ensure_ascii=False) + "\n")


def done(entry):
    ACTIVE[0] -= 1


def register_user(conn, path):
    conn.register_object(path, USER_IFACE, user_call, user_get, None)


def user_get(conn, sender, path, iface, prop):
    return GLib.Variant(PROPS[prop], USERS[path][prop])


def user_call(conn, sender, path, iface, method, params, inv):
    args = list(params.unpack()) if params is not None else []
    note(method, path, args)

    def reply():
        done(None)
        if path not in USERS:
            inv.return_dbus_error("org.freedesktop.Accounts.Error.Failed", "No such user")
            return False
        if method == "SetAccountType":
            USERS[path]["AccountType"] = int(args[0])
            inv.return_value(None)
        elif method == "SetPassword":
            inv.return_value(None)
        else:
            inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
        return False

    if DELAY and method in ("SetAccountType", "SetPassword"):
        GLib.timeout_add(DELAY, reply)
        return None
    reply()
    return None


def accounts_call(conn, sender, path, iface, method, params, inv):
    args = list(params.unpack()) if params is not None else []
    note(method, path, args)

    def reply():
        done(None)
        if method == "ListCachedUsers":
            inv.return_value(GLib.Variant("(ao)", (list(PATHS),)))
        elif method == "CreateUser":
            login, full, admin = args
            if any(u["UserName"] == login for u in USERS.values()):
                inv.return_dbus_error("org.freedesktop.Accounts.Error.UserExists", login)
                return False
            user_path = ACCOUNTS_PATH + "/User" + str(NEXT_UID[0])
            NEXT_UID[0] += 1
            USERS[user_path] = {"UserName": login, "RealName": full, "AccountType": int(admin),
                                "Uid": int(user_path.rsplit("User", 1)[1]), "SystemAccount": False}
            PATHS.append(user_path)
            register_user(conn, user_path)
            inv.return_value(GLib.Variant("(o)", (user_path,)))
        elif method == "DeleteUser":
            uid = args[0]
            target = next((p for p in PATHS if USERS[p]["Uid"] == uid), None)
            if target is None:
                inv.return_dbus_error("org.freedesktop.Accounts.Error.Failed", "No such user")
                return False
            PATHS.remove(target)
            del USERS[target]
            inv.return_value(None)
        elif method == "FindUserByName":
            target = next((p for p in PATHS if USERS[p]["UserName"] == args[0]), None)
            if target is None:
                inv.return_dbus_error("org.freedesktop.Accounts.Error.Failed", "No such user")
                return False
            inv.return_value(GLib.Variant("(o)", (target,)))
        else:
            inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
        return False

    if DELAY and method in ("CreateUser", "DeleteUser"):
        GLib.timeout_add(DELAY, reply)
        return None
    reply()
    return None


def on_bus(conn, name):
    CONN[0] = conn
    conn.register_object(ACCOUNTS_PATH, ACC_IFACE, accounts_call, None, None)
    for p in PATHS:
        register_user(conn, p)


def on_acquired(conn, name):
    print("ready", flush=True)


Gio.bus_own_name(Gio.BusType.SYSTEM, "org.freedesktop.Accounts", Gio.BusNameOwnerFlags.NONE,
                 on_bus, on_acquired, lambda *a: sys.exit(1))
GLib.MainLoop().run()
