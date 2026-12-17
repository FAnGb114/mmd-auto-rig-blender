"""Run with standalone bpy in a fresh Python process. Isolate the add-on installer."""

import os
import sys
import tempfile
from pathlib import Path

if "bpy" in sys.modules:
    raise RuntimeError("Run this file in a new Python process with bpy installed.")
base = Path(__file__).resolve().parents[1]
scratch = Path(tempfile.mkdtemp(prefix="MAR-", dir=Path.cwd()))
for part in ("SCRIPTS", "CONFIG", "DATAFILES", "EXTENSIONS"):
    target = scratch / part.lower()
    target.mkdir()
    os.environ["BLENDER_USER_" + part] = str(target)

import bpy

# bpy initializes Blender's script path, including addon_utils.
import addon_utils  # isort: skip
import fixture  # isort: skip

scripts = Path(bpy.utils.user_resource("SCRIPTS")).resolve()
assert scripts == scratch / "scripts", scripts
archive = base / "MMD_Auto_Rig-1.2.0.zip"
assert bpy.ops.preferences.addon_install(filepath=str(archive), enable_on_install=False) == {
    "FINISHED"
}
plugin = addon_utils.enable("MMD_Auto_Rig", default_set=False, persistent=True)
assert plugin and Path(plugin.__file__).resolve().is_relative_to(scripts)
print("ZIP ENABLED", bpy.app.version_string, plugin.__file__)
ctx = bpy.context
src = fixture.make()
name = src.name
# A real, initially enabled two-link IK in the source fixture.
target = bpy.data.objects.new("Existing Target", None)
ctx.scene.collection.objects.link(target)
target.location = src.matrix_world @ src.pose.bones["左膝"].tail
c = src.pose.bones["左膝"].constraints.new("IK")
c.name = "Existing IK"
c.target = target
c.chain_count = 2
c.use_stretch = False
ctx.view_layer.update()
assert bpy.ops.mar.action(task="GENERATE") == {"FINISHED"}
r = ctx.active_object
assert c.mute
r.name = "Animator renamed rig"
r["Curl_index.L"] = 0.7
r.keyframe_insert(data_path='["Curl_index.L"]', frame=1)
r["Curl_index.L"] = 0.0
r.keyframe_insert(data_path='["Curl_index.L"]', frame=6)
ctx.scene.frame_set(1)
tip = src.pose.bones["左人指3"].tail.copy()
ctx.scene.frame_set(6)
assert (tip - src.pose.bones["左人指3"].tail).length > 0.005
test = scratch / "roundtrip.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(test))
bpy.ops.wm.open_mainfile(filepath=str(test), use_scripts=False)
ctx.scene.frame_set(1)
src = bpy.data.objects[name]
r = plugin.properties.rig_for(src)
assert r and r.name == "Animator renamed rig"
assert (tip - src.pose.bones["左人指3"].tail).length < 0.0002
assert all(p.custom_shape for p in r.pose.bones if p.name.startswith("MAR.C."))
ctx.scene.mar_settings.target = src
assert bpy.ops.mar.action(task="REMOVE") == {"FINISHED"}
assert not src.pose.bones["左膝"].constraints["Existing IK"].mute
assert not any(o.get("mar_widget") for o in bpy.data.objects)
addon_utils.disable("MMD_Auto_Rig", default_set=False)
assert not hasattr(bpy.types.Scene, "mar_settings")
print("PASS install, enable, keyframes, save, reopen, remove, IK restore, disable")
