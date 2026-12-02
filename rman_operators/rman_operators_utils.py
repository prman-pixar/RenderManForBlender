from ..rfb_logger import rfb_log
from ..rfb_logger import LOG_LEVELS, RFB_LOG_LEVEL
from ..rfb_utils import shadergraph_utils
from ..rfb_utils import string_utils
from ..rfb_utils import texture_utils
from ..rfb_utils import filepath_utils
from ..rfb_utils import object_utils
from ..rfb_utils import upgrade_utils
from ..rfb_utils import scene_utils
from ..rfb_utils.envconfig_utils import envconfig
from .. import rman_constants
from bpy.types import Operator
from bpy.props import StringProperty, FloatProperty, BoolProperty, EnumProperty
import os
import zipfile
import bpy
import shutil
import time

class PRMAN_OT_Renderman_Upgrade_Scene(Operator):
    """An operator to upgrade the scene to the current version of RenderMan."""

    bl_idname = "renderman.upgrade_scene"
    bl_label = "Upgrade Scene"
    bl_description = "Upgrade your scene to the current version"
    bl_options = {'INTERNAL'}
  
    @classmethod
    def poll(cls, context):
        if context.engine != "PRMAN_RENDER":
            return False

        scene = context.scene
        version = scene.renderman.renderman_version
        if version == '':
            return True
        
        if version < rman_constants.RMAN_SUPPORTED_VERSION_STRING:
            return True
            
        return False

    def execute(self, context):
        upgrade_utils.upgrade_scene(None)
        return {'FINISHED'}

