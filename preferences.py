# ##### BEGIN MIT LICENSE BLOCK #####
#
# Copyright (c) 2015 - 2025 Pixar
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.
#
#
# ##### END MIT LICENSE BLOCK #####

from enum import Enum
import bpy
import sys
import subprocess
import os
from bpy.types import AddonPreferences
from bpy.props import CollectionProperty, BoolProperty, StringProperty, FloatProperty
from bpy.props import IntProperty, PointerProperty, EnumProperty, FloatVectorProperty

from .rfb_utils import envconfig_utils
from .rfb_utils import register_utils
from .rfb_utils.prefs_utils import _get_pyside6_status
from . import rfb_logger
from . import rfb_icons
from . import rman_constants

# Defaults for our preferences.
# Append to this dictionary whenever a new preference is added.
__DEFAULTS__ = {
    'rman_xpu_gpu_selection': -1,
    'rman_xpu_device': 'CPU',
    'rman_xpu_cpu_devices': [],
    'draw_panel_icon': True,
    'path_fallback_textures_path': os.path.join('<OUT>', 'textures'),        
    'path_fallback_textures_path_always': False,
    'rman_txmanager_backend': 'OpenImageIO',
    'rman_txmanager_keep_extension': True,
    'rman_txmanager_workers': 2,       
    'rman_txmanager_tex_extensions': 'tex tx txr ptx ptex ies',
    'rman_scene_version_padding': 3,
    'rman_scene_take_padding': 2,      
    'rman_scene_version_increment': 'MANUALLY',
    'rman_scene_take_increment': 'MANUALLY',
    'rman_logging_level': 'WARNING',     
    'rman_logging_file': '',       
    'rman_do_preview_renders': False,
    'rman_preview_renders_minSamples': 0,
    'rman_preview_renders_maxSamples': 1,
    'rman_preview_renders_pixelVariance': 0.15,
    'rman_viewport_draw_lights_textured': True,
    'rman_viewport_lights_draw_wireframe': True,
    'rman_viewport_draw_bucket': True,
    'rman_viewport_draw_progress': True,
    'rman_viewport_crop_color': (0.0, 0.498, 1.0, 1.0),       
    'rman_viewport_bucket_color': (0.0, 0.498, 1.0, 1.0), 
    'rman_viewport_progress_color': (0.0, 0.498, 1.0, 1.0),        
    'rman_editor': '',
    'rman_invert_light_linking': False,
    'rman_show_cycles_convert': False,
    'rman_render_nurbs_as_mesh': True,
    'rman_emit_default_params': False,
    'rman_show_advanced_params': False,      
    'rman_config_dir': "",
    'rman_viewport_refresh_rate': 0.01,
    'rman_solo_collapse_nodes': True,
    'rman_use_blend_dir_token': True,          
    'rman_ui_framework': "QT",
    'rpbConfigFile': '',
    'rpbUserLibraries': [],
    'rpbSelectedLibrary': '',
    'rpbSelectedCategory': '',
    'rpbSelectedPreset': '',
    'rpbStorageMode': 0,
    'rpbStorageKey': '',
    'rpbStoragePath': '',
    'rpbConvertToTex': 1,
    'rpbSwatchSize': 64,
    'rman_roz_logLevel': '3',     
    'rman_roz_grpcServer': True,  
    'rman_roz_webSocketServer': False,         
    'rman_roz_webSocketServer_Port': 0, 
    'rman_roz_stats_print_level': '1',
    'rman_enhance_zoom_factor': 5,
    'rman_parent_lightfilter': True,
    'rman_tractor_hostname': 'tractor-engine',
    'rman_tractor_port': 80,
    'rman_tractor_local_user': True,
    'rman_tractor_user': '',
    'rman_tractor_priority': 1.0,
    'rman_tractor_service': 'PixarRender',
    'rman_tractor_envkeys': '',
    'rman_tractor_after': '',
    'rman_tractor_crews': '',
    'rman_tractor_tier': '',
    'rman_tractor_projects': '',
    'rman_tractor_comment': '',
    'rman_tractor_metadata': '',
    'rman_tractor_whendone': '',
    'rman_tractor_whenerror': '',
    'rman_tractor_whenalways': '',
    'rman_tractor_dirmaps': [],
    'rman_single_node_view': True,
    'rman_show_no_connect_params': False,
}

PYSIDE_RESTART_REQUIRED = False

class RendermanPreferencePath(bpy.types.PropertyGroup):
    path: StringProperty(name="", subtype='DIR_PATH')

