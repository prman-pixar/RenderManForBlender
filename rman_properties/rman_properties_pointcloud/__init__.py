from bpy.props import BoolProperty, PointerProperty

from ...rfb_logger import rfb_log

import bpy



class RendermanPointCloudSettings(bpy.types.PropertyGroup):

    def update_ptc(self, context):
        active = context.active_object
        active.update_tag(refresh={'DATA'})
    
    linearize: BoolProperty(
        name="Linearize",
        description="Apply the reverse sRGB transform to the gaussian splat colors.",
        default=True
    )    

classes = [
    RendermanPointCloudSettings
]

def register():

    from ...rfb_utils import register_utils

    register_utils.rman_register_classes(classes)

    bpy.types.PointCloud.renderman = PointerProperty(
        type=RendermanPointCloudSettings, name="Renderman PointCloud Settings")

def unregister(): 

    del bpy.types.PointCloud.renderman

    from ...rfb_utils import register_utils

    register_utils.rman_unregister_classes(classes)