class PRMAN_OT_Renderman_Package(Operator):
    """An operator to create a zip archive of the current scene."""

    bl_idname = "renderman.scene_package"
    bl_label = "Package Scene"
    bl_description = "Package your scene including textures into a zip file. The directory you choose should be empty."
    bl_options = {'INTERNAL'}

    directory: StringProperty(subtype='FILE_PATH')
    filepath: StringProperty(
        subtype="FILE_PATH")

    filename: StringProperty(
        subtype="FILE_NAME",
        default="")

    filter_glob: StringProperty(
        default="*.zip",
        options={'HIDDEN'},
        )     
    
    include_blendfile: BoolProperty(
        default=True,
        name="Include Blend File"
    )

    include_disgust: BoolProperty(
        default=False,
        name="Include Debug Log",
        description="Include the debug log, if present, with your package. See Debug Logging option help in the Render properties tab for more information"
    )              
    
    use_tex: BoolProperty(
        name="Use RenderMan Textures",
        default=False,
        description="Substitute all textures with the .tex version in the paths before packaging"
    )

    @classmethod
    def poll(cls, context):
        return context.engine == "PRMAN_RENDER"
    
    def is_blender_install_path(self, filepath):
        blender_binary = bpy.app.binary_path
        bpath = os.path.normpath(os.path.dirname(blender_binary))
        return bpy.path.is_subdir(filepath, bpath)

    def execute(self, context):

        if not os.access(self.directory, os.W_OK):
            self.report({"ERROR"}, "Directory is not writable")
            return {'FINISHED'}

        if not bpy.data.is_saved:            
            self.report({"ERROR"}, "Scene not saved yet.")
            return {'FINISHED'}
        
        # check if the directory is not empty
        with os.scandir(self.directory) as f:
            if any(f):
                self.report({"ERROR"}, "The selected directory is not empty")
                return {'FINISHED'}            

        try:
            z = zipfile.ZipFile(self.filepath, mode='w', compression=zipfile.ZIP_DEFLATED)
        except RuntimeError:
            # use default
            z = zipfile.ZipFile(self.filepath, mode='w')

        bl_scene_file = bpy.data.filepath

        remove_files = list()
        remove_dirs = list()

        bl_original_filepath = os.path.dirname(bl_scene_file)
        bl_filename = os.path.basename(bl_scene_file)
        bl_filepath = os.path.join(self.directory, bl_filename)        

        # deal with libraries
        # bpy.ops.file.pack_libraries() # comment out for now. May need it later on.
        if self.properties.include_blendfile:
            for lib in bpy.data.libraries:
                real_path = filepath_utils.get_real_path(lib.filepath)
                if not lib.filepath.startswith('//'):
                    self.report({'ERROR'}, "We currently only support library files that are relative to the main Blend scene.")
                    z.close()
                    try:
                        os.remove(self.filepath)
                    except:
                        rfb_log().debug("Cannot remove: %s" % self.filepath)
                        pass
                    return {'FINISHED'}
                if self.is_blender_install_path(real_path):
                    # we need to do something slightly different
                    # for library files coming from Blender's install directory
                    subdir = os.path.join('blender_libs')
                    lib_file = os.path.basename(real_path)
                    libpath = os.path.join('//', '.', subdir, lib_file)
                    lib.filepath = libpath
                    dst_path = os.path.join(self.directory, subdir)
                    if not os.path.exists(dst_path):
                        os.mkdir(dst_path)
                    if dst_path not in remove_dirs:
                        remove_dirs.append(dst_path)
                    shutil.copy(real_path, dst_path)
                else:
                    subdir = os.path.dirname(lib.filepath).replace('//', '', 1)
                    dst_path = os.path.join(self.directory, subdir)
                    shutil.copytree(os.path.dirname(real_path), dst_path)

            # get all directories and files that were copied from the libraries
            for root, dirnames, files in os.walk(self.directory):
                for d in dirnames:
                    dst_path = os.path.join(root, d)
                    if dst_path == self.directory:
                        continue
                    if dst_path not in remove_dirs:
                        remove_dirs.append(dst_path)        
                for f in files:
                    fpath = os.path.relpath(os.path.join(root, f), self.directory)
                    diskpath = os.path.join(root, f)
                    if diskpath == self.filepath:
                        continue                
                    if diskpath not in remove_files:
                        z.write(diskpath, arcname=fpath)
                        remove_files.append(diskpath)                      

        # textures
        texture_dir = os.path.join(self.directory, 'textures')
        os.mkdir(os.path.join(texture_dir))
        remove_dirs.append(texture_dir)

        # assets
        assets_dir = os.path.join(self.directory, 'assets')
        os.mkdir(os.path.join(assets_dir))
        remove_dirs.append(assets_dir)

        # osl shaders
        shaders_dir = os.path.join(self.directory, 'shaders')
        os.mkdir(os.path.join(shaders_dir))
        remove_dirs.append(shaders_dir)     

        # check for OCIO
        OCIO = envconfig().getenv('OCIO', default=None)
        if OCIO and envconfig().rmantree not in OCIO:
            ocio_config_file = os.environ['OCIO']
            ocio_config_path = os.path.dirname(ocio_config_file)
            ocio_assets_dir = os.path.join(assets_dir, 'ocio', os.path.basename(ocio_config_path))
            shutil.copytree(ocio_config_path, ocio_assets_dir)
            for root, dirnames, files in os.walk(ocio_assets_dir):
                for d in dirnames:
                    dst_path = os.path.join(root, d)
                    if dst_path not in remove_dirs:
                        remove_dirs.append(dst_path)        
                for f in files:
                    fpath = os.path.relpath(os.path.join(root, f), self.directory)
                    diskpath = os.path.join(root, f)             
                    if diskpath not in remove_files:
                        z.write(diskpath, arcname=fpath)
                        remove_files.append(diskpath)            

        # re-parse the scene and make sure all textures have been txmake'd
        texture_utils.get_txmanager().txmanager.flush_queue()
        texture_utils.parse_scene_for_textures(bl_scene=context.scene)
        texture_utils.get_txmanager().txmake_all(blocking=True)
        # for some reason, blocking doesn't seem to work? Just loop for now until we're done
        while not texture_utils.get_txmanager().txmanager.all_textures_available():
            time.sleep(0.1)

        for item in context.scene.rman_txmgr_list:
            txfile = texture_utils.get_txmanager().txmanager.get_txfile_from_id(item.nodeID)
            if not txfile:
                continue
            for fpath, txitem in txfile.tex_dict.items():
                bfile = os.path.basename(fpath)
                diskpath = os.path.join(texture_dir, bfile)
                if not os.path.exists(diskpath):
                    shutil.copy2(fpath, diskpath)
                    z.write(diskpath, arcname=os.path.join('textures', bfile))
                    remove_files.append(diskpath)
                # Check if .tex already copied - agentyRANCH
                # - when .tex directly specified in texture
                if fpath == txitem.outfile:
                    continue
                bfile = os.path.basename(txitem.outfile)
                diskpath = os.path.join(texture_dir, bfile)
                if not os.path.exists(diskpath):
                    shutil.copy2(txitem.outfile, diskpath)
                    z.write(diskpath, arcname=os.path.join('textures', bfile))
                    remove_files.append(diskpath)
                  
        token_dict = {'blender': bl_filename, 'blend_dir': self.directory}
        for node in shadergraph_utils.get_all_shading_nodes():
            if node.bl_label == 'PxrOSL' and getattr(node, "codetypeswitch") == "EXT":
                osl_path = string_utils.expand_string(getattr(node, 'shadercode'))
                osl_path = filepath_utils.get_real_path(osl_path)
                FileName = os.path.basename(osl_path)

                diskpath = os.path.join(shaders_dir, FileName)
                shutil.copyfile(osl_path, diskpath)
                setattr(node, 'shadercode', os.path.join('<blend_dir>', 'shaders', FileName))
                z.write(diskpath, arcname=os.path.join('shaders', FileName))
                remove_files.append(diskpath)                

            for prop_name, meta in node.prop_meta.items():
                param_type = meta['renderman_type']
                if param_type != 'string':
                    continue
                if shadergraph_utils.is_texture_property(prop_name, meta):
                    prop = getattr(node, prop_name)
                    if prop != '':
                        prop = os.path.basename(prop)
                        colorspace_nm = '%s_colorspace' % prop_name
                        colorspace = getattr(node, colorspace_nm, None)                        
                        if self.use_tex:
                            ob = scene_utils.find_node_owner(node, context)
                            txfile = texture_utils.get_txmanager().get_txfile(node, prop_name, ob=ob)  
                            if txfile:
                                if colorspace and not txfile.source_is_tex():
                                    # check the colorspace
                                    params = txfile.params.as_dict()   
                                    texture_utils.update_txfile_colorspace(txfile, colorspace, blocking=True)                           
                                texpath = txfile.get_output_texture()
                                texpath = string_utils.expand_string(texpath, asFilePath=None) 
                                texfile = os.path.basename(texpath)
                                texfile_full = os.path.join('<blend_dir>', 'textures', texfile)
                                node[prop_name] = texfile_full
                                setattr(node, prop_name, texfile_full)
                                
                                # double check the tex file has been copied. 
                                diskpath = os.path.join(texture_dir, texfile)
                                if not os.path.exists(diskpath):
                                    shutil.copy2(texpath, diskpath)
                                    z.write(diskpath, arcname=os.path.join('textures', texfile))
                                    remove_files.append(diskpath)                                

                                continue

                        texfile_full = os.path.join('<blend_dir>', 'textures', prop)
                        node[prop_name] = texfile_full
                        setattr(node, prop_name, texfile_full)

                        if colorspace:
                            # we need to set the colorspace again, since we've changed the path to the texture
                            setattr(node, colorspace_nm, colorspace)                        
                else:
                    prop = getattr(node, prop_name)
                    val = string_utils.expand_string(prop)
                    if os.path.exists(val):
                        bfile = os.path.basename(val)
                        diskpath = os.path.join(assets_dir, bfile)
                        setattr(node, prop_name, os.path.join('<blend_dir>', 'assets', bfile))
                        # Check if file already copied - agentyRANCH
                        #(avoid z.write creating multiple instances of same file) 
                        if os.path.exists(diskpath):
                            continue
                        shutil.copyfile(val, diskpath)
                        z.write(diskpath, arcname=os.path.join('assets', bfile))
                        remove_files.append(diskpath)

        # volumes
        for db in bpy.data.volumes:
            filepath = filepath_utils.get_real_path(db.filepath)
            files = []
            if db.is_sequence:
                # this is a sequence
                # loop through all frames and use depsgraph to get filename(s) used
                cur_frame = bpy.context.scene.frame_current
                offset = 1
                if db.frame_offset != 0:
                    offset = db.frame_offset+1
                for i in range(db.frame_start, db.frame_duration+1, offset):
                    bpy.context.scene.frame_set(i)
                    depsgraph = context.evaluated_depsgraph_get()
                    grids = db.evaluated_get(depsgraph).grids
                    fpath = filepath_utils.get_real_path(grids.frame_filepath)
                    files.append(fpath)
                bpy.context.scene.frame_set(cur_frame)
            else:
                files.append(filepath)

            for openvdb_file in files:
                if os.path.exists(openvdb_file):
                    bfile = os.path.basename(openvdb_file)
                    diskpath = os.path.join(assets_dir, bfile)
                    shutil.copyfile(openvdb_file, diskpath)      
                    #setattr(db, 'filepath', '//./assets/%s' % bfile)  - agentyRANCH
                    setattr(db, 'filepath', '//assets/%s' % bfile)            
                    z.write(diskpath, arcname=os.path.join('assets', bfile))               
                    remove_files.append(diskpath)
            
        # Caches #  - agentyRANCH
        # https://docs.blender.org/manual/fr/dev/animation/constraints/transform/transform_cache.html
        for cache in bpy.data.cache_files:
            # Change get_real_path with filesystem_path  - agentyRANCH
            # (resolve blender relative path for shutil)
            cache_file = filepath_utils.filesystem_path(cache.filepath)
            if os.path.exists(cache_file):
                bfile = os.path.basename(cache_file)
                diskpath = os.path.join(assets_dir, bfile)
                shutil.copyfile(cache_file, diskpath)      
                setattr(cache, 'filepath', '//assets/%s' % bfile)            
                z.write(diskpath, arcname=os.path.join('assets', bfile))               
                remove_files.append(diskpath)            

        # archives etc.
        for ob in bpy.data.objects:
            rman_type = object_utils._detect_primitive_(ob)
            if rman_type == 'DELAYED_LOAD_ARCHIVE':
                rm = ob.renderman
                rib_path = string_utils.expand_string(rm.path_archive)
                if os.path.exists(rib_path):
                    bfile = os.path.basename(rib_path)
                    diskpath = os.path.join(assets_dir, bfile)
                    shutil.copyfile(rib_path, diskpath)  
                    setattr(rm, 'path_archive', os.path.join('<blend_dir>', 'assets', bfile))
                    z.write(diskpath, arcname=os.path.join('assets', bfile))
                    remove_files.append(diskpath)    
            elif rman_type == 'ALEMBIC':
                rm = ob.renderman
                abc_filepath = string_utils.expand_string(rm.abc_filepath)
                if os.path.exists(abc_filepath):
                    bfile = os.path.basename(abc_filepath)
                    diskpath = os.path.join(assets_dir, bfile)
                    shutil.copyfile(abc_filepath, diskpath)  
                    setattr(rm, 'abc_filepath', os.path.join('<blend_dir>', 'assets', bfile))
                    z.write(diskpath, arcname=os.path.join('assets', bfile))
                    remove_files.append(diskpath)   
            elif rman_type == 'BRICKMAP':  
                rm = ob.renderman
                bkm_filepath = string_utils.expand_string(rm.bkm_filepath)
                if os.path.exists(bkm_filepath):
                    bfile = os.path.basename(bkm_filepath)
                    diskpath = os.path.join(assets_dir, bfile)
                    shutil.copyfile(bkm_filepath, diskpath)  
                    setattr(rm, 'bkm_filepath', os.path.join('<blend_dir>', 'assets', bfile))
                    z.write(diskpath, arcname=os.path.join('assets', bfile))
                    remove_files.append(diskpath)                                

        # include disgust trace
        if self.properties.include_disgust:
            for scene in bpy.data.scenes:
                for lyr in scene.view_layers:
                    disgust_trace = string_utils.get_disgust_filename(bl_scene=scene.name, view_layer=lyr.name)
                    if disgust_trace and os.path.exists(disgust_trace):
                        disgust_trace_filename = os.path.basename(disgust_trace)
                        pack_filepath = os.path.join(self.directory, disgust_trace_filename) 
                        filepath_utils.localize_disugst_trace(disgust_trace, pack_filepath, remove_dirs, remove_files, z)
                        z.write(pack_filepath, arcname=disgust_trace_filename)
                        remove_files.append(pack_filepath)                        
                        # A pybin trace is two files: the script, and a binary sidecar holding its bulk
                        # primvar data. The script looks for the sidecar by name beside itself, so a zip
                        # containing only the script produces a trace that cannot run. The sidecar needs no
                        # localizing -- it holds numbers, not paths -- so it is copied in verbatim.
                        sidecar = string_utils.get_disgust_sidecar_filename(disgust_trace)
                        if sidecar and os.path.exists(sidecar):
                            z.write(sidecar, arcname=os.path.basename(sidecar))
                        remove_files.append(sidecar)

        # Set all output paths to default.
        scene_utils.reset_workspace(context.scene) 
                                                                      
        # Add  relative_remap=False  to avoid //..\ - agentyRANCH
        if self.properties.include_blendfile:
            # turn off debug logging. rfb_disgust is an enum of 'off'/'pybin'/'python', so this is a
            # string rather than False -- assigning a bool to an EnumProperty raises.
            before = context.scene.renderman.rfb_disgust
            context.scene.renderman.rfb_disgust = 'off'

            bpy.ops.wm.save_as_mainfile(filepath=bl_filepath, copy=True, compress=False, relative_remap=False)
            # remove_files.append(bl_filepath)

            z.write(bl_filepath, arcname=bl_filename)
            context.scene.renderman.rfb_disgust = before

        z.close()

        # Try to remove the temporary files and directories - agentyRANCH
        for f in remove_files:
            try:
                os.remove(f)
            except:
                continue

        for d in remove_dirs:
            try:
                os.removedirs(d)
            except:
                continue

        bpy.ops.wm.revert_mainfile()
        try:
            os.remove(bl_filepath)
        except:
            pass

        return {'FINISHED'}

    def invoke(self, context, event=None):
        bl_scene_file = bpy.data.filepath
        bl_filename = os.path.splitext(os.path.basename(bl_scene_file))[0]
        self.properties.filename = '%s.zip' % bl_filename
        found = False
        for scene in bpy.data.scenes:
            for lyr in scene.view_layers:        
                disgust_trace = string_utils.get_disgust_filename(bl_scene=scene.name, view_layer=lyr.name)
                if disgust_trace and os.path.exists(disgust_trace):
                    self.properties.include_disgust = True
                    found = True
                    break
            if found:
                break
        context.window_manager.fileselect_add(self)
        return{'RUNNING_MODAL'} 
    
