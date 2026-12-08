from platform import system_alias
from .rman_translator import RmanTranslator
from ..rman_sg_nodes.rman_sg_fluid import RmanSgFluid
from ..rfb_utils import transform_utils
from ..rfb_utils import string_utils
from ..rfb_utils import scenegraph_utils
from ..rfb_utils import particles_utils
from ..rfb_utils import object_utils
from ..rfb_utils import mesh_utils
from ..rfb_utils.timer_utils import time_this
from ..rfb_logger import rfb_log
from mathutils import Matrix
import bpy
import os
import numpy as np

def locate_openVDB_cache(cache_dir, frameNum):
    if not bpy.data.is_saved:
        return None
    cacheDir = os.path.join(bpy.path.abspath(cache_dir), 'data')
    if not os.path.exists(cacheDir):
        return None
    for f in os.listdir(cacheDir):
        if os.path.splitext(f)[1] != '.vdb':
            continue
        if 'density' in f and "%04d" % frameNum in f:
            return os.path.join(cacheDir, f)

    return None   

def find_fluid_modifier(ob):
    fluid_modifier = None
    for mod in ob.modifiers:
        if mod.type == "FLUID":
            fluid_modifier = mod
            break    
    return fluid_modifier

class RmanFluidTranslator(RmanTranslator):

    def __init__(self, rman_scene):
        super().__init__(rman_scene)
        self.bl_type = 'FLUID' 

    def export(self, ob, db_name):

        sg_node = self.rman_scene.sg_scene.CreateGroup(db_name)
        rman_sg_fluid = RmanSgFluid(self.rman_scene, sg_node, db_name)
        if self.rman_scene.do_motion_blur:
            rman_sg_fluid.is_deforming = object_utils._is_deforming_(ob, self.rman_scene.bl_scene)        

        return rman_sg_fluid

    def export_deform_sample(self, rman_sg_fluid, ob, time_sample):
        return

    def clear_children(self, rman_sg_fluid):
        if rman_sg_fluid.sg_node:
            for c in [ rman_sg_fluid.sg_node.GetChild(i) for i in range(0, rman_sg_fluid.sg_node.GetNumChildren())]:
                rman_sg_fluid.sg_node.RemoveChild(c)
                self.rman_scene.sg_scene.DeleteDagNode(c)     

    def update(self, ob, rman_sg_fluid):
        rm = ob.renderman

        fluid_modifier = find_fluid_modifier(ob)
        fluid_data = fluid_modifier.domain_settings
        # the original object has the modifier too.
        if not fluid_data:
            return

        self.clear_children(rman_sg_fluid)

        if fluid_data.domain_type == 'GAS':
            rman_sg_fluid.rman_sg_liquid_node = None
            rman_sg_fluid.rman_sg_volume_node = self.rman_scene.sg_scene.CreateVolume('%s-GAS' % rman_sg_fluid.db_name)

            #rman_sg_fluid.rman_sg_volume_node.Define(0,0,0)
            if fluid_data.cache_data_format == 'OPENVDB':
                pass
                # for now, read the grids directly from the domain settings.
                # the vdb files exported from manta don't seem to follow naming conventions. 
                # ex: the name of the density grid seems to be different per frame?
                #self.update_fluid_openvdb(ob, rman_sg_fluid, fluid_data)
            
            self.update_fluid(ob, rman_sg_fluid, fluid_data)
            rman_sg_fluid.sg_node.AddChild(rman_sg_fluid.rman_sg_volume_node)
        elif fluid_data.use_mesh:
            rman_sg_fluid.rman_sg_volume_node = None
            psys = None
            for sys in ob.particle_systems:
                if sys.settings.type == 'FLIP':
                    psys = sys
                    break
            if not psys:
                return

            rman_sg_fluid.rman_sg_liquid_node = self.rman_scene.sg_scene.CreateMesh('%s-MESH' % rman_sg_fluid.db_name)                
            self.update_fluid_mesh(ob, rman_sg_fluid, psys, fluid_data)
            rman_sg_fluid.sg_node.AddChild(rman_sg_fluid.rman_sg_liquid_node)            
        else:
            rman_sg_fluid.rman_sg_volume_node = None
            psys = None
            for sys in ob.particle_systems:
                if sys.settings.type == 'FLIP':
                    psys = sys
                    break
            if not psys:
                return

            rman_sg_fluid.rman_sg_liquid_node = self.rman_scene.sg_scene.CreatePoints('%s-POINTS' % rman_sg_fluid.db_name)                
            self.update_fluid_particles(ob, rman_sg_fluid, psys, fluid_data)
            rman_sg_fluid.sg_node.AddChild(rman_sg_fluid.rman_sg_liquid_node)

    def update_fluid_mesh(self, ob, rman_sg_fluid, psys, fluid_data):
        sg_node = rman_sg_fluid.rman_sg_liquid_node
        mesh = ob.data
        rman_mesh = mesh_utils.get_mesh(mesh, get_normals=True)
        nverts = rman_mesh.nverts
        verts = rman_mesh.verts
        P = rman_mesh.P
        N = rman_mesh.N

        npolys = rman_mesh.npolys 
        npoints = rman_mesh.npoints 
        numnverts = rman_mesh.numnverts 

        sg_node.Define( npolys, npoints, numnverts )
        primvar = sg_node.GetPrimVars() 
        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, P.data, "vertex")
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_nvertices, nverts.data, "uniform")
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_vertices, verts.data, "facevarying")  
        if N.any():
            if rman_mesh.nnormals == numnverts:
                primvar.SetNormalDetail(self.rman_scene.rman.Tokens.Rix.k_N, N.data, "facevarying")         
            elif rman_mesh.nnormals == npoints:
                primvar.SetNormalDetail(self.rman_scene.rman.Tokens.Rix.k_N, N.data, "vertex")
        sg_node.SetPrimVars(primvar)

        # Attach material
        mat_idx = psys.settings.material - 1
        if mat_idx < len(ob.material_slots):
            mat = ob.material_slots[mat_idx].material
            material_sg_node = None
            if mat:
                rman_sg_material = self.rman_scene.rman_materials.get(mat.original, None)
                if rman_sg_material:
                    material_sg_node = rman_sg_material.sg_node
            scenegraph_utils.set_material(sg_node, material_sg_node, rman_sg_material, mat=mat, ob=ob)         

    def update_fluid_particles(self, ob, rman_sg_fluid, psys, fluid_data):
        sg_node = rman_sg_fluid.rman_sg_liquid_node

        rm = psys.settings.renderman
        inv_mtx = ob.matrix_world.inverted_safe()
        cur_frame = self.rman_scene.bl_scene.frame_current
        do_motion = self.rman_scene.do_motion_blur
        P, next_P, width = particles_utils.get_particles(ob, psys, inv_mtx, cur_frame, get_next_P=do_motion)        

        if not P.any():
            return

        nm_pts = int(len(P)/3)
        sg_node.Define(nm_pts)          

        primvar = sg_node.GetPrimVars()
        primvar.Clear()
            
        if do_motion and rman_sg_fluid.motion_steps:
            super().set_primvar_times(rman_sg_fluid.motion_steps, primvar)
        
        particles_utils.get_primvars_particle(primvar, cur_frame, psys, [cur_frame], 0)      
        
        if do_motion:
            primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, P.data, "vertex", 0) 
            primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, next_P.data, "vertex", 1)  
        else:
            primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, P.data, "vertex")               
        primvar.SetFloatDetail(self.rman_scene.rman.Tokens.Rix.k_width, width.data, "vertex")
        super().export_object_primvars(ob, primvar)
        sg_node.SetPrimVars(primvar)

        # Attach material
        mat_idx = psys.settings.material - 1
        if mat_idx < len(ob.material_slots):
            mat = ob.material_slots[mat_idx].material
            material_sg_node = None
            if mat:
                rman_sg_material = self.rman_scene.rman_materials.get(mat.original, None)
                if rman_sg_material:
                    material_sg_node = rman_sg_material.sg_node
            scenegraph_utils.set_material(sg_node, material_sg_node, rman_sg_material, mat=mat, ob=ob)   
                 
    def update_fluid_openvdb(self, ob, rman_sg_fluid, fluid_data):
        cacheFile = locate_openVDB_cache(fluid_data.cache_directory, self.rman_scene.bl_frame_current)
        if not cacheFile:
            rfb_log().error("Please save and export OpenVDB files before rendering.")
            return

        primvar = rman_sg_fluid.rman_sg_volume_node.GetPrimVars()
        primvar.SetString(self.rman_scene.rman.Tokens.Rix.k_Ri_type, "blobbydso:impl_openvdb")
        primvar.SetFloatArray(self.rman_scene.rman.Tokens.Rix.k_Ri_Bound, [-1e30, 1e30, -1e30, 1e30, -1e30, 1e30], 6)
        primvar.SetStringArray(self.rman_scene.rman.Tokens.Rix.k_blobbydso_stringargs, [cacheFile, "density:fogvolume"], 2)

        primvar.SetFloatDetail("density", [], "varying")
        primvar.SetFloatDetail("flame", [], "varying")        
        primvar.SetColorDetail("color", [], "varying")   
        scenegraph_utils.export_vol_aggregate(self.rman_scene.bl_scene, primvar, ob)
        super().export_object_primvars(ob, primvar)               
        rman_sg_fluid.rman_sg_volume_node.SetPrimVars(primvar)

    @time_this
    def update_fluid(self, ob, rman_sg_fluid, fluid_data):

        fluid_res = fluid_data.domain_resolution
        rman_sg_fluid.rman_sg_volume_node.Define(fluid_res[0], fluid_res[1], fluid_res[2])

        primvar = rman_sg_fluid.rman_sg_volume_node.GetPrimVars()
        primvar.SetString(self.rman_scene.rman.Tokens.Rix.k_Ri_type, "box")
        primvar.SetFloatArray(self.rman_scene.rman.Tokens.Rix.k_Ri_Bound, transform_utils.convert_ob_bounds(ob.bound_box), 6)

        density = np.array(fluid_data.density_grid, dtype=np.float32)                                                                                                    
        flame = np.array(fluid_data.flame_grid, dtype=np.float32)                                                    
        heat = np.array(fluid_data.heat_grid, dtype=np.float32)                                                                                                          
        temperature = np.array(fluid_data.temperature_grid, dtype=np.float32)        
        velocity = np.array(fluid_data.velocity_grid, dtype=np.float32)                                   
                                                                                                                                                                        
        primvar.SetFloatDetail("density", density.data, "varying")                                                   
        primvar.SetFloatDetail("flame", flame.data, "varying")                                                                                                           
        primvar.SetFloatDetail("heat", heat.data, "varying")                                                                                                             
        primvar.SetFloatDetail("temperature", temperature.data, "varying")                                                                                                                                                                                                                                                                        
        primvar.SetVectorDetail("velocity", velocity.data, "varying")        

        color_grid = np.array(fluid_data.color_grid, dtype=np.float32)
        color_rgb = np.ascontiguousarray(color_grid.reshape(-1, 4)[:, :3].flatten())
        primvar.SetColorDetail("color", color_rgb.data, "varying")           
        scenegraph_utils.export_vol_aggregate(self.rman_scene.bl_scene, primvar, ob)
        super().export_object_primvars(ob, primvar)
        rman_sg_fluid.rman_sg_volume_node.SetPrimVars(primvar)         
