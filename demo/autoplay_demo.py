"""A short auto-play demo of Toon Bridge inside Maya, with captions (about 40 s).

    from toon_bridge import menu; menu.play_demo()       # or Toon Bridge > Play Demo

Builds the rooftop presentation scene fresh in memory (demo/presentation.ma on disk is
not opened or changed), then clicks through the real panel the way a user would:
language -> style -> check + Fix all -> Render this frame -> the pre-rendered shot on
the camera while the timeline plays. Captions follow the panel's language.
"""
import os

import maya.cmds as cmds
import maya.mel as mel

try:
    from PySide6 import QtCore
except ImportError:
    from PySide2 import QtCore

from toon_bridge import i18n
from toon_bridge.i18n import tr

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT = os.path.join(REPO, "demo", "toon_bridge", "presentation")    # prerender_presentation.py writes here
_state = {"run": 0}


def caption(text, seconds=3.4):
    cmds.inViewMessage(amg="<span style='font-size:20px'>%s</span>" % text, pos="topCenter",
                       fade=True, fadeInTime=250, fadeStayTime=int(seconds * 1000), fadeOutTime=300)


def _panel():
    from toon_bridge import ui
    return ui.panel()        # changing the language rebuilds the panel: always ask for the current one


def _model_panel():
    panels = [p for p in (cmds.getPanel(visiblePanels=True) or []) if cmds.getPanel(typeOf=p) == "modelPanel"]
    return panels[0] if panels else None


def _scroll_to(widget):
    from toon_bridge.ui import QtWidgets
    area = _panel().findChild(QtWidgets.QScrollArea)
    if area:
        area.ensureWidgetVisible(widget, 0, 12)


def _sequence(steps, run_id, i=0):
    """Run steps one after another. A step returns a pause in ms, or a Blender job to wait for."""
    if i >= len(steps) or run_id != _state["run"]:
        return
    result = steps[i]()
    go_on = lambda *_a: _sequence(steps, run_id, i + 1)
    if hasattr(result, "finished") and result.running():
        result.finished.connect(lambda *_a: QtCore.QTimer.singleShot(1500, go_on))
    else:
        QtCore.QTimer.singleShot(result if isinstance(result, int) else 1000, go_on)


def stop():
    """Stop a demo that is playing (the current step finishes)."""
    _state["run"] += 1
    cmds.play(state=False)


def run(ask=True):
    import sys
    from toon_bridge import menu, ui
    if os.path.join(REPO, "demo") not in sys.path:
        sys.path.insert(0, os.path.join(REPO, "demo"))
    import make_presentation_scene as scene
    if ask and cmds.file(query=True, modified=True):
        go, cancel = tr("Play demo"), tr("Cancel")
        if cmds.confirmDialog(title="Toon Bridge", button=[go, cancel], defaultButton=cancel,
                              message=tr("The demo builds a new scene. Unsaved changes will be lost."),
                              cancelButton=cancel, dismissString=cancel) != go:
            return 0
    stop()
    run_id = _state["run"]
    scene.build()                         # a new, untitled scene: two towers share a name on purpose
    try:
        mel.eval('setNamedPanelLayout "Single Perspective View"')
    except RuntimeError:
        pass
    mp = _model_panel()
    if mp:
        cmds.lookThru(mp, "shotCam")
        cmds.modelEditor(mp, edit=True, displayAppearance="smoothShaded", grid=False, headsUpDisplay=False)
    cmds.currentTime(40)
    p = _panel() or ui.show()
    p.refresh()
    p.out_edit.setText(SHOT)               # renders go next to the pre-rendered shot
    p.range_group.button(0).setChecked(True)
    p.ip_btn.setChecked(False)
    _scroll_to(p.style_card)
    home = i18n.language()
    other = "es" if home != "es" else "en"

    def intro():
        caption(tr("<b>Toon Bridge</b> — render a Maya shot in a comic style with Blender EEVEE"))
        return 4000

    def language():
        caption(tr("🌐 Pick the interface language at the top right"))
        return 2500

    def switch():
        menu.set_language(other)
        _panel().out_edit.setText(SHOT)
        caption(tr("🌐 Pick the interface language at the top right"), 2.2)
        return 2600

    def switch_back():
        menu.set_language(home)
        _panel().out_edit.setText(SHOT)
        return 1500

    def style():
        _scroll_to(_panel().style_card)
        caption(tr("<b>1 · Choose a style</b> — one click gives every object a look"))
        QtCore.QTimer.singleShot(1500, lambda: _panel().style_buttons["pop"].click())
        return 4500

    def check():
        p = _panel()
        _scroll_to(p.check_card)
        caption(tr("<b>2 · Check</b> — two buildings share a name, so their looks would mix up"))
        dupes = [r for r in p.results if r.status == "error" and r.nodes]
        if dupes:
            cmds.select(dupes[0].nodes, replace=True)
        return 3000

    def fix():
        caption(tr("<b>Fix all</b> — renamed, ready to render"))
        _panel().fix_all_btn.click()
        cmds.select(clear=True)
        return 2500

    def render():
        p = _panel()
        _scroll_to(p.render_card)
        caption(tr("<b>3 · Render</b> — Blender renders in the background, Maya stays usable"))
        cmds.currentTime(40)               # the hero mid-jump, whatever the timeline did meanwhile
        p.render(current_only=True, ask=False)
        return p.job

    def result():
        _scroll_to(_panel().result_card)
        caption(tr("The frame comes back into Maya"))
        return 3500

    def viewport():
        p = _panel()
        p.last_shot_dir = None
        n = p.load_last_render()
        if not n:
            return 0
        p.ip_btn.setChecked(True)
        caption(tr("<b>Show in viewport</b> — the comic frames sit on the camera; play the timeline"), 5.5)
        cmds.currentTime(1)
        cmds.play(forward=True)
        return 8000

    def end():
        cmds.play(state=False)
        caption(tr("Export MP4 · Open in Blender · everything inside Maya"), 4.0)
        return 0

    _sequence([intro, language, switch, switch_back, style, check, fix, render, result, viewport, end], run_id)
    return 40
