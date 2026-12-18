from .rman_ui_base import _RManPanelHeader, CollectionPanel
import bpy
from bpy.types import Panel

class POINTCLOUD_PT_renderman_gaussian_splats(Panel, _RManPanelHeader):
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_label = "Gaussian Splats Attributes"
    bl_context = "data"

    @classmethod
    def poll(cls, context):
        if context.pointcloud:
            ptc_type = getattr(context.pointcloud, 'type', '')
            return ptc_type == 'GAUSSIAN_SPLAT'
        return False

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        rm = context.pointcloud.renderman
        layout.prop(rm, 'linearize')

classes = [
    POINTCLOUD_PT_renderman_gaussian_splats,
]

def register():
    from ..rfb_utils import register_utils

    register_utils.rman_register_classes(classes) 

def unregister():
    from ..rfb_utils import register_utils

    register_utils.rman_unregister_classes(classes)      