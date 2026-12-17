"""在原生 Wayland 窗口显示变化的颜色，记录该窗口实际收到的事件。"""
import os
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

secondary = os.environ.get("LAB_SECONDARY") == "1"
events = Path("/tmp/fixture.events")


def record(event):
    with events.open("a") as dest:
        print(event, file=dest, flush=True)


def activate(app):
    window = Gtk.ApplicationWindow(application=app)
    window.set_title("隔离输入测试")
    label = Gtk.Label(label="Wayland")
    label.set_focusable(True)
    window.set_child(label)
    css = Gtk.CssProvider()
    css.load_from_string(".first {background:#16d89c;} .second {background:#cd3276;} .other {background:#1848df;}")
    Gtk.StyleContext.add_provider_for_display(window.get_display(), css, 800)
    name = window.get_display().__gtype__.name
    if name != "GdkWaylandDisplay":
        raise RuntimeError(f"显示后端异常：{name}")
    record(name)

    def tick():
        Path("/tmp/fixture.heartbeat").touch()
        first = not label.has_css_class("first")
        label.set_css_classes(["first" if first else "second"])
        return True

    def clicked(gesture, count, x, y):
        button = gesture.get_current_button()
        action = "secondary" if secondary else ("click" if button == 1 else "button" + str(button))
        record(f"{action} {round(x)} {round(y)}")

    motion = Gtk.EventControllerMotion()
    motion.connect("motion", lambda _, x, y: record(f"move {round(x)} {round(y)}"))
    window.add_controller(motion)
    keys = Gtk.EventControllerKey()
    keys.connect("key-pressed", lambda _, key, *_args: record("key " + Gdk.keyval_name(key)) or False)
    window.add_controller(keys)
    clicks = Gtk.GestureClick()
    clicks.set_button(0)
    clicks.connect("pressed", clicked)
    clicks.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    window.add_controller(clicks)
    wheel = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES)
    wheel.connect("scroll", lambda _, dx, dy: record(f"scroll {dx:g} {dy:g}") or True)
    window.add_controller(wheel)
    if secondary:
        label.set_css_classes(["other"])
    else:
        GLib.timeout_add(220, tick)
        tick()
    width = 640 if secondary else 800
    monitor = next(m for m in window.get_display().get_monitors() if m.get_geometry().width == width)
    window.fullscreen_on_monitor(monitor)
    window.present()
    label.grab_focus()


app = Gtk.Application(application_id="local.screencontrol.Secondary" if secondary else "local.screencontrol.Fixture")
app.connect("activate", activate)
app.run()