class PRMAN_OT_Renderman_Zip_Addon(Operator):
    """An operator to create a zip archive of the current version of the addon."""

    bl_idname = "renderman.rfb_zip_addon"
    bl_label = "Zip Addon"
    bl_description = "Create a zip archive of the addon. This might be useful if you made changes the code and want to share."   
    bl_options = {'INTERNAL'}

    directory: StringProperty(subtype='FILE_PATH')
    filter_folder: BoolProperty(
        default=True,
        options={"HIDDEN"}
        )   

    @classmethod
    def poll(cls, context):
        return context.engine == "PRMAN_RENDER"

    def execute(self, context):

        if not os.access(self.directory, os.W_OK):
            self.report({"ERROR"}, "Directory is not writable")
            return {'FINISHED'}     

        rfb_addon = rman_constants.RFB_ADDON_PATH
        rfb_zip = os.path.join(self.properties.directory, 'RenderManForBlender.zip')
        if os.path.exists(rfb_zip):
            os.remove(rfb_zip)

        z = zipfile.ZipFile(rfb_zip, mode='w')

        # get all directories and files in the addon path
        for root, dirnames, files in os.walk(rfb_addon): 
            if '.git' in root:
                continue  
            for f in files:
                if f in ['.DS_Store']:
                    continue
                if os.path.splitext(f)[-1] in ['.pyc']:
                    continue
                fpath = os.path.relpath(os.path.join(root, f), rfb_addon)
                diskpath = os.path.join(root, f)             
                z.write(diskpath, arcname=os.path.join('RenderManForBlender', fpath))                  

        z.close()

        return {'FINISHED'}

    def invoke(self, context, event=None):
        context.window_manager.fileselect_add(self)
        return{'RUNNING_MODAL'}     

