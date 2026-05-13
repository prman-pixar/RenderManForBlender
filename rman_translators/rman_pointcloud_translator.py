from .rman_translator import RmanTranslator
from ..rman_sg_nodes.rman_sg_pointcloud import RmanSgPointCloud
from ..rfb_utils.scene_utils import BlAttribute
from mathutils import Vector
import numpy as np

class RmanPointCloudTranslator(RmanTranslator):

    def __init__(self, rman_scene):
        super().__init__(rman_scene)
        self.bl_type = 'POINTCLOUD' 

    def export(self, ob, db_name):
        sg_node = self.rman_scene.sg_scene.CreateGroup('')
        rman_sg_pointcloud = RmanSgPointCloud(self.rman_scene, sg_node, db_name)
        if len(ob.data.points) < 1:
            return rman_sg_pointcloud
        rman_sg_pointcloud.sg_pointcloud = self.rman_scene.sg_scene.CreatePoints(db_name)
        rman_sg_pointcloud.sg_node.AddChild(rman_sg_pointcloud.sg_pointcloud)
        
        return rman_sg_pointcloud

    def export_deform_sample(self, rman_sg_pointcloud, ob, time_sample):
        return
    
    def update_primvar(self, ob, rman_sg_pointcloud, prop_name):
        primvars = rman_sg_pointcloud.sg_node.GetPrimVars()
        super().update_object_primvar(ob, primvars, prop_name)
        rman_sg_pointcloud.sg_mesh.SetPrimVars(primvars)

    def get_attributes_for_points(self, ob):    
        bl_attributes = dict()    
        detail_map = {len(ob.data.points): 'vertex'}
        BlAttribute.parse_attributes(bl_attributes, ob, detail_map, detail_default='uniform')
        return bl_attributes

    def update(self, ob, rman_sg_pointcloud): 

        inv_mtx = ob.matrix_world.inverted_safe()   
        pointcloud = ob.data
        nvertices = len(pointcloud.points)
        P = np.zeros(nvertices*3, dtype=np.float32)
        radius = np.zeros(nvertices, dtype=np.float32)
        pointcloud.points.foreach_get('co', P)
        pointcloud.points.foreach_get('radius', radius)
        P = np.reshape(P, (nvertices, 3))

        # matrix multiply
        inv = np.array(inv_mtx, dtype=np.float32).reshape(4, 4)                                                                                                      
        ones = np.ones((len(P), 1), dtype=np.float32)                                                                                                        
        P = (np.hstack([P, ones]) @ inv.T)[:, :3]

        
        # if this is empty continue:
        if not P.any():
            if rman_sg_pointcloud.sg_pointcloud:
                rman_sg_pointcloud.sg_node.RemoveChild(rman_sg_pointcloud.sg_pointcloud)
            rman_sg_pointcloud.is_transforming = False
            rman_sg_pointcloud.is_deforming = False
            return None    
        
        if not radius.any():
            radius = None
        else:
            radius = radius * 2.0
        next_points = []

        bl_attributes = self.get_attributes_for_points(ob)
        velocity = bl_attributes.get('velocity', None)          
        
        npoints = int(len(P)/3)
        rman_sg_pointcloud.sg_pointcloud.Define(npoints)
        rman_sg_pointcloud.npoints = npoints

        primvar = rman_sg_pointcloud.sg_pointcloud.GetPrimVars()
        primvar.Clear()                       

        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, P.ravel().data, "vertex")        
        
        if rman_sg_pointcloud.deform_motion_steps and velocity and velocity.rman_type == 'vector':    
            # calculate a scale for the velocity
            # based on the calculation from cycles
            shutter_interval = self.rman_scene.bl_scene.renderman.shutter_angle / 360.0
            motion_scale = shutter_interval / (self.rman_scene.bl_scene.render.fps / self.rman_scene.bl_scene.render.fps_base)
            velocity = np.reshape(velocity.values, (nvertices, 3))
            
            vel_scaled = (velocity * motion_scale)
            next_points = P + (np.hstack([vel_scaled, np.zeros((len(vel_scaled), 1))]) @ inv.T)[:, :3]             

            super().set_primvar_times(rman_sg_pointcloud.deform_motion_steps, primvar)
            primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, P.ravel().data, "vertex", 0)
            primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, next_points.ravel().data, "vertex", 1)
        else:
            primvar.SetTimes([])          

        if radius is not None:
            primvar.SetFloatDetail(self.rman_scene.rman.Tokens.Rix.k_width, radius.data, "vertex")

        BlAttribute.set_rman_primvars(primvar, bl_attributes)         
            
        super().export_object_primvars(ob, primvar)            
        rman_sg_pointcloud.sg_pointcloud.SetPrimVars(primvar)         