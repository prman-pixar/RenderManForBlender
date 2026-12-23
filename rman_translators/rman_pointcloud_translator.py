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
        BlAttribute.parse_attributes(bl_attributes, ob, detail_map, detail_default='uniform', keep_alpha=True)
        if rman_sg_pointcloud.is_gaussian_splat:
            # attributes need to be renamed to what
            # RenderMan expects
            
            # scale
            if 'scale' in bl_attributes:
                rman_attr = bl_attributes["scale"]
                rman_attr.rman_name = "scales"
            elif 'scale_0' in bl_attributes:
                rman_attr_scale0 = bl_attributes["scale_0"]
                rman_attr_scale1 = bl_attributes["scale_1"]
                rman_attr_scale2 = bl_attributes["scale_2"]

                # add scales
                scales_attr = BlAttribute()
                scales_attr.rman_name = "scales"
                scales_attr.rman_type = "vector"
                scales_attr.values = np.column_stack((rman_attr_scale0.values, rman_attr_scale1.values, rman_attr_scale2.values)).ravel()
                scales_attr.rman_detail = 'vertex'
                bl_attributes["scales"] = scales_attr   

                del bl_attributes["scale_0"] 
                del bl_attributes["scale_1"]
                del bl_attributes["scale_2"]           

            # rotation
            if 'rotation' in bl_attributes:
                rman_attr = bl_attributes["rotation"]
                rman_attr.rman_name = "orientations"
                # Reorder from Blender's WXYZ to RenderMan's expected XYZW                                                                                                                                                                                                                                                       
                values = np.reshape(rman_attr.values, (-1, 4))                                                                                                                                                                                                                                                                   
                values = np.ascontiguousarray(values[:, [1, 2, 3, 0]])
                rman_attr.values = values.ravel()  
            elif 'rot_0' in bl_attributes:
                rman_attr_rot0 = bl_attributes["rot_0"]
                rman_attr_rot1 = bl_attributes["rot_1"]
                rman_attr_rot2 = bl_attributes["rot_2"]
                rman_attr_rot3 = bl_attributes["rot_3"]

                # add scales
                rot_attr = BlAttribute()
                rot_attr.rman_name = "orientations"
                rot_attr.rman_type = "float"
                rot_attr.array_len = 4
                rot_attr.values = np.column_stack((rman_attr_rot1.values, rman_attr_rot2.values, rman_attr_rot3.values, rman_attr_rot0.values)).ravel()
                rot_attr.rman_detail = 'vertex'
                bl_attributes["orientations"] = scales_attr 

                del bl_attributes["rot_0"]
                del bl_attributes["rot_1"]
                del bl_attributes["rot_2"]
                del bl_attributes["rot_3"]

            if 'radiance:base' in bl_attributes:
                """
                radiance:base can either come in as a color or a float[4]
                in the latter case, the 4th element is the alpha
                in the former case, there should be a separate "opacity:linear" attribute
                """
                rman_attr = bl_attributes["radiance:base"]
                if (rman_attr.rman_type == "float" and rman_attr.array_len == 4) or (rman_attr.rman_type == "color"):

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

            elif "f_dc_0" in bl_attributes:
                rman_attr_dc0 = bl_attributes["f_dc_0"]
                rman_attr_dc1 = bl_attributes["f_dc_1"]
                rman_attr_dc2 = bl_attributes["f_dc_2"]

                # add sh0
                sh0_attr = BlAttribute()
                nm = "radiance:sphericalHarmonicsCoefficients00"
                sh0_attr.rman_name = nm
                sh0_attr.rman_type = "color"
                sh0_attr.values = np.column_stack((rman_attr_dc0.values, rman_attr_dc1.values, rman_attr_dc2.values)).ravel()
                sh0_attr.rman_detail = 'vertex'
                bl_attributes[nm] = sh0_attr   

                del bl_attributes["f_dc_0"] 
                del bl_attributes["f_dc_1"]
                del bl_attributes["f_dc_2"]                

            """
            For spherical harmonics, these can come in as 
            "radiance:sh_0" ... "radiance:sh_15
            or
            "f_rest_0" ... "f_rest_24"
            If the latter format, the values are not interleaved. i.e.:
            the values are R,R,R...,G,G,G...,B,B,B...
            Note, we do not support mixing between the two formats.
            """
            if 'radiance:sh_0' in bl_attributes:
                if sh_degree > 0:
                    j = 0
                    for i in range(0, 3):
                        rman_attr = bl_attributes["radiance:sh_%d" % i]
                        rman_attr.rman_name = "radiance:sphericalHarmonicsCoefficients1%d" % j
                        rman_attr.rman_type = "color"
                        values = rman_attr.values
                        rman_attr.values = values
                        j += 1  

                if sh_degree > 1:
                    j = 0
                    if 'radiance:sh_3' in bl_attributes:
                        for i in range(3, 8):
                            rman_attr = bl_attributes["radiance:sh_%d" % i]
                            rman_attr.rman_name = "radiance:sphericalHarmonicsCoefficients2%d" % j
                            rman_attr.rman_type = "color"
                            values = rman_attr.values
                            rman_attr.values = values                        
                            j += 1                  
                if sh_degree > 2:
                    j = 0
                    if 'radiance:sh_8' in bl_attributes:
                        for i in range(8, 15):
                            rman_attr = bl_attributes["radiance:sh_%d" % i]
                            rman_attr.rman_name = "radiance:sphericalHarmonicsCoefficients3%d" % j
                            rman_attr.rman_type = "color"
                            values = rman_attr.values
                            rman_attr.values = values                        
                            j += 1 
         
            elif "f_rest_0" in bl_attributes:
                j = 0
                sh_coef = 1
                if sh_degree == 1:
                    for i in range(0, 3):
                        rman_attr_rest0 = bl_attributes["f_rest_%d" % (i)]
                        rman_attr_rest1 = bl_attributes["f_rest_%d" % (i+3)]
                        rman_attr_rest2 = bl_attributes["f_rest_%d" % (i+6)]

                        sh_attr = BlAttribute()
                        nm = "radiance:sphericalHarmonicsCoefficients%d%d" % (sh_coef, j)
                        sh_attr.rman_name = nm
                        sh_attr.rman_type = "color"
                        sh_attr.values = np.column_stack((rman_attr_rest0.values, rman_attr_rest1.values, rman_attr_rest2.values)).ravel()
                        sh_attr.rman_detail = 'vertex'
                        bl_attributes[nm] = sh_attr    

                        del bl_attributes["f_rest_%d" % (i)] 
                        del bl_attributes["f_rest_%d" % (i+3)]
                        del bl_attributes["f_rest_%d" % (i+6)]                                            

                        j += 1
                elif sh_degree == 1:
                    for i in range(0, 8):
                        rman_attr_rest0 = bl_attributes["f_rest_%d" % (i)]
                        rman_attr_rest1 = bl_attributes["f_rest_%d" % (i+3)]
                        rman_attr_rest2 = bl_attributes["f_rest_%d" % (i+6)]

                        sh_attr = BlAttribute()
                        if i > 2:
                            sh_coef = 2
                        nm = "radiance:sphericalHarmonicsCoefficients%d%d" % (sh_coef, j)
                        sh_attr.rman_name = nm
                        sh_attr.rman_type = "color"
                        sh_attr.values = np.column_stack((rman_attr_rest0.values, rman_attr_rest1.values, rman_attr_rest2.values)).ravel()
                        sh_attr.rman_detail = 'vertex'
                        bl_attributes[nm] = sh_attr 

                        del bl_attributes["f_rest_%d" % (i)] 
                        del bl_attributes["f_rest_%d" % (i+3)]
                        del bl_attributes["f_rest_%d" % (i+6)]   

                        j += 1  
                elif sh_degree == 2:                      
                    for i in range(0, 15):
                        rman_attr_rest0 = bl_attributes["f_rest_%d" % (i)]
                        rman_attr_rest1 = bl_attributes["f_rest_%d" % (i+3)]
                        rman_attr_rest2 = bl_attributes["f_rest_%d" % (i+6)]

                        sh_attr = BlAttribute()
                        if i > 2:
                            sh_coef = 2
                        elif i > 7:
                            sh_coef = 3
                        nm = "radiance:sphericalHarmonicsCoefficients%d%d" % (sh_coef, j)
                        sh_attr.rman_name = nm
                        sh_attr.rman_type = "color"
                        sh_attr.values = np.column_stack((rman_attr_rest0.values, rman_attr_rest1.values, rman_attr_rest2.values)).ravel()
                        sh_attr.rman_detail = 'vertex'
                        bl_attributes[nm] = sh_attr     

                        del bl_attributes["f_rest_%d" % (i)] 
                        del bl_attributes["f_rest_%d" % (i+3)]
                        del bl_attributes["f_rest_%d" % (i+6)]                                               
                    
                        j += 1      

            if 'opacity_linear' in bl_attributes and "opacities" not in bl_attributes:
                rman_attr = bl_attributes["opacity_linear"]
                rman_attr.rman_name = "opacities" 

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
            if "f_dc_0" in ob.data.attributes:
                sh_count = 3
                sh_count += sum(1 for a in ob.data.attributes if a.name.startswith("f_rest_"))
                sh_count = int(sh_count/3)
                sh_degree = int(math.isqrt(sh_count + 1)) - 1 
            else:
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
            linearize = getattr(rm, "linearize", 1)
            sh_pattern.params.SetInteger("linearize", linearize)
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