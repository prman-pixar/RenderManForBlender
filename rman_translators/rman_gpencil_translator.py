from .rman_translator import RmanTranslator
from ..rman_sg_nodes.rman_sg_gp import RmanSgGreaseP
from ..rfb_utils import object_utils
from ..rfb_utils import scenegraph_utils
from mathutils import Vector
import mathutils

import numpy as np

_BIAS_ = 0.0000001
_ADJUST_POINT_ = False
class RmanGPencilTranslator(RmanTranslator):

    def __init__(self, rman_scene):
        super().__init__(rman_scene)
        self.bl_type = 'GREASESPENCIL' 

    def export(self, ob, db_name):
        prim_type = object_utils._detect_primitive_(ob)
        
        sg_node = self.rman_scene.sg_scene.CreateGroup(db_name)
        rman_sg_gpencil = RmanSgGreaseP(self.rman_scene, sg_node, db_name)

        return rman_sg_gpencil

    def update(self, ob, rman_sg_gpencil):
        for c in [ rman_sg_gpencil.sg_node.GetChild(i) for i in range(0, rman_sg_gpencil.sg_node.GetNumChildren())]:
            rman_sg_gpencil.sg_node.RemoveChild(c)
            self.rman_scene.sg_scene.DeleteDagNode(c)        
        
        self._get_strokes_(ob, rman_sg_gpencil)     

        return True    

    def _create_points(self, ob, i, lyr, points, widths, mat, rman_sg_gpencil, rman_sg_material, adjust_point=False):
        gp_ob = ob.data 

        num_pts = int(len(points)/3)
        
        if adjust_point:
            cam_pos, rot, sca = self.rman_scene.main_camera.bl_camera.matrix_world.decompose()
            for j, pt in enumerate(points):
                epsilon = i * _BIAS_            
                points[j] = Vector(pt) + ((cam_pos - Vector(pt)).normalized() * epsilon)  
            points = np.array(points, dtype=np.float32)             
        
        width_factor = 0.0012# * stroke.line_width
        widths = widths * width_factor #0.03
        
        points_sg = self.rman_scene.sg_scene.CreatePoints("%s-DOTS-%d" % (lyr.name, i))
        i += 1                
        points_sg.Define(num_pts)
        primvar = points_sg.GetPrimVars()

        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, points.data, "vertex")  
        primvar.SetFloatDetail(self.rman_scene.rman.Tokens.Rix.k_width, widths.data, "vertex")              
                    
        super().export_object_primvars(ob, primvar)                    
        points_sg.SetPrimVars(primvar)

        # Attach material
        if rman_sg_material:
            scenegraph_utils.set_material(points_sg, rman_sg_material.sg_strok_mat, rman_sg_material, mat=mat, ob=ob)

        rman_sg_gpencil.sg_node.AddChild(points_sg)                     
        
    def _create_mesh(self, ob, i, start_idx, lyr, points, st, triangles, mat, rman_sg_gpencil, rman_sg_material, adjust_point=False):
 
        nverts = []
        verts = []
        mesh_sg = self.rman_scene.sg_scene.CreateMesh('%s-MESH-%d' % (lyr.name, i))

        # get points
        num_pts = int(len(points)/3)

        for tri_idx, local_tri in enumerate(triangles):
            t = [idx + start_idx for idx in local_tri]
            nverts.append(3)
            verts.append(int(t[0]))
            verts.append(int(t[1]))
            verts.append(int(t[2]))

        num_polygons = len(triangles)
        num_verts = len(verts)
        mesh_sg.Define( num_polygons, num_pts, num_verts )
                            
        primvar = mesh_sg.GetPrimVars()
        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, points.data, "vertex")

        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_nvertices, nverts, "uniform")
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_vertices, verts, "facevarying")  
        if st is not None:
            primvar.SetFloatArrayDetail("st", st.data, 2, "vertex")  
        super().export_object_primvars(ob, primvar)            
        mesh_sg.SetPrimVars(primvar)
        if rman_sg_material:
            scenegraph_utils.set_material(mesh_sg, rman_sg_material.sg_fill_mat, rman_sg_material, mat=mat, ob=ob)
        rman_sg_gpencil.sg_node.AddChild(mesh_sg)          

    def _create_curve(self, ob, i, lyr, mat, points, widths, rman_sg_material, rman_sg_gpencil): 

        vertsArray = [int(len(points)/3)]
        curves_sg = self.rman_scene.sg_scene.CreateCurves("%s-STROKE-%d" % (lyr.name, i))
        i += 1                
        curves_sg.Define(self.rman_scene.rman.Tokens.Rix.k_cubic, "nonperiodic", "catmull-rom", len(vertsArray), int(len(points)/3))
        primvar = curves_sg.GetPrimVars()

        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, points.data, "vertex")                
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_nvertices, vertsArray, "uniform")
        primvar.SetFloatDetail(self.rman_scene.rman.Tokens.Rix.k_width, widths.data, "vertex")
                    
        super().export_object_primvars(ob, primvar)                    
        curves_sg.SetPrimVars(primvar)

        # Attach material
        if rman_sg_material:      
            scenegraph_utils.set_material(curves_sg, rman_sg_material.sg_stroke_mat, rman_sg_material, mat=mat, ob=ob)

        rman_sg_gpencil.sg_node.AddChild(curves_sg)

    def _get_strokes_(self, ob, rman_sg_gpencil):

        gp_ob = ob.data                                                                                                                         
                                                                                                                                                      
        for lyr in gp_ob.layers:                                                                                                                                     
            if lyr.hide:                                                                                         
                continue                                                                                                                                             
            frame = lyr.current_frame() 
            if not frame:                                                                                                                                            
                continue                                                                                         
            drawing = frame.drawing  

            num_curves = drawing.attributes.domain_size('CURVE')
            num_points = drawing.attributes.domain_size('POINT')

            curve_offsets = np.empty(num_curves + 1, dtype=np.int32)
            drawing.curve_offsets.foreach_get('value', curve_offsets)
            
            positions = np.empty(num_points * 3, dtype=np.float32)
            drawing.attributes['position'].data.foreach_get('vector', positions)
            positions = positions.reshape(-1, 3)

            radii = np.empty(num_points, dtype=np.float32)
            drawing.attributes['radius'].data.foreach_get('value', radii)   

            # not sure if we need this
            #cyclic_flags = np.empty(num_curves, dtype=np.bool_)
            #drawing.attributes['cyclic'].data.foreach_get('value', cyclic_flags)
                    

            mat_index_attr = drawing.attributes.get("material_index")
            material_slots = ob.material_slots

            uv_attr = drawing.attributes.get("uv_fac")
            if uv_attr:
                uv_coordinates = np.empty(num_points * 2, dtype=np.float32)
                uv_attr.data.foreach_get('vector', uv_coordinates)
                uv_coordinates = uv_coordinates.reshape(-1, 2)
                        
            for i in range(num_curves):  
                start_idx = curve_offsets[i]
                end_idx = curve_offsets[i + 1]            

                # is_cyclic = cyclic_flags[i]       
                slot_idx = mat_index_attr.data[i].value
                rman_sg_material = None
                has_fill_material = False
                mat = None
                if slot_idx < len(material_slots) and material_slots[slot_idx].material:
                    mat = material_slots[slot_idx].material
                    rman_sg_material = self.rman_scene.rman_materials.get(mat.original, None)                   
                    if hasattr(mat, "grease_pencil"):
                        has_fill_material = mat.grease_pencil.show_fill
                should_fill = has_fill_material # and is_cyclic
           
                
                if should_fill:
                    # Slice points out of the flattened positional NumPy matrix
                    stroke_coords = [mathutils.Vector(pos) for pos in positions[start_idx:end_idx]]
                    if len(stroke_coords) < 3:
                        continue
                    points = positions.ravel()
                    local_triangles = mathutils.geometry.tessellate_polygon([stroke_coords])
                    st = None
                    if uv_attr:
                        st = uv_coordinates[start_idx:end_idx].ravel()
                    self._create_mesh(ob, i, start_idx, lyr, points, st, local_triangles, mat, rman_sg_gpencil, rman_sg_material)
                
                else:
                    points = positions[start_idx:end_idx].ravel()
                    widths = radii[start_idx:end_idx]                    
                    if mat and mat.grease_pencil.mode in ['DOTS', 'BOX']:
                        self._create_points(ob, i, lyr, points, widths, mat, rman_sg_gpencil, rman_sg_material, adjust_point=_ADJUST_POINT_)
                    else:
                        self._create_curve(ob, i, lyr, mat, points, widths, rman_sg_material, rman_sg_gpencil)