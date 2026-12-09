"""Export a Maya shot for Blender: an Alembic cache plus shot.json.

Alembic carries the geometry and its animation (including skinned and
deforming meshes). Everything that has to be converted exactly - camera,
lights, look names, colours - goes into shot.json as raw Maya values, and
blender/render.py converts them with toon_bridge/convert.py. Keeping the
conversion in one small, tested file is what makes the lighting match.
"""
import datetime
import json
import os

import maya.cmds as cmds

from . import looks as looks_mod

LIGHT_TYPES = {
    "directionalLight": "directional",
    "pointLight": "point",
    "spotLight": "spot",
    "areaLight": "area",
    "ambientLight": "ambient",
}

DEFAULT_SETTINGS = {
    "outlines": True,
    "transparent": False,
    "samples": 16,
    "background": [0.92, 0.91, 0.87],
    "ambient": [0.04, 0.04, 0.05],
    "outline_scale": 1.0,
    "line_mode": "ink",          # ink = Freestyle 2D lines, hull = inverted hull, both
    "line_px": 3.2,
    "line_color": [0.05, 0.03, 0.07],
    "misregister_px": 0,         # pop art: offset red/blue print plates by N pixels
    "on_twos": False,            # pop art: hold each rendered frame for two frames
}


def short_name(node):
    return node.split("|")[-1].split(":")[-1]


def default_shot_dir():
    scene = cmds.file(query=True, sceneName=True)
    if scene:
        base = os.path.splitext(os.path.basename(scene))[0]
        root = os.path.join(os.path.dirname(scene), "toon_bridge")
    else:
        base = "untitled"
        root = os.path.join(os.path.expanduser("~"), "toon_bridge")
    return os.path.join(root, base)


def render_cameras():
    """Cameras worth rendering: non-startup cameras first, then persp."""
    cams = []
    for shape in cmds.ls(type="camera", long=True) or []:
        t = cmds.listRelatives(shape, parent=True, fullPath=True)[0]
        if not cmds.camera(shape, query=True, startupCamera=True):
            cams.append(t)
    persp = cmds.ls("|persp", long=True)
    return cams + persp


def _shape(transform, kind=None):
    shapes = cmds.listRelatives(transform, shapes=True, fullPath=True, type=kind) or []
    return shapes[0] if shapes else None


def _resolution():
    return [cmds.getAttr("defaultResolution.width"), cmds.getAttr("defaultResolution.height")]


def _fps():
    unit = cmds.currentUnit(query=True, time=True)
    table = {"game": 15, "film": 24, "pal": 25, "ntsc": 30, "show": 48, "palf": 50, "ntscf": 60}
    if unit in table:
        return table[unit]
    if unit.endswith("fps"):
        return float(unit[:-3])
    return 24


def camera_data(cam, frames):
    shape = _shape(cam, "camera")
    data = {
        "name": short_name(cam),
        "h_aperture": cmds.getAttr(shape + ".horizontalFilmAperture"),
        "v_aperture": cmds.getAttr(shape + ".verticalFilmAperture"),
        "film_fit": cmds.getAttr(shape + ".filmFit"),
        "near": cmds.getAttr(shape + ".nearClipPlane"),
        "far": cmds.getAttr(shape + ".farClipPlane"),
        "frames": {},
    }
    for f in frames:
        data["frames"][str(f)] = {
            "matrix": cmds.getAttr(cam + ".worldMatrix[0]", time=f),
            "focal": cmds.getAttr(shape + ".focalLength", time=f),
        }
    return data


def _visible_at(node, f):
    """Visibility of a DAG node and all its parents at frame f."""
    parts = node.split("|")
    for i in range(2, len(parts) + 1):
        n = "|".join(parts[:i])
        if cmds.attributeQuery("visibility", node=n, exists=True) and not cmds.getAttr(n + ".visibility", time=f):
            return False
    return True


def _light_frame(shape, t, kind, f):
    """Every light parameter that changes the Blender render, at frame f (raw Maya values)."""
    g = lambda a: cmds.getAttr(shape + "." + a, time=f)
    has = lambda a: cmds.attributeQuery(a, node=shape, exists=True)
    v = {
        "matrix": cmds.getAttr(t + ".worldMatrix[0]", time=f),
        "intensity": g("intensity"),
        "color": list(g("color")[0]),
        "visible": _visible_at(shape, f),
    }
    if kind != "ambient":
        v["emit_diffuse"] = bool(g("emitDiffuse")) if has("emitDiffuse") else True
        v["emit_specular"] = bool(g("emitSpecular")) if has("emitSpecular") else True
        v["shadows"] = bool((has("useRayTraceShadows") and g("useRayTraceShadows")) or
                            (has("useDepthMapShadows") and g("useDepthMapShadows")))
        v["shadow_color"] = list(g("shadColor")[0]) if has("shadColor") else [0.0, 0.0, 0.0]
    if kind == "directional" and has("lightAngle"):
        v["light_angle_deg"] = g("lightAngle")
    if kind in ("point", "spot") and has("lightRadius"):
        v["light_radius"] = g("lightRadius")
    if kind == "spot":
        v["cone_deg"] = g("coneAngle")
        v["penumbra_deg"] = g("penumbraAngle")
        v["dropoff"] = g("dropoff")
    if kind == "ambient" and has("ambientShade"):
        v["ambient_shade"] = g("ambientShade")
    return v