class PRMAN_OT_Renderman_Start_Debug_Server(bpy.types.Operator):
    bl_idname = "renderman.start_debug_server"
    bl_label = "Start Debug Server"
    bl_description = "Start the debug server. This requires the debugpy module."
    bl_options = {'INTERNAL'}

    max_timeout: FloatProperty(default=120.0)
    num_seconds: FloatProperty(default=0.0)
    debugpy = None

    @classmethod
    def poll(cls, context):
        if context.engine != "PRMAN_RENDER":
            return False
        
        if cls.debugpy and cls.debugpy.is_client_connected():
            return False
            
        return True

    # call check_done
    def modal(self, context, event):
        if event.type == "TIMER":
            if not self.__class__.debugpy.is_client_connected():
                if self.properties.num_seconds >= self.properties.max_timeout:
                    self.report({'INFO'}, 'Max timeout reached. Aborting...')
                    return {'FINISHED'}
                self.report({'INFO'}, 'Still waiting...')
                self.properties.num_seconds += 0.1
                return {'RUNNING_MODAL'}
            else:
                self.report({'INFO'}, 'Debugger attached.')
                return {'FINISHED'}
        
        return {'RUNNING_MODAL'}

    def execute(self, context):
        self.report({'INFO'}, 'Debugger attached.')
        return {"FINISHED"}       

    def invoke(self, context, event):
        cls = self.__class__
        if not cls.debugpy:
            try:
                import debugpy

            except ModuleNotFoundError:
                self.report({'ERROR'}, 'Cannot import debugpy module.')
                return {'FINISHED'}

            try:
                debugpy.listen(("localhost", 5678))
                cls.debugpy = debugpy
                self.report({'INFO'}, 'debugpy started!')
            except:
                self.report({'ERROR'}, 'debugpy already running!')
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.1, window=context.window)        
        context.window_manager.modal_handler_add(self)
        
        return {'RUNNING_MODAL'}
    
