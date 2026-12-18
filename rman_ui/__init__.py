from . import rman_ui_base
from . import rman_ui_txmanager
from . import rman_ui_aovs
from . import rman_ui_viewport
from . import rman_ui_light_handlers
from . import rman_ui_render_panels
from . import rman_ui_object_panels
from . import rman_ui_mesh_panels
from . import rman_ui_curve_panels
from . import rman_ui_material_panels
from . import rman_ui_scene_panels
from . import rman_ui_world_panels
from . import rman_ui_camera_panels
from . import rman_ui_particles_panels
from . import rman_ui_header_panels
from . import rman_ui_view3d_panels
from . import rman_ui_blender_panels
from . import rman_ui_view3d_menus
from . import rman_ui_texteditor
from . import rman_ui_output_panels
from . import rman_ui_node_category_menus
from . import rman_ui_volume_panels
from . import rman_ui_viewlayer_panels
from . import rman_ui_pointcloud_panels

def register():
    rman_ui_base.register()
    rman_ui_txmanager.register()
    rman_ui_aovs.register()
    rman_ui_viewport.register()
    rman_ui_light_handlers.register()
    rman_ui_render_panels.register()
    rman_ui_object_panels.register()
    rman_ui_mesh_panels.register()
    rman_ui_curve_panels.register()
    rman_ui_material_panels.register()
    rman_ui_scene_panels.register()
    rman_ui_world_panels.register()
    rman_ui_camera_panels.register()
    rman_ui_particles_panels.register()
    rman_ui_header_panels.register()
    rman_ui_view3d_panels.register()
    rman_ui_blender_panels.register()
    rman_ui_view3d_menus.register()
    rman_ui_texteditor.register()
    rman_ui_output_panels.register()
    rman_ui_node_category_menus.register()
    rman_ui_volume_panels.register()
    rman_ui_viewlayer_panels.register()
    rman_ui_pointcloud_panels.register()

def unregister():
    rman_ui_base.unregister()
    rman_ui_txmanager.unregister()
    rman_ui_aovs.unregister()
    rman_ui_viewport.unregister()
    rman_ui_light_handlers.unregister()
    rman_ui_render_panels.unregister()
    rman_ui_object_panels.unregister()
    rman_ui_mesh_panels.unregister()
    rman_ui_curve_panels.unregister()
    rman_ui_material_panels.unregister()
    rman_ui_scene_panels.unregister()
    rman_ui_world_panels.unregister()
    rman_ui_camera_panels.unregister()
    rman_ui_particles_panels.unregister()
    rman_ui_header_panels.unregister()
    rman_ui_view3d_panels.unregister()
    rman_ui_blender_panels.unregister()
    rman_ui_view3d_menus.unregister()
    rman_ui_texteditor.unregister()
    rman_ui_output_panels.unregister()
    rman_ui_node_category_menus.unregister()
    rman_ui_volume_panels.unregister()
    rman_ui_viewlayer_panels.unregister()
    rman_ui_pointcloud_panels.unregister()