def light_data(frames):
    """Lights for shot.json. Every render-relevant parameter is sampled per frame, so a change made
    in Maya (by hand or animated) reaches Blender. Lights hidden on every frame are left out."""
    out = []
    for shape in cmds.ls(lights=True, long=True) or []:
        kind = LIGHT_TYPES.get(cmds.nodeType(shape))
        t = cmds.listRelatives(shape, parent=True, fullPath=True)[0]
        if kind is None:
            continue
        per = {str(f): _light_frame(shape, t, kind, f) for f in frames}
        if not any(v["visible"] for v in per.values()):
            continue
        first = per[str(frames[0])]
        L = {
            "name": short_name(t),
            "type": kind,
            "color": first["color"],          # kept for older readers; per-frame values win
            "frames": per,
        }
        if kind in ("point", "spot", "area") and cmds.objExists(shape + ".decayRate"):
            L["decay"] = cmds.getAttr(shape + ".decayRate")
        if kind == "spot":
            L["cone_deg"] = first["cone_deg"]
            L["penumbra_deg"] = first["penumbra_deg"]
        out.append(L)
    return out


def light_signature():
    """Cheap fingerprint of every light's current state (for live light sync)."""
    f = cmds.currentTime(q=True)
    sig = []
    for shape in cmds.ls(lights=True, long=True) or []:
        kind = LIGHT_TYPES.get(cmds.nodeType(shape))
        if kind:
            t = cmds.listRelatives(shape, parent=True, fullPath=True)[0]
            v = _light_frame(shape, t, kind, f)
            sig.append((shape, json.dumps(v, sort_keys=True, default=str)))
    return tuple(sig)


def update_shot_lights(shot_json):
    """Rewrite only the lights of an exported shot (geometry and camera stay). Returns the path."""
    with open(shot_json) as fh:
        shot = json.load(fh)
    frames = list(range(int(shot["frame_start"]), int(shot["frame_end"]) + 1))
    shot["lights"] = light_data(frames)
    shot["lights_updated"] = datetime.datetime.now().isoformat(timespec="seconds")
    with open(shot_json, "w") as fh:
        json.dump(shot, fh, indent=1)
    return shot_json


BG_ATTR = "defaultRenderGlobals.toonBackground"


def scene_background():
    """The scene's toon background colour (saved with the scene), or None."""
    if cmds.objExists(BG_ATTR):
        return list(cmds.getAttr(BG_ATTR)[0])
    return None


def set_scene_background(rgb):
    if not cmds.objExists(BG_ATTR):
        cmds.addAttr("defaultRenderGlobals", longName="toonBackground", usedAsColor=True,
                     attributeType="float3")
        for ch in "RGB":
            cmds.addAttr("defaultRenderGlobals", longName="toonBackground" + ch,
                         attributeType="float", parent="toonBackground")
    cmds.setAttr(BG_ATTR, *rgb, type="float3")


def alembic_roots(transforms):
    """Drop transforms whose ancestor is already exported (it comes along)."""
    chosen = set(transforms)
    roots = []
    for t in transforms:
        parts = t.split("|")
        ancestors = {"|".join(parts[:i]) for i in range(2, len(parts))}
        if not ancestors & chosen:
            roots.append(t)
    return roots


def export_alembic(roots, start, end, path):
    if not cmds.pluginInfo("AbcExport", query=True, loaded=True):
        cmds.loadPlugin("AbcExport", quiet=True)
    job = "-frameRange %d %d -uvWrite -worldSpace -writeVisibility -stripNamespaces -dataFormat ogawa" % (start, end)
    for r in roots:
        job += " -root %s" % r
    job += ' -file "%s"' % path.replace("\\", "/")
    cmds.AbcExport(j=job)


def export_shot(camera, start, end, shot_dir=None, settings=None, objects=None, looks_file=None):
    """Write <shot_dir>/scene.abc and <shot_dir>/shot.json. Returns the json path."""
    shot_dir = shot_dir or default_shot_dir()
    os.makedirs(shot_dir, exist_ok=True)
    start, end = int(start), int(end)
    frames = list(range(start, end + 1))
    transforms = looks_mod.mesh_transforms(objects)
    if not transforms:
        raise RuntimeError("Nothing to export: no visible meshes.")

    abc = os.path.join(shot_dir, "scene.abc")
    export_alembic(alembic_roots(transforms), start, end, abc)

    obj_info = []
    for t in transforms:
        obj_info.append({
            "name": short_name(t),
            "maya_path": t,
            "look": looks_mod.get_look(t) or looks_mod.DEFAULT_LOOK,
            "color": looks_mod.object_color(t),
            "texture": looks_mod.object_texture(t),
            "weld": looks_mod.get_weld_group(t),
        })
        parts = looks_mod.material_parts(t)
        if parts:
            obj_info[-1]["parts"] = parts

    st = dict(DEFAULT_SETTINGS)
    bg = scene_background()
    if bg:
        st["background"] = bg
    st.update(settings or {})
    shot = {
        "version": 1,
        "maya_scene": cmds.file(query=True, sceneName=True),
        "exported": datetime.datetime.now().isoformat(timespec="seconds"),
        "frame_start": start,
        "frame_end": end,
        "fps": _fps(),
        "resolution": _resolution(),
        "alembic": "scene.abc",
        "output": "frames/toon.####.png",
        "camera": camera_data(camera, frames),
        "lights": light_data(frames),
        "objects": obj_info,
        "settings": st,
    }
    if looks_file:                 # the Look Editor previews unsaved looks from a temp file
        shot["looks_file"] = os.path.abspath(looks_file)
    path = os.path.join(shot_dir, "shot.json")
    with open(path, "w") as f:
        json.dump(shot, f, indent=1)
    return path