class PRMAN_OT_install_pyside6(bpy.types.Operator):
    bl_idname = "renderman.install_pyside6"
    bl_label = "Install PySide6"
    bl_description = "Install PySide6 into Blender's Python using pip. PySide is needed to use certain RenderMan UI apps like the preset browser. You may need to restart Blender after installing."

    def execute(self, context):
        import ensurepip

        # Bootstrap pip if needed
        try:
            ensurepip.bootstrap(upgrade=True)
        except Exception as e:
            self.report({'WARNING'}, f"ensurepip: {e}")

        # Install PySide6
        try:
            subprocess.check_output(
                [sys.executable, "-m", "pip", "install", "--user", "PySide6"],
                stderr=subprocess.STDOUT
            )
        except subprocess.CalledProcessError as e:
            self.report({'ERROR'}, f"pip install failed: {e.output.decode()}")
            return {'CANCELLED'}

        # Verify installation
        pystatus = _get_pyside6_status()
        if pystatus.found:
            self.report({'INFO'}, f"PySide6 {pystatus.version} installed successfully")
        else:
            self.report({'ERROR'}, "PySide6 install appeared to succeed but import failed")
            return {'CANCELLED'}

        return {'FINISHED'}
class PRMAN_OT_uninstall_pyside6(bpy.types.Operator):                                                                                                                                                                                                                
    bl_idname = "renderman.uninstall_pyside6"                                                                                                                                                                                                                        
    bl_label = "Uninstall PySide6"                                                                                                                                                                                                                                   
    bl_description = "Uninstall PySide6 from Blender's Python using pip"   

    def invoke(self, context, event):                                                                                                                                                                                                                                
        return context.window_manager.invoke_confirm(self, event)                                                                                                                                                                                               
                                                                                                                                                                                                                                                                    
    def execute(self, context): 
        global PYSIDE_RESTART_REQUIRED

        import shutil   
        import site

        packages = ["PySide6", "PySide6_Essentials", "PySide6_Addons", "shiboken6"]
        try:                                                                                                                                                                                                                                                         
            subprocess.check_output(                                                                                                                                                                                                                                 
                [sys.executable, "-m", "pip", "uninstall"] + packages + ["-y"],                                                                                                                                                                                      
                stderr=subprocess.STDOUT                                                                                                                                                                                                                             
            )                                         
                                                                                                                                                                                                                                            
        except subprocess.CalledProcessError as e:                                                                                                                                                                                                                   
            self.report({'ERROR'}, f"pip uninstall failed: {e.output.decode()}")                                                                                                                                                                                     
            return {'CANCELLED'}                                                                                                                                                                                                                                                     
                                                                                                                                                                                                                                                                            
        # Remove leftover directories
        for base in [os.path.join(sys.prefix, "lib", "python%d.%d" % sys.version_info[:2], "site-packages"),
                site.getusersitepackages()]:                                                                                                                                                                                                                            
            for pkg_dir in ["PySide6", "shiboken6"]:          
                leftover = os.path.join(base, pkg_dir)                                                                                                                                                                                                                       
                if os.path.isdir(leftover):                                                                                                                                                                                                                                  
                    shutil.rmtree(leftover)    

        # Purge cached modules so _get_pyside6_status() reports correctly                                                                                                                                                                                                    
        to_remove = [key for key in sys.modules if key.startswith(("PySide6", "shiboken6"))]                                                                                                                                                                                 
        for key in to_remove:                                                                                                                                                                                                                                                
            del sys.modules[key]
        
        self.report({'INFO'}, "PySide6 uninstalled successfully. Restart Blender")
        PYSIDE_RESTART_REQUIRED = True
                                                                                                                                                                                                                                                                    
        return {'FINISHED'}
class PRMAN_OT_add_dirmap(bpy.types.Operator):
    bl_idname = "renderman.add_dirmap"
    bl_label = "Add Dirmap"
    bl_description = "Add a new dirmap"
    
    def execute(self, context):
        addon = context.preferences.addons[__package__]
        prefs = addon.preferences
        dirmap = prefs.rman_tractor_dirmaps.add()
        
        return {'FINISHED'}
    
class PRMAN_OT_remove_dirmap(bpy.types.Operator):
    bl_idname = "renderman.remove_dirmap"
    bl_label = "Remove Dirmap"
    bl_description = "Remove a dirmap"
    
    index: IntProperty(
        default=0
    )

    def execute(self, context):
        addon = context.preferences.addons[__package__]
        prefs = addon.preferences        
        if self.properties.index < len(prefs.rman_tractor_dirmaps):
            prefs.rman_tractor_dirmaps.remove(self.properties.index)

        return {'FINISHED'}    

class RendermanDirMap(bpy.types.PropertyGroup):
    from_path: StringProperty(name="From", description="")
    to_path: StringProperty(name="To", description="")
    zone: EnumProperty(
        name="Zone",
        description="The zone that this dirmap should apply to. UNC is for Windows; NFS is for linux and macOS.",
        default="NFS",
        items=[('NFS', 'NFS', ''),
               ('UNC', 'UNC', '')
               ]
    )