class PRMAN_OT_Renderman_Run_Unit_Tests(bpy.types.Operator):
    bl_idname = "renderman.run_unit_tests"
    bl_label = "Run Unit Tests"
    bl_description = "Run unit tests"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return (context.engine == "PRMAN_RENDER")

    def execute(self, context):
        from .. import rfb_unittests
        msg = rfb_unittests.run_rfb_unittests()
        if msg is None:
            self.report({'INFO'}, 'All tests passed')
        else:
            self.report({'ERROR'}, msg)

        return {"FINISHED"}     

class PRMAN_OT_Find_String_And_Replace(Operator):
    """An operator for finding and replacing strings."""

    bl_idname = "renderman.find_and_replace"
    bl_label = "Find and Replace"
    bl_description = "Find and replace strings in RenderMan nodes."   
    bl_options = {'INTERNAL'}

    src_str: StringProperty(default="", name="Source String", description="The source string you want to replace")
    as_regex: BoolProperty(default=False, name="As Regular Expression", description="Consider the source string as a regular expression.")
    replace_str: StringProperty(default="", name="Replace String", description="The string you want to use to replace the source string")
    do_materials: BoolProperty(default=True, name="Materials", description="If true, apply to nodes in materials")
    do_lights: BoolProperty(default=True, name="Lights", description="If true, apply to nodes in lights")

    @classmethod
    def poll(cls, context):
        return context.engine == "PRMAN_RENDER"

    def execute(self, context):
        import re

        if self.src_str == "" or self.replace_str == "":
            self.report({'ERROR'}, "Either source or replace strings are empty")
            return {'FINISHED'}

        pattern = None
        if self.properties.as_regex:
            pattern = re.compile(self.properties.src_str)
        if self.properties.do_materials:
            for mat in bpy.data.materials:       
                if mat.node_tree is None:
                    continue
                nt = mat.node_tree
                nodes = [n for n in nt.nodes]    
                for n in nodes:
                    if not hasattr(n, "prop_meta"):
                        continue
                    for prop_name, meta in n.prop_meta.items():
                        param_type = meta['renderman_type']
                        if param_type != 'string':
                            continue
                        val = getattr(n, prop_name)
                        if val == "":
                            continue
                        if self.properties.as_regex:
                            val = re.sub(pattern, self.properties.replace_str, val)
                        else:
                            val = val.replace(self.properties.src_str, self.properties.replace_str)
                        setattr(n, prop_name, val)

        if self.properties.do_lights:
            for light in bpy.data.lights:
                if light.node_tree is None:
                    continue
                nt = light.node_tree
                nodes = [n for n in nt.nodes]    
                for n in nodes:
                    if not hasattr(n, "prop_meta"):
                        continue
                    for prop_name, meta in n.prop_meta.items():
                        param_type = meta['renderman_type']
                        if param_type != 'string':
                            continue
                        val = getattr(n, prop_name)
                        if val == "":
                            continue
                        if self.properties.as_regex:
                            val = re.sub(pattern, self.properties.replace_str, val)
                        else:
                            val = val.replace(self.properties.src_str, self.properties.replace_str)
                        setattr(n, prop_name, val)
          
        return {'FINISHED'}

    def invoke(self, context, event=None):
        wm = context.window_manager
        return wm.invoke_props_dialog(self)     
    
