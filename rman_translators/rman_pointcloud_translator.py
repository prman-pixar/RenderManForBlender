from .rman_translator import RmanTranslator
from ..rman_sg_nodes.rman_sg_pointcloud import RmanSgPointCloud
from ..rfb_utils.scene_utils import BlAttribute
import numpy as np
import math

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
        ptc_type = getattr(ob.data, 'type', '')
        rman_sg_pointcloud.is_gaussian_splat = ptc_type == 'GAUSSIAN_SPLAT'
        
        return rman_sg_pointcloud

    def export_deform_sample(self, rman_sg_pointcloud, ob, time_sample):
        return
    
    def update_primvar(self, ob, rman_sg_pointcloud, prop_name):
        primvars = rman_sg_pointcloud.sg_pointcloud.GetPrimVars()
        super().update_object_primvar(ob, primvars, prop_name)
        rman_sg_pointcloud.sg_pointcloud.SetPrimVars(primvars)

    def get_attributes_for_points(self, ob, rman_sg_pointcloud, sh_degree):    
        bl_attributes = dict()    
        detail_map = {len(ob.data.points): 'vertex'}
        BlAttribute.parse_attributes(bl_attributes, ob, detail_map, detail_default='uniform')
        if rman_sg_pointcloud.is_gaussian_splat:
            # attributes need to be renamed to what
            # RenderMan expects
            if 'scale' in bl_attributes:
                rman_attr = bl_attributes["scale"]
                rman_attr.rman_name = "scales"
            if 'rotation' in bl_attributes:
                rman_attr = bl_attributes["rotation"]
                rman_attr.rman_name = "orientations"
                # Reorder from Blender's WXYZ to RenderMan's expected XYZW                                                                                                                                                                                                                                                       
                values = np.reshape(rman_attr.values, (-1, 4))                                                                                                                                                                                                                                                                   
                values = np.ascontiguousarray(values[:, [1, 2, 3, 0]])
                rman_attr.values = values.ravel()                    
            if 'radiance:base' in bl_attributes:
                rman_attr = bl_attributes["radiance:base"]

                # extract the opacity
                op_attr = BlAttribute()
                op_attr.rman_name = "opacities"
                op_attr.rman_type = "float"
                op_attr.values = rman_attr.values[3::4]
                op_attr.rman_detail = 'vertex'
                bl_attributes["opacities"] = op_attr  
                  
                rman_attr.rman_name = "radiance:sphericalHarmonicsCoefficients00"
                rman_attr.rman_type = "color"
                values = np.delete(rman_attr.values, slice(3, None, 4))
                rman_attr.values = values
                rman_attr.array_len = -1           
  
            if sh_degree > 0:
                j = 0
                for i in range(0, 3):
                    if 'radiance:sh_%d' % i in bl_attributes:
                        rman_attr = bl_attributes["radiance:sh_%d" % i]
                        rman_attr.rman_name = "radiance:sphericalHarmonicsCoefficients1%d" % j
                        rman_attr.rman_type = "color"
                        values = rman_attr.values
                        rman_attr.values = values
                    j += 1                   
            if sh_degree > 1:
                j = 0
                for i in range(3, 8):
                    if 'radiance:sh_%d' % i in bl_attributes:
                        rman_attr = bl_attributes["radiance:sh_%d" % i]
                        rman_attr.rman_name = "radiance:sphericalHarmonicsCoefficients2%d" % j
                        rman_attr.rman_type = "color"
                        values = rman_attr.values
                        rman_attr.values = values                        
                    j += 1
            if sh_degree > 2:
                j = 0
                for i in range(8, 15):
                    if 'radiance:sh_%d' % i in bl_attributes:
                        rman_attr = bl_attributes["radiance:sh_%d" % i]
                        rman_attr.rman_name = "radiance:sphericalHarmonicsCoefficients3%d" % j
                        rman_attr.rman_type = "color"
                        values = rman_attr.values
                        rman_attr.values = values                        
                    j += 1                

        return bl_attributes

    def update(self, ob, rman_sg_pointcloud): 

        pointcloud = ob.data
        rm = pointcloud.renderman
        nvertices = len(pointcloud.points)
        P = np.zeros(nvertices*3, dtype=np.float32)
        radius = np.zeros(nvertices, dtype=np.float32)
        pointcloud.points.foreach_get('co', P)
        if not rman_sg_pointcloud.is_gaussian_splat:
            pointcloud.points.foreach_get('radius', radius)
        P = np.reshape(P, (nvertices, 3))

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

        sh_degree = 0
        if rman_sg_pointcloud.is_gaussian_splat:
            sh_count = sum(1 for a in ob.data.attributes if a.name.startswith("radiance:sh_"))
            sh_degree = int(math.isqrt(sh_count + 1)) - 1  

        bl_attributes = self.get_attributes_for_points(ob, rman_sg_pointcloud, sh_degree)
        velocity = None
        if rman_sg_pointcloud.is_gaussian_splat == False:
            velocity = bl_attributes.get('velocity', None)                   
        
        npoints = len(P)
        rman_sg_pointcloud.sg_pointcloud.Define(npoints)
        rman_sg_pointcloud.npoints = npoints

        primvar = rman_sg_pointcloud.sg_pointcloud.GetPrimVars()
        primvar.Clear()                       

        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, P.ravel().data, "vertex")        
        
        if rman_sg_pointcloud.deform_motion_steps and velocity and velocity.rman_type == 'vector':    
            # calculate a scale for the velocity
            # based on the calculation from cycle
            shutter_interval = self.rman_scene.bl_scene.renderman.shutter_angle / 360.0
            motion_scale = shutter_interval / (self.rman_scene.bl_scene.render.fps / self.rman_scene.bl_scene.render.fps_base)
            velocity = np.reshape(velocity.values, (nvertices, 3))
            
            vel_scaled = (velocity * motion_scale)
            next_points = P + (np.hstack([vel_scaled, np.zeros((len(vel_scaled), 1))]))[:, :3]             

            super().set_primvar_times(rman_sg_pointcloud.deform_motion_steps, primvar)
            primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, P.ravel().data, "vertex", 0)
            primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, next_points.ravel().data, "vertex", 1)
        else:
            primvar.SetTimes([])          

        if rman_sg_pointcloud.is_gaussian_splat == False and radius is not None:
            primvar.SetFloatDetail(self.rman_scene.rman.Tokens.Rix.k_width, radius.data, "vertex")

        if rman_sg_pointcloud.is_gaussian_splat:
            # these values are copied from hdPrman
            primvar.SetFloatDetail(self.rman_scene.rman.Tokens.Rix.k_width, [5.6], "constant")
            primvar.SetIntegerDetail("falloffshape", 1, "constant")
            primvar.SetFloatDetail("falloffpower", 2.0, "constant")            
            primvar.SetIntegerDetail("points:shape", 2, "constant")
            primvar.SetIntegerDetail("points:camerafacing", 1, "constant")      
            primvar.SetIntegerDetail("radiance:sphericalHarmonicsDegree", sh_degree, "constant")               

            mat_sg_nodes = []

            sh_handle = '%s-SphericalHarmonicsToColor' % ob.name
            sh_pattern = self.rman_scene.rman.SGManager.RixSGShader("Pattern", "SphericalHarmonicsToColor", sh_handle) 
            sh_pattern.params.SetInteger("linearize", rm.linearize)
            mat_sg_nodes.append(sh_pattern)          

            bxdf_handle = '%s-PxrConstant' % ob.name
            bxdf = self.rman_scene.rman.SGManager.RixSGShader("Bxdf", "PxrConstant", bxdf_handle) 
            params = bxdf.params
            
            params.SetColorReference("emitColor", "%s:resultRGB" % sh_handle)

            mat_sg_nodes.append(bxdf)
            if rman_sg_pointcloud.sg_material is None:
                rman_sg_pointcloud.sg_material = self.rman_scene.sg_scene.CreateMaterial("%s-Material" % ob.name)
            else:
                rman_sg_pointcloud.sg_material.SetBxdf(None)
            rman_sg_pointcloud.sg_material.SetBxdf(mat_sg_nodes)
            rman_sg_pointcloud.sg_node.SetMaterial(rman_sg_pointcloud.sg_material)                        

        BlAttribute.set_rman_primvars(primvar, bl_attributes)         
            
        super().export_object_primvars(ob, primvar)            
        rman_sg_pointcloud.sg_pointcloud.SetPrimVars(primvar)         