class RendermanDeviceDesc(bpy.types.PropertyGroup):
    name: StringProperty(name="", default="")
    id: IntProperty(default=-1)
    version_major: IntProperty(default=0)
    version_minor: IntProperty(default=0)
    use: BoolProperty(name="Use", default=False)

def fix_path(self, key):
    if key in self and self[key].startswith('//'): 
        self[key] = os.path.abspath(bpy.path.abspath(self[key]))     

class RendermanPreferences(AddonPreferences):
    bl_idname = __package__
        
    def find_xpu_cpu_devices(self):
        # for now, there's only one CPU
        if len(self.rman_xpu_cpu_devices) < 1:
            device = self.rman_xpu_cpu_devices.add()
            device.name = "CPU 0"
            device.id = 0
            device.use = True

    def find_xpu_gpu_devices(self):
        try:
            import rman

            count = rman.pxrcore.GetGpgpuCount(rman.pxrcore.k_cuda)
            gpu_device_names = list()

            # try and add ones that we don't know about
            for i in range(count):
                desc = rman.pxrcore.GpgpuDescriptor()
                rman.pxrcore.GetGpgpuDescriptor(rman.pxrcore.k_cuda, i, desc)
                device_name = '(%d) %s' % (i, desc.name)
                gpu_device_names.append(device_name)

                found = False
                for device in self.rman_xpu_gpu_devices:
                    rfb_logger.rfb_log().debug("\tCheck %s" % device.name)
                    if device.name == device_name and device.version_major == desc.major and device.version_minor == desc.minor:
                        found = True
                        break

                if not found:
                    device = self.rman_xpu_gpu_devices.add()
                    device.name = device_name
                    device.version_major = desc.major
                    device.version_minor = desc.minor
                    device.id = i
                    device.use = False # default to xpucpu

            # now, try and remove devices that no longer exist
            name_list = [device.name for device in self.rman_xpu_gpu_devices]
            for nm in name_list:
                if nm not in gpu_device_names:
                    self.rman_xpu_gpu_devices.remove(self.rman_xpu_gpu_devices.find(nm))

        except Exception as e:
            rfb_logger.rfb_log().debug("Exception when getting GPU devices: %s" % str(e))
            pass

    def find_xpu_devices(self):
        self.find_xpu_cpu_devices()
        self.find_xpu_gpu_devices()


    # find the renderman options installed
    def find_installed_rendermans(self, context):
        options = [('NEWEST', 'Newest Version Installed',
                    'Automatically updates when new version installed. NB: If an RMANTREE environment variable is set, this will always take precedence.')]
        for vers, path in envconfig_utils.get_installed_rendermans():
            options.append((path, vers, path))
        return options

    rman_xpu_cpu_devices: bpy.props.CollectionProperty(type=RendermanDeviceDesc)
    rman_xpu_gpu_devices: bpy.props.CollectionProperty(type=RendermanDeviceDesc)

    def fill_gpu_devices(self, context):
        items = []
        items.append(('-1', 'None', ''))
        for device in self.rman_xpu_gpu_devices:
            items.append(('%d' % device.id, '%s' % (device.name), ''))
                  
        return items

    rman_xpu_gpu_selection: EnumProperty(name="GPU Device",
                                        items=fill_gpu_devices
                                        )

    rman_xpu_device: EnumProperty(name="Devices",
                                description="Select category",
                                items=[
                                    ("CPU", "CPU", ""),
                                    ("GPU", "GPU", "")
                                ]
                                )
    def reload_rmantree(self, context):
        envconfig_utils.reload_envconfig()

    rmantree_choice: EnumProperty(
        name='RenderMan Version to use',
        description='Leaving as "Newest" will automatically update when you install a new RenderMan version',
        # default='NEWEST',
        items=find_installed_rendermans,
        update=reload_rmantree        
    )

    rmantree_method: EnumProperty(
        name='RenderMan Location',
        description='''How RenderMan should be detected.  Most users should leave to "Detect". 
                    Users should restart Blender after making a change.
                    ''',
        items=[('ENV', 'Get From RMANTREE Environment Variable',
                'This will use the RMANTREE set in the enviornment variables'),
                ('DETECT', 'Choose From Installed', 
                '''This will scan for installed RenderMan locations to choose from.'''),
                ('MANUAL', 'Set Manually', 'Manually set the RenderMan installation (for expert users)')],
        default='ENV',
        update=reload_rmantree)

    path_rmantree: StringProperty(
        name="RMANTREE Path",
        description="Path to RenderMan Pro Server installation folder",
        subtype='DIR_PATH',
        default='',
        update=lambda s,c: fix_path(s, 'path_rmantree')
    )

    draw_panel_icon: BoolProperty(
        name="Draw Panel Icon",
        description="Draw an icon on RenderMan Panels",
        default=True)

    path_fallback_textures_path: StringProperty(
        name="Fallback Texture Path",
        description="Fallback path for textures, when the current directory is not writable",
        subtype='FILE_PATH',
        default=os.path.join('<OUT>', 'textures'),
        update=lambda s,c: fix_path(s, 'path_rmantree')
    )        

    path_fallback_textures_path_always: BoolProperty(
        name="Always Fallback",
        description="Always use the fallback texture path regardless",
        default=False)            

    rman_txmanager_backend: EnumProperty(
        name="Backend",
        description="Backend executable called by the texture manager. Select oiiotool to use OpenImageIO, select txmake for legacy backend.",
        items=[
            ("OpenImageIO", "OpenImageIO", ""),
            ("Legacy", "Legacy", ""),
        ],
        default="OpenImageIO",
    )

    rman_txmanager_keep_extension: BoolProperty(
        name='Keep original extension',
        default=True,
        description="If on, keep the original extension of the input image."
    )  

    rman_txmanager_workers: IntProperty(
        name='Number of processes',
        description="Number of txmake processes to launch in parallel. Default to 2 (assuming a typical 4-cores computer). You should only increase this if you have more than 8 physical cores.",
        default=2,
        min=1,max=32
    )  

    rman_txmanager_tex_extensions: StringProperty(
        name='Ignore Texture Extensions',
        description="Any file with one of these extensions will not be converted by the texture manager and used as-is. Entries should be space-delimited.",
        default='tex tx txr ptx ptex ies',
    )      

    rman_scene_version_padding: IntProperty(
        name="Version Padding",
        description="The number of zeros to pad the version token",
        default=3,
        min=1, max=4
    )
    rman_scene_take_padding: IntProperty(
        name="Take Padding",
        description="The number of zeros to pad the take token",
        default=2,
        min=1, max=4
    )    

    rman_scene_version_increment: EnumProperty(
        name="Increment Version",
        description="The version number can be set to automatically increment each time you render",
        items=[
            ('MANUALLY', 'Manually', ''),
            ('RENDER', 'On Render', ''),
            ('BATCH RENDER', 'On Batch Render', '')
        ],
        default='MANUALLY'
    )

    rman_scene_take_increment: EnumProperty(
        name="Increment Take",
        description="The take number can be set to automatically increment each time you render",
        items=[
            ('MANUALLY', 'Manually', ''),
            ('RENDER', 'On Render', ''),
            ('BATCH RENDER', 'On Batch Render', '')
        ],        
        default='MANUALLY'
    )    

    def update_rman_logging_level(self, context):
        level = rfb_logger.LOG_LEVELS[self.rman_logging_level]
        rfb_logger.set_logger_level(level)

    rman_logging_level: EnumProperty(
        name='Logging Level',
        description='''Log level verbosity. Advanced: Setting the RFB_LOG_LEVEL environment variable will override this preference. Requires a restart.
                    ''',
        items=[('CRITICAL', 'Critical', ''),
                ('ERROR', 'Error', ''),
                ('WARNING', 'Warning', ''),
                ('INFO', 'Info', ''),
                ('VERBOSE', 'Verbose', ''),
                ('DEBUG', 'Debug', ''),
        ],
        default='WARNING',
        update=update_rman_logging_level)

    rman_logging_file: StringProperty(
        name='Logging File',
        description='''A file to write logging to. This will always write at DEBUG level. Setting the RFB_LOG_FILE environment variable will override this preference. Requires a restart.''',
        default = '',
        subtype='FILE_PATH',
        update=lambda s,c: fix_path(s, 'rman_logging_file')
    )

    rman_do_preview_renders: BoolProperty(
        name="Render Previews",
        description="Enable rendering of material previews. This is considered a WIP.",
        default=False)

    rman_preview_renders_minSamples: IntProperty(
        name="Preview Min Samples",
        description="Minimum samples for preview renders",
        default=0,
        min=0, soft_max=4,
    )
    rman_preview_renders_maxSamples: IntProperty(
        name="Preview Max Samples",
        description="Maximum samples for preview renders",
        default=1,
        min=1, soft_max=4,
    )  
    rman_preview_renders_pixelVariance: FloatProperty(
        name="Pixel Variance",
        description="Maximum samples for preview renders",
        default=0.15,
        min=0.001, soft_max=0.5,
    )        

    rman_viewport_draw_lights_textured: BoolProperty(
        name="Draw Textured Lights",    
        description="Draw textured versions for RenderMan lights. This is automatically turned off when in IPR.",
        default=True
    )         

    rman_viewport_lights_draw_wireframe: BoolProperty(
        name="Draw Light Wireframes",    
        description="Draw the wireframe for RenderMan lights. Note, we still draw the wireframe when the light is selected, even if this is off.",
        default=True
    )             

    rman_viewport_draw_bucket: BoolProperty(
        name="Draw Bucket Marker",    
        description="Unchechk this if you do not want the bucket markers in the viewport",
        default=True
    )

    rman_viewport_draw_progress: BoolProperty(
        name="Draw Progress Bar",    
        description="Unchechk this if you do not want the progress bar in the viewport",
        default=True
    )    

    rman_viewport_crop_color: FloatVectorProperty(
        name="CropWindow Color",
        description="Color of the cropwindow border in the viewport when in IPR.",
        default=(0.0, 0.498, 1.0, 1.0), 
        size=4,
        subtype="COLOR")     

    rman_viewport_bucket_color: FloatVectorProperty(
        name="Bucket Marker Color",
        description="Color of the bucket markers in the viewport when in IPR.",
        default=(0.0, 0.498, 1.0, 1.0), 
        size=4,
        subtype="COLOR")  

    rman_viewport_progress_color: FloatVectorProperty(
        name="Progress Bar Color",
        description="Color of the progress bar in the viewport when in IPR.",
        default=(0.0, 0.498, 1.0, 1.0), 
        size=4,
        subtype="COLOR")                

    rman_editor: StringProperty(
        name="Editor",
        subtype='FILE_PATH',
        description="Text editor excutable you want to use to view RIB.",
        default="",
        update=lambda s,c: fix_path(s, 'rman_editor')
    )

    rman_invert_light_linking: BoolProperty(
        name="Invert Light Linking",
        default=False,
        description="Invert the behavior of light linking (only applies if UI framework is set to Native). Only objects linked to the light in the light linking editor will be illuminated. Changing this requires an IPR restart.",
    )    

    rman_show_cycles_convert: BoolProperty(
        name="Convert Cycles Nodes",
        default=False,
        description="Add convert Cycles Networks buttons to the material properties panel. N.B.: This isn't guaranteed to fully convert Cycles networks successfully. Also, because of differences in OSL implementations, converted networks may cause stability problems when rendering."

    )

    rman_render_nurbs_as_mesh: BoolProperty(
        name="NURBS as Mesh",
        default=True,
        description="Render all NURBS surfaces as meshes."
    )

    rman_emit_default_params: BoolProperty(
        name="Emit Default Params",
        default=False,
        description="Controls whether or not parameters that are not changed from their defaults should be emitted to RenderMan. Turning this on is only useful for debugging purposes."
    )

    rman_show_advanced_params: BoolProperty(
        name="Show Advanced",
        default=False,
        description="Show advanced preferences"
    )

    rman_config_dir: StringProperty(
        name="Config Directory",
        subtype='DIR_PATH',
        description="Path to JSON configuration files. Requires a restart.",
        default="",
        update=lambda s,c: fix_path(s, 'rman_config_dir')
    )    

    rman_viewport_refresh_rate: FloatProperty(
        name="Viewport Refresh Rate",
        description="The number of seconds to wait before the viewport refreshes during IPR.",
        default=0.01,
        precision=6,
        min=0.000001,
        max=0.1
    )    

    rman_solo_collapse_nodes: BoolProperty(
        name="Collapse Non-Solo Nodes",
        default=True,
        description="If on, when soloing a node, all other nodes in the network will be collapsed."
    )    

    rman_use_blend_dir_token: BoolProperty(
        name="Use blend_dir token",
        default=True,
        description="For relative file paths, we add a <blend_dir> token to the path to represent the path where the current blend file is in. Turning this off will use the real path instead"
    )        

    rman_ui_framework: EnumProperty(
        name="UI Framework",
        default="QT",
        description="Which UI framework to use. Changes to this requires a restart. NOTE: QT requires PySide6 to be installed.",
        items=[('NATIVE', 'Native', ''),
                ("QT", "Qt", '')
            ]
    )

    rman_show_wip_qt: BoolProperty(
        name="Show WIP UI",
        default=False,
        description="Show WIP Qt UI. Not all of our UI have been completely converted to Qt. Turn this option off to go back to the native version, even if UI Framework is set to Qt."
    )

    # For the preset browser
    rpbConfigFile: StringProperty(default='')
    rpbUserLibraries: CollectionProperty(type=RendermanPreferencePath)
    rpbSelectedLibrary: StringProperty(default='')
    rpbSelectedCategory: StringProperty(default='')
    rpbSelectedPreset: StringProperty(default='')
    rpbStorageMode: IntProperty(default=0)
    rpbStorageKey: StringProperty(default='')
    rpbStoragePath: StringProperty(default='')
    rpbConvertToTex: IntProperty(default=1)    
    rpbSwatchSize: IntProperty(default=64)

    def update_stats_config(self, context):
        bpy.ops.renderman.update_stats_config('INVOKE_DEFAULT')

    # For roz stats
    rman_roz_logLevel: EnumProperty(
                        name="Log Level",
                        default='3',        
                        items=[('0', 'None', ''),
                                ('1', 'Severe', ''),
                                ('2', 'Error', ''),
                                ('3', 'Warning', ''),
                                ('4', 'Info', ''),
                                ('5', 'Debug', ''),
                            ],
                        description="Change the logging level for the live statistics system.",
                        update=update_stats_config
                        )
    rman_roz_grpcServer: BoolProperty(name="Send Stats to 'it' HUD", default=True, 
                                        description="(DEPRECATED) Turn this off if you don't want stats to be sent to the 'it' HUD.",
                                        update=update_stats_config)
    rman_roz_webSocketServer: BoolProperty(name="Enable Live Stats", default=False, 
                                        description="(DEPRECATED) Turning this off will disable the live statistics system in RfB.",
                                        update=update_stats_config)
    rman_roz_liveStatsEnabled: BoolProperty(name="Enable Live Stats", default=True, 
                                        description="Turning this off will disable the live statistics system in RfB.",
                                        update=update_stats_config)                                        
    rman_roz_webSocketServer_Port: IntProperty(name="Port", default=0, 
                                        min=0,
                                        description="Port number of the live stats server to use. Setting to 0 will randomly select an open port.",
                                        update=update_stats_config)      

    rman_roz_stats_print_level: EnumProperty(
                    name="Stats Print Level",
                    default = '1',
                    items=[('0', 'None', ''),
                            ('1', 'Basic', ''),
                            ('2', 'Moderate', ''),
                            ('3', 'Most', ''),
                            ('4', 'All', ''),
                        ],
                    description="How much live stats to print in the viewport",
                    update=update_stats_config
    )

    rman_enhance_zoom_factor: IntProperty(
        name="Enhance Zoom Factor",
        description="How much to zoom in when using the Enhance operator",
        default=5,
        min=2,
        max=10
    )    

    rman_parent_lightfilter: BoolProperty(
        name="Parent Filter to Light",
        default=True,
        description="If on, and a light is selected, attaching a light filter will parent the light filter to the selected light."
    )                      

    # Tractor preferences
    rman_tractor_hostname: StringProperty(
        name="Hostname",
        default="tractor-engine",
        description="Hostname of the Tractor engine to use to submit batch render jobs"
    )               

    rman_tractor_port: IntProperty(
        name="Port",
        default=80,
        description="Port number that the Tractor engine is listening on"
    )

    rman_tractor_local_user: BoolProperty(
        name="Use Local User",
        default=True,
        description="Use the current logged in user to submit the tractor job"
    )

    rman_tractor_user: StringProperty(
        name="Username",
        default="",
        description="Username to use to submit the tractor job"
    )

    rman_tractor_priority: FloatProperty(
        name="Priority",
        default=1.0,
        description="Priority of your job"
    )

    rman_tractor_service: StringProperty(
        name="Service",
        default="PixarRender",
        description="Service keys for your job"
    )

    rman_tractor_envkeys: StringProperty(
        name="Environment Keys",
        default="",
        description="Multiple keys can be specified and should be space separated.",
    )

    rman_tractor_after: StringProperty(
        name="After",
        default="",
        description="Delay start of job processing until given time\nFormat: MONTH/DAY HOUR:MINUTES\nEx: 11/24 13:45"
    )

    rman_tractor_crews: StringProperty(
        name="Crews",
        default="",
        description="List of crews. See 'Crews' in the Tractor documentation",
    )

    rman_tractor_tier: StringProperty(
        name="Tier",
        default="",
        description="Dispatching tier that the job belongs to. See 'Scheduling Modes' in the Tractor documentation"
    )

    rman_tractor_projects: StringProperty(
        name="Projects",
        default="",
        description="Dispatching tier that the job belongs to. See 'Limits Configuration' in the Tractor documentation"
    )

    rman_tractor_comment: StringProperty(
        name="Comments",
        default="",
        description="Additional comment about the job."
    )

    rman_tractor_metadata: StringProperty(
        name="Meta Data",
        default="",
        description= "Meta data to add to the job."
    )

    rman_tractor_whendone: StringProperty(
        name='When Done Command',
        default='',
        description="Command to run when job completes withour error."
    )

    rman_tractor_whenerror: StringProperty(
        name='When Error Command', 
        default='',
        description="Command to run if there is an error executing the job."
    )

    rman_tractor_whenalways: StringProperty( 
        name='When Always Command',
        default='',
        description="Command to run regardless if job completes with or without errors."
    )

    rman_tractor_dirmaps: bpy.props.CollectionProperty(type=RendermanDirMap)

    rman_single_node_view: BoolProperty(
        name='Single Node View',
        default=True,
        description="If enabled, the Material tab will only show the current selected node, rather than embedding all of the connected nodes."
    )

    rman_show_no_connect_params: BoolProperty(
        name='Show Non Connectable Params',
        default=False,
        description="If enabled, show non-connectable parameters for nodes in the shader editor graph. You can always view these in the Node tab on the right, in the shader graph"
    )

    def draw_xpu_devices(self, context, layout):
        if self.rman_xpu_device == 'CPU':
            device = self.rman_xpu_cpu_devices[0]
            layout.prop(device, 'use', text='%s' % device.name)
        else:
            if len(self.rman_xpu_gpu_devices) < 1:
                layout.label(text="No compatible GPU devices found.", icon='INFO')
            else:
                for device in self.rman_xpu_gpu_devices:
                    layout.prop(device, 'use', text='%s (%d.%d)' % (device.name, device.version_major, device.version_minor))               

    def draw(self, context):
        self.layout.use_property_split = True
        self.layout.use_property_decorate = False        
        layout = self.layout

        rman_r_icon = rfb_icons.get_icon("rman_blender")

        row = layout.row()
        row.use_property_split = False
        col = row.column()
        col.prop(self, 'rmantree_method')

        rman_env = envconfig_utils.envconfig()
        if self.rmantree_method == 'MANUAL':
            col.prop(self, "path_rmantree")
            if rman_env.load_error: # is None:
                row = layout.row()
                row.alert = True
                row.label(text=rman_env.load_error_message, icon='ERROR')
                return
        else:
            if self.rmantree_method == 'DETECT':  
                col.prop(self, 'rmantree_choice')
            if rman_env.load_error_message !="" :
                row = layout.row()
                row.alert = True
                row.label(text=rman_env.load_error_message, icon='ERROR')
                if rman_env.load_error:
                    return                
            col.label(text="RMANTREE: %s" % rman_env.rmantree) 

        # UI Framework
        row = layout.row()
        row.label(text='UI Framework', icon_value=rman_r_icon.icon_id)
        row = layout.row()
        col = row.column()                      
        col.prop(self, 'rman_ui_framework')
        if self.rman_ui_framework == "QT":            
            row = layout.row()
            col = row.column()
            col = row.column()     
            box = col.box()
            pystatus = None
            if PYSIDE_RESTART_REQUIRED:
                box.label(text="PySide6: Restart Blender to complete removal.", icon='FILE_REFRESH')
            else:                
                pystatus = _get_pyside6_status()    
                if pystatus.found:        
                    box.label(text=f"PySide6: {pystatus.version} (from {pystatus.source})", icon='CHECKMARK')   
                    box.label(text=f"({pystatus.path})")
                    if pystatus.source == "User":
                        box.operator("renderman.uninstall_pyside6")                                                                                                                                   
                else:
                    box.label(text="PySide6: Not installed", icon='ERROR')
                    box.operator("renderman.install_pyside6")                                                                                                                                                                                                                             

        #if self.rman_ui_framework == "QT" and pystatus and pystatus.found:
        #    col.prop(self, 'rman_show_wip_qt')
            
        # Behavior Prefs
        row = layout.row()
        row.label(text='Behavior', icon_value=rman_r_icon.icon_id)
        row = layout.row()
        col = row.column()
        #col.prop(self, 'rman_do_preview_renders')  
        col.prop(self, 'rman_render_nurbs_as_mesh')
        col.prop(self, 'rman_show_cycles_convert')     
        col.prop(self, 'rman_emit_default_params')    
        # col.prop(self, 'rman_invert_light_linking')
        col.prop(self, 'rman_solo_collapse_nodes')
        col.prop(self, 'rman_use_blend_dir_token')
        col.prop(self, 'rman_parent_lightfilter')
        col.prop(self, 'rman_editor')      
        col.prop(self, 'rman_enhance_zoom_factor')
        col.prop(self, 'rman_show_no_connect_params')

        # XPU Prefs
        if rman_constants.RFB_PLATFORM != "macOS" and rman_env.has_xpu_license:
            row = layout.row()
            row.label(text='XPU', icon_value=rman_r_icon.icon_id)
            row = layout.row()
            row.use_property_split = False
            row.prop(self, 'rman_xpu_device', expand=True)
            row = layout.row()
            row.use_property_split = False
            self.find_xpu_devices()
            col = row.column()      
            box = col.box()  
            self.draw_xpu_devices(context, box)

        # Workspace
        row = layout.row()
        row.label(text='Workspace', icon_value=rman_r_icon.icon_id)
        row = layout.row()
        col = row.column()
        col.prop(self, "rman_scene_version_padding")
        col.prop(self, "rman_scene_take_padding")
        col.prop(self, "rman_scene_version_increment")
        col.prop(self, "rman_scene_take_increment")

        # TxManager
        row = layout.row()
        row.label(text='Texture Manager', icon_value=rman_r_icon.icon_id)
        row = layout.row()
        col = row.column()
        col.prop(self, 'path_fallback_textures_path')
        col.prop(self, 'path_fallback_textures_path_always')
        col.prop(self, "rman_txmanager_backend")
        col.prop(self, "rman_txmanager_workers")
        col.prop(self, "rman_txmanager_keep_extension")
        col.prop(self, "rman_txmanager_tex_extensions")

        # UI Prefs
        row = layout.row()
        row.label(text='UI', icon_value=rman_r_icon.icon_id)
        row = layout.row()
        col = row.column()
        col.prop(self, 'rman_viewport_draw_lights_textured')
        col.prop(self, 'rman_viewport_lights_draw_wireframe')
        col.prop(self, 'rman_viewport_crop_color')
        col.prop(self, 'rman_viewport_draw_bucket')
        if self.rman_viewport_draw_bucket:
            col.prop(self, 'rman_viewport_bucket_color')   
        col.prop(self, 'rman_viewport_draw_progress')
        if self.rman_viewport_draw_progress:
            col.prop(self, 'rman_viewport_progress_color')                
        col.prop(self, 'draw_panel_icon')
        col.prop(self, 'rman_single_node_view')        

        # Logging
        row = layout.row()
        row.label(text='Logging', icon_value=rman_r_icon.icon_id)
        row = layout.row()
        col = row.column()
        col.prop(self, 'rman_logging_level')
        col.prop(self, 'rman_logging_file')

        # Batch Rendering
        row = layout.row()
        row.label(text='Batch Rendering', icon_value=rman_r_icon.icon_id)
        row = layout.row()
        col = row.column()        
        col.prop(self, 'rman_tractor_hostname')
        col.prop(self, 'rman_tractor_port')
        col.prop(self, 'rman_tractor_local_user')
        if not self.rman_tractor_local_user:
            col.prop(self, 'rman_tractor_user')
        col.prop(self, 'rman_tractor_priority')
        col.prop(self, 'rman_tractor_service')
        col.prop(self, 'rman_tractor_envkeys')
        col.prop(self, 'rman_tractor_after')
        col.prop(self, 'rman_tractor_crews')
        col.prop(self, 'rman_tractor_tier')
        col.prop(self, 'rman_tractor_projects')
        col.prop(self, 'rman_tractor_comment')
        col.prop(self, 'rman_tractor_metadata')
        col.prop(self, 'rman_tractor_whendone')
        col.prop(self, 'rman_tractor_whenerror')
        col.prop(self, 'rman_tractor_whenalways')

        row = layout.row()
        row.label(text='Directory Maps')
        row = layout.row()
        col = row.column()   
        col.operator('renderman.add_dirmap', text='+')
        for i, dirmap in enumerate(self.rman_tractor_dirmaps):
            dirmap_row = col.row()
            dirmap_row.use_property_split = False
            dirmap_row.use_property_decorate = True             
            dirmap_row.prop(dirmap, 'from_path')
            dirmap_row.prop(dirmap, 'to_path')
            dirmap_row.prop(dirmap, 'zone')
            op = dirmap_row.operator('renderman.remove_dirmap', text='X')
            op.index = i

        # Advanced
        row = layout.row()      
        row.use_property_split = False
        row.use_property_decorate = True          
        row.prop(self, 'rman_show_advanced_params')              

        row = layout.row()
        col = row.column() 
        ui_open = getattr(self, 'rman_show_advanced_params')
        if ui_open:
            col.label(text='Live Statistics', icon_value=rman_r_icon.icon_id)
            row = col.row()
            col = row.column()
            col.prop(self, 'rman_roz_logLevel')  
            col.prop(self, 'rman_roz_webSocketServer_Port', slider=False)
            col.prop(self, 'rman_roz_stats_print_level')
            
            row = layout.row()
            col = row.column()
            col.label(text='Other', icon_value=rman_r_icon.icon_id)

            col.prop(self, 'rman_viewport_refresh_rate')  
            col.prop(self, 'rman_config_dir')   
            if self.rman_do_preview_renders:
                col.prop(self, 'rman_preview_renders_minSamples')
                col.prop(self, 'rman_preview_renders_maxSamples')
                col.prop(self, 'rman_preview_renders_pixelVariance') 

classes = [
    RendermanPreferencePath,
    RendermanDeviceDesc,
    PRMAN_OT_add_dirmap,
    PRMAN_OT_remove_dirmap,
    RendermanDirMap,
    RendermanPreferences,
    PRMAN_OT_install_pyside6,
    PRMAN_OT_uninstall_pyside6
]

def register():
    register_utils.rman_register_classes(classes)
    
def unregister():
    register_utils.rman_unregister_classes(classes)

