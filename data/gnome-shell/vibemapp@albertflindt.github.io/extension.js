// SPDX-License-Identifier: GPL-3.0-or-later
// Reports the focused window to Vibemapp (Smart Layers). Exports one object on
// GNOME Shell's session-bus connection; Vibemapp listens to its Event signal.
// The events are the same JSON as Vibemapp's KWin script (see docs/SPEC.md 3.4.2).

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const PATH = '/io/github/albertflindt/Vibemapp/Shell';
const IFACE = `<node>
  <interface name="io.github.albertflindt.Vibemapp.Shell">
    <method name="Hello"/>
    <signal name="Event"><arg type="s" name="json"/></signal>
    <property name="ApiVersion" type="u" access="read"/>
  </interface>
</node>`;

export default class VibemappExtension extends Extension {
    enable() {
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._dbus.export(Gio.DBus.session, PATH);
        this._window = null;
        this._titleId = 0;
        this._unmanaged = new Map();
        this._listId = 0;
        this._displayIds = [
            global.display.connect('notify::focus-window', () => this._onFocus()),
            global.display.connect('window-created', (_d, w) => this._track(w)),
        ];
        for (const actor of global.get_window_actors())
            this._track(actor.meta_window);
        this.Hello();
    }

    disable() {
        for (const id of this._displayIds)
            global.display.disconnect(id);
        this._displayIds = [];
        this._untitle();
        for (const [w, id] of this._unmanaged)
            w.disconnect(id);
        this._unmanaged.clear();
        if (this._listId) {
            GLib.source_remove(this._listId);
            this._listId = 0;
        }
        this._emit({type: 'bye'});
        this._dbus.unexport();
        this._dbus = null;
    }

    get ApiVersion() {
        return 1;
    }

    // Vibemapp calls this when it starts: send the current state.
    Hello() {
        this._onFocus();
        this._sendWindows();
    }

    _emit(obj) {
        this._dbus?.emit_signal('Event', new GLib.Variant('(s)', [JSON.stringify(obj)]));
    }

    _track(w) {
        if (this._unmanaged.has(w))
            return;
        this._unmanaged.set(w, w.connect('unmanaged', () => {
            this._unmanaged.delete(w);
            this._queueWindows();
        }));
        // The app ID can arrive after the window is created.
        this._queueWindows();
    }

    _untitle() {
        if (this._window && this._titleId)
            this._window.disconnect(this._titleId);
        this._window = null;
        this._titleId = 0;
    }

    _onFocus() {
        const w = global.display.focus_window;
        if (w !== this._window) {
            this._untitle();
            if (w) {
                this._window = w;
                this._titleId = w.connect('notify::title',
                    () => this._emit({type: 'title', title: w.get_title() ?? ''}));
            }
        }
        this._emit({
            type: 'focus',
            class: w?.get_wm_class() ?? '',
            title: w?.get_title() ?? '',
            pid: w?.get_pid() ?? 0,
            output: '',
        });
        this._queueWindows();  // the most recent order changed
    }

    _queueWindows() {
        if (!this._listId) {
            this._listId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
                this._listId = 0;
                this._sendWindows();
                return GLib.SOURCE_REMOVE;
            });
        }
    }

    _sendWindows() {
        // Most recently used first, like Hyprland's focus history.
        const windows = global.display.get_tab_list(Meta.TabList.NORMAL_ALL, null)
            .filter(w => w.get_wm_class())
            .map(w => ({class: w.get_wm_class(), title: w.get_title() ?? ''}));
        this._emit({type: 'windows', windows});
    }
}
