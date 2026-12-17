import sys
from pathlib import Path

import bpy

sys.dont_write_bytecode = True
if not bpy.app.background:
    raise RuntimeError("Background process only")
folder = Path(__file__).resolve().parent
sys.path[:0] = [str(folder.parent), str(folder)]
import fixture
import MMD_Auto_Rig as mar

mar.register()
ctx = bpy.context
s = ctx.scene.mar_settings
src = fixture.make()
icons = set(bpy.types.UILayout.bl_rna.functions["operator"].parameters["icon"].enum_items.keys())


class Layout:
    def __init__(self):
        self.layout = self

    def item(self, *args, **kwargs):
        if "icon" in kwargs:
            assert kwargs["icon"] in icons, kwargs["icon"]
        return self

    box = label = column = row = separator = operator = item

    def prop(self, obj, key, **kw):
        obj.path_resolve(key, False)

    def prop_search(self, obj, key, data, coll, **kw):
        assert hasattr(obj, key)
        assert hasattr(data, coll)


mock = Layout()


def draw():
    mar.ui.MAR_PT_main.draw(mock, ctx)
    if mar.ui.MAR_PT_mapping.poll(ctx):
        for page in ("BODY", "L", "R", "FL", "FR", "MISSING", "EXTRA"):
            s.page = page
            s.inspect_bone = "Hair.L"
            mar.ui.MAR_PT_mapping.draw(mock, ctx)


draw()
s.preset = "BASIC"
for task in ("SCAN", "CHECK", "GENERATE", "IK", "FINGERS", "RESET", "REMOVE"):
    assert bpy.ops.mar.action(task=task) == {"FINISHED"}
    draw()
mar.unregister()
print("PANEL RNA PASS", bpy.app.version_string)