class PRMAN_OT_Set_Logging_Level(bpy.types.Operator):
    bl_idname = "renderman.set_logging_level"
    bl_label = "Set Logging Level"
    bl_description = "Set Logging Level"
    bl_options = {'INTERNAL'}

    def get_levels(self, context):
        items = []
        for nm in LOG_LEVELS.keys():
            items.append((nm, nm, ""))
        return items

    level: EnumProperty(
        name="Level",
        items=get_levels,
        default=len(LOG_LEVELS)-1
    )

    @classmethod
    def poll(cls, context):
        return (context.engine == "PRMAN_RENDER")
    
    def execute(self, context):
        lvl = LOG_LEVELS[self.level]
        rfb_log().setLevel(lvl)
        return {'FINISHED'}        
    
    def invoke(self, context, event):
        wm = context.window_manager
        return wm.invoke_props_dialog(self)
    
class PRMAN_OT_Load_OCIO_Config(Operator):
    bl_idname = "renderman.load_ocio_config"
    bl_label = "Load OCIO Config"
    bl_description = "Load a new OCIO config. This will start a new Blender session and quit the current one. Note, this does not save the OCIO environment variable for you"
    bl_options = {'INTERNAL'}

    directory: StringProperty(subtype='FILE_PATH')
    filepath: StringProperty(
        subtype="FILE_PATH")    
    filter_glob: StringProperty(
        default="*.ocio",
        options={'HIDDEN'},
        )        
    
    @classmethod
    def poll(cls, context):
        return (context.engine == "PRMAN_RENDER")
        
    def execute(self, context):
        import subprocess

        args = []
        app_path = bpy.app.binary_path
        args.append(app_path)
        if bpy.data.filepath != "":
            args.append(bpy.data.filepath)

        environ = os.environ.copy()
        environ['OCIO'] = self.filepath
        if 'ACES' in self.filepath:
            # if this is an ACES file, for now, force "it" to use RMANTREE's ACES-1.2 config
            environ['IT_OCIOV1'] = os.path.join(os.environ['RMANTREE'], 'lib', 'ocio', 'ACES-1.2', 'config.ocio')
        else:
            environ['IT_OCIOV1'] = self.filepath
            
        subprocess.Popen(args, env=environ)
        bpy.ops.wm.quit_blender()
        return {'FINISHED'}
    
    def invoke(self, context, event=None):        
        context.window_manager.fileselect_add(self)
        return{'RUNNING_MODAL'}    

classes = [
   PRMAN_OT_Renderman_Upgrade_Scene,
   PRMAN_OT_Renderman_Package,
   PRMAN_OT_Renderman_Start_Debug_Server,
   PRMAN_OT_Renderman_Run_Unit_Tests,
   PRMAN_OT_Renderman_Zip_Addon,
   PRMAN_OT_Find_String_And_Replace,
   PRMAN_OT_Set_Logging_Level,
   PRMAN_OT_Load_OCIO_Config
]

def register():
    from ..rfb_utils import register_utils

    register_utils.rman_register_classes(classes)

def unregister():
    from ..rfb_utils import register_utils

    register_utils.rman_unregister_classes(classes)
