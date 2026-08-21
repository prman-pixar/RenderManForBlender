import bpy
import os
from bpy.props import StringProperty, IntProperty, CollectionProperty, EnumProperty, BoolProperty
from bpy.types import PropertyGroup, UIList, Operator, Panel, Menu
from .rman_ui_base import CollectionPanel
from ..rfb_utils.draw_utils import _draw_ui_from_rman_config, draw_nodes_properties_ui, draw_node_properties_recursive, get_open_close_icon

class RENDER_PT_layer_renderman_overrides(CollectionPanel, Panel):
    bl_label = "Overrides"
    bl_context = "view_layer"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'

    @classmethod
    def poll(cls, context):
        rd = context.scene.render
        return rd.engine in {'PRMAN_RENDER'}

    def draw(self, context):      
        layout = self.layout
        active_layer = context.view_layer
        rm_rl = active_layer.rman_overrides

        col = layout.column()
        col.prop(rm_rl, "override")
        col = layout.column()
        col.enabled = rm_rl.override
        col.prop(rm_rl, "rman_material_override")        

        _draw_ui_from_rman_config('rman_properties_viewlayer_overrides', 'RENDER_PT_layer_renderman_overrides', context, layout, rm_rl)        



classes = [
    RENDER_PT_layer_renderman_overrides  
]

def register():
    from ..rfb_utils import register_utils

    register_utils.rman_register_classes(classes)

def unregister():

    from ..rfb_utils import register_utils

    register_utils.rman_unregister_classes(classes)               