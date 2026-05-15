from .rman_translator import RmanTranslator                                                                                                                      
from ..rman_sg_nodes.rman_sg_gp import RmanSgGreaseP                                                         
from ..rfb_utils import object_utils                                                                                                                             
from ..rfb_utils import scenegraph_utils                                                                                                                         
from mathutils import Vector                                                                                                                                     
import mathutils                                                                                                                                                 
                                                                                                                                                                
import numpy as np                                                                                                                                               
                                                                                 
LAYER_Z_OFFSET = 0.001                                                                                                                                         
CURVE_Z_OFFSET = 0.00001
                                                                                                                                                                
                                                                                                                                                                
def _compute_stroke_plane(pts):                                                                                                                                  
    if len(pts) < 3:                                                                                                                                             
        return None                                                                                                                                              
    p0 = pts[0].astype(np.float64)
    for i in range(1, len(pts) - 1):                                                                                                                             
        v1 = pts[i].astype(np.float64) - p0                                                                                                                      
        v2 = pts[i + 1].astype(np.float64) - p0                                                                                                                  
        normal = np.cross(v1, v2)                                                                                                                                
        length = np.linalg.norm(normal)                                                                                                                          
        if length > 1e-10:                                                                                                                                       
            normal /= length                                                                                 
            return (normal, np.dot(normal, p0))                                                                                                                  
    return None                                                                                                                                                  
                                                                                                                                                                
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
        for c in [rman_sg_gpencil.sg_node.GetChild(i) for i in range(0, rman_sg_gpencil.sg_node.GetNumChildren())]:
            rman_sg_gpencil.sg_node.RemoveChild(c)                                                                                                               
            self.rman_scene.sg_scene.DeleteDagNode(c)                                                                                                            
        self._get_strokes_(ob, rman_sg_gpencil)                                                                                                                  
        return True  
    
    def _create_boxes(self, ob, i, lyr, points, widths, normal, mat, rman_sg_gpencil, rman_sg_material):  
        pts = points.reshape(-1, 3)  
        nverts = []                                                                                                                                              
        verts = []                                                                                                                                               
        mesh_sg = self.rman_scene.sg_scene.CreateMesh('%s-BOXES-%d' % (lyr.name, i))                          
        num_pts = int(len(points) / 3)

        # create vectors in the u and v direction
        # of the plane that has this input normal
        normal = Vector(normal)                                                                                                                                      
        # pick a reference that isn't parallel to normal                                                                                                             
        ref = Vector((1, 0, 0))                                                                                                                                      
        if abs(normal.dot(ref)) > 0.9:                                                                                                                               
            ref = Vector((0, 1, 0))                                                                                                                                  
        u = normal.cross(ref).normalized()                                                                                                                           
        v = normal.cross(u).normalized()        

        mesh_pts = []    
        vert_idx = 0  

        # generate points to create a tiny square
        # where the stroke point is the center                                                                                                                                                        
        for j, pt in enumerate(pts):
            p = Vector(pt)         
            w = widths[j]
            mesh_pt = [                                                                                                                                                     
                p + u * w + v * w,   # top right                                                                                                                         
                p - u * w + v * w,   # top left                                                                                                                          
                p - u * w - v * w,   # bottom left                                                                                                                       
                p + u * w - v * w,   # bottom right                                                                                                                      
            ]         
            mesh_pts.extend(mesh_pt)
            nverts.append(4)
            verts.extend([vert_idx, vert_idx+1, vert_idx+2, vert_idx+3])
            vert_idx += 4
                                                                                                                                                              
        mesh_sg.Define(num_pts, int(len(mesh_pts)), len(verts))                                                                                                      
        primvar = mesh_sg.GetPrimVars()                                                                                                                          
        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, mesh_pts, "vertex")                                                               
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_nvertices, nverts, "uniform")                                                              
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_vertices, verts, "facevarying")                                                                                                                                                        
        super().export_object_primvars(ob, primvar)                                                                                                              
        mesh_sg.SetPrimVars(primvar)                                                                                                                             
        if rman_sg_material:
            scenegraph_utils.set_material(mesh_sg, rman_sg_material.sg_stroke_mat, rman_sg_material, mat=mat, ob=ob)
        rman_sg_gpencil.sg_node.AddChild(mesh_sg)     
                                                                                                                                                            
    def _create_dots(self, ob, i, lyr, points, widths, mat, rman_sg_gpencil, rman_sg_material):                                            
        num_pts = int(len(points) / 3)                                                                       
                                                                                                                                                                                                                                                                                        
        points_sg = self.rman_scene.sg_scene.CreatePoints("%s-DOTS-%d" % (lyr.name, i))
        points_sg.Define(num_pts)                                                                                                                                
        primvar = points_sg.GetPrimVars()                                                                                                                        
        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, points.data, "vertex")                                                                       
        primvar.SetFloatDetail(self.rman_scene.rman.Tokens.Rix.k_width, widths.data, "vertex")                                                                   
        super().export_object_primvars(ob, primvar)                                                                                                              
        points_sg.SetPrimVars(primvar)                                                                                                                           
        if rman_sg_material:                                                                                                                                     
            scenegraph_utils.set_material(points_sg, rman_sg_material.sg_stroke_mat, rman_sg_material, mat=mat, ob=ob)                                            
        rman_sg_gpencil.sg_node.AddChild(points_sg)                                                                                                              
                                                                                                                                                                
    def _create_mesh(self, ob, i, lyr, points, st, triangles, mat, rman_sg_gpencil, rman_sg_material):                                        
        nverts = []                                                                                                                                              
        verts = []                                                                                                                                               
        mesh_sg = self.rman_scene.sg_scene.CreateMesh('%s-MESH-%d' % (lyr.name, i))                          
        num_pts = int(len(points) / 3)                                                                                                                   
                                                                                                                                                                
        for local_tri in triangles:                                                                                                                                                                                                                                      
            nverts.append(3)
            verts.append(int(local_tri[0]))                                                                                                                              
            verts.append(int(local_tri[1]))                                                                                                                              
            verts.append(int(local_tri[2]))                                                                                                                              
                                                                                                                                                                
        mesh_sg.Define(len(triangles), num_pts, len(verts))                                                                                                      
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
        pts = points.reshape(-1, 3)                                                                                                                              
        pts = np.concatenate([pts[:1], pts, pts[-1:]])                                                                                                           
        widths = np.concatenate([widths[:1], widths, widths[-1:]])                                                                                               
        points = pts.ravel()                                                                                                                                     
                                                                                                                                                                
        vertsArray = [int(len(points) / 3)]                                                                                                                      
        curves_sg = self.rman_scene.sg_scene.CreateCurves("%s-STROKE-%d" % (lyr.name, i))                                                                        
        i += 1                                                                                                                                                   
        curves_sg.Define(self.rman_scene.rman.Tokens.Rix.k_cubic, "nonperiodic", "catmull-rom",                                                                  
                        len(vertsArray), int(len(points) / 3))                                                                                                   
        primvar = curves_sg.GetPrimVars()                                                                                                                        
        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, points.data, "vertex")                                                                       
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_nvertices, vertsArray, "uniform")                                                          
        primvar.SetFloatDetail(self.rman_scene.rman.Tokens.Rix.k_width, widths.data, "vertex")                                                                   
        super().export_object_primvars(ob, primvar)                                                                                                              
        curves_sg.SetPrimVars(primvar)                                                                                                                           
        if rman_sg_material:
            if mat.grease_pencil.show_fill:                                                                                                                                 
                scenegraph_utils.set_material(curves_sg, rman_sg_material.sg_fill_mat, rman_sg_material, mat=mat, ob=ob)
            else:
                scenegraph_utils.set_material(curves_sg, rman_sg_material.sg_stroke_mat, rman_sg_material, mat=mat, ob=ob)                      
        rman_sg_gpencil.sg_node.AddChild(curves_sg)                                                                                                              
                                                                                                                                                                
    def _get_strokes_(self, ob, rman_sg_gpencil):                                                                                                                
        gp_ob = ob.data                                                                                                                                          
        material_slots = ob.material_slots                                                                                                                       
                                                                                                                                                                
        for layer_idx, lyr in enumerate(gp_ob.layers):                                                                                                           
            if lyr.hide:                                                                                                                                         
                continue                                                                                                                                         
            frame = lyr.current_frame()                                                                      
            if not frame:                                                                                                                                        
                continue
            drawing = frame.drawing                                                                                                                              
                                                                                                                                                                
            num_curves = drawing.attributes.domain_size('CURVE')                                                                                                 
            num_points = drawing.attributes.domain_size('POINT')

            if num_curves == 0 or num_points == 0:                                                                                                                           
                continue                                                                                                             
                                                                                                                                                                
            curve_offsets = np.empty(num_curves + 1, dtype=np.int32)                                                                                             
            drawing.curve_offsets.foreach_get('value', curve_offsets)                                                                                            
                                                                                                                                                                
            positions = np.empty(num_points * 3, dtype=np.float32)                                                                                               
            drawing.attributes['position'].data.foreach_get('vector', positions)                                                                                 
            positions = positions.reshape(-1, 3)                                                                                                                 
                                                                                                            
            radii = np.empty(num_points, dtype=np.float32)                                                                                                       
            drawing.attributes['radius'].data.foreach_get('value', radii) 

            cyclic_flags = np.empty(num_curves, dtype=np.bool_)                                                          
            drawing.attributes['cyclic'].data.foreach_get('value', cyclic_flags)                                   
                                                                                                                                                                
            mat_index_attr = drawing.attributes.get("material_index")                                                                                            
                                                                                                                                                                
            uv_attr = drawing.attributes.get("uv_fac")                                                                                                           
            uv_coordinates = None                                                                            
            if uv_attr:                                                                                                                                          
                uv_coordinates = np.empty(num_points * 2, dtype=np.float32)                                                                                      
                uv_attr.data.foreach_get('vector', uv_coordinates)
                uv_coordinates = uv_coordinates.reshape(-1, 2)                                                                                                   

            layer_normal = None                                                                                                                                                                
            for i in range(num_curves):                                                                                                                          
                start_idx = curve_offsets[i]                                                                                                                     
                end_idx = curve_offsets[i + 1]      
                is_cyclic = bool(cyclic_flags[i])                                                                                                             


                # apply z-offset along plane normal to prevent coplanar Z-fighting     
                #
                stroke_pts_raw = positions[start_idx:end_idx] 
                world_mat = np.array(ob.matrix_world, dtype=np.float32).reshape(4, 4)                                        
                ones = np.ones((len(stroke_pts_raw), 1), dtype=np.float32)                                                                                                           
                stroke_pts_raw = (np.hstack([stroke_pts_raw, ones]) @ world_mat.T)[:, :3]                                                                                                                    
                
                plane = _compute_stroke_plane(stroke_pts_raw)    
                if plane is not None:                                                                                                                                                                
                    normal_vec = np.array(plane[0], dtype=np.float32)
                                                                                               
                    # first valid stroke sets the reference direction for this layer                                                                                         
                    if layer_normal is None:                                                                                                                                 
                        layer_normal = normal_vec.copy()                                                                                                                     
                    elif np.dot(normal_vec, layer_normal) < 0:                                              
                        normal_vec = -normal_vec  # flip to match layer reference 

                    offset = -(layer_idx * LAYER_Z_OFFSET + i * CURVE_Z_OFFSET)
                    stroke_pts = stroke_pts_raw + normal_vec * offset                                                                                                    
                else:                                                                                                                                                            
                    stroke_pts = stroke_pts_raw.copy()                                                                                                                                                                                                                                                    
                                                                                                                                                            
                slot_idx = mat_index_attr.data[i].value if mat_index_attr else 0                                                                                 
                mat = None                                                                                                                                       
                rman_sg_material = None                                                                                                                          
                is_hide = False          
                has_fill = False
                has_stroke = False
                gp_mode = 'LINES'
                if slot_idx < len(material_slots) and material_slots[slot_idx].material:                                                                         
                    mat = material_slots[slot_idx].material                                                                                                                                                                         
                    if hasattr(mat, 'grease_pencil'):
                        if mat.grease_pencil.hide:
                            is_hide = True
                        else:
                            rman_sg_material = self.rman_scene.rman_materials.get(mat.original, None)                                                                                                             
                            has_fill = mat.grease_pencil.show_fill and mat.grease_pencil.fill_color[3] > 0.0
                            has_stroke = mat.grease_pencil.show_stroke                                                                                               
                            gp_mode = mat.grease_pencil.mode

                if is_hide:
                    continue
                                                                                                                                                                                                                                                
                if has_fill:
                    if not is_cyclic:
                        stroke_coords = [Vector(pos) for pos in stroke_pts]    
                        stroke_coords.append(stroke_coords[0])
                    else:
                        stroke_coords = [Vector(pos) for pos in stroke_pts]                                      
                        if stroke_coords[0] != stroke_coords[-1]:
                            stroke_coords.append(stroke_pts[0])
                                                                                                                                                                                                                                             
                    stroke_coords = [Vector(pos) for pos in stroke_pts]                                      
                    local_triangles = mathutils.geometry.tessellate_polygon([stroke_coords])                     
                    if not local_triangles:                                                           
                        continue         

                    points_flat = np.ascontiguousarray(stroke_pts.ravel())                                                                                       
                    st = None
                    if uv_coordinates is not None:                                                                                                               
                        st = uv_coordinates[start_idx:end_idx].ravel()                                                                                           
                    self._create_mesh(ob, i, lyr, points_flat, st,                                                                                            
                                    local_triangles, mat, rman_sg_gpencil, rman_sg_material)   
                                                                                                                              
                elif has_stroke:                                                                                                                                                                                                                                   
                    points = np.ascontiguousarray(stroke_pts.ravel())
                    widths = radii[start_idx:end_idx].copy()
                    if gp_mode == 'BOX':
                        if layer_normal is not None:
                            self._create_boxes(ob, i, lyr, points, widths, layer_normal, mat,
                                            rman_sg_gpencil, rman_sg_material)
                        else:
                            widths = widths * 2.0
                            self._create_dots(ob, i, lyr, points, widths, mat,                                                                                     
                                            rman_sg_gpencil, rman_sg_material)

                    elif gp_mode == 'DOTS':
                        widths = widths * 2.0
                        self._create_dots(ob, i, lyr, points, widths, mat,                                                                                     
                                        rman_sg_gpencil, rman_sg_material)
                       
                    else: 
                        widths = widths * 2.0
                        self._create_curve(ob, i, lyr, mat, points, widths,                                                                                      
                                        rman_sg_material, rman_sg_gpencil)                        