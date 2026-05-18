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

def _build_projection_basis(plane_normal):
    normal = Vector(plane_normal)
    ref = Vector((1, 0, 0))
    if abs(normal.dot(ref)) > 0.9:
        ref = Vector((0, 1, 0))
    u_axis = normal.cross(ref).normalized()
    v_axis = normal.cross(u_axis).normalized()

    return u_axis, v_axis    

def _tessellate_stroke_fill(stroke_pts_3d, plane_normal):
    """Tessellate a grease pencil stroke fill using Constrained Delaunay Triangulation.

    Projects 3D points onto the stroke plane for 2D tessellation, then maps
    results back to 3D. Handles self-intersecting polygons correctly.

    Args:
        stroke_pts_3d: Nx3 numpy array of 3D world-space positions
        plane_normal: the stroke plane normal (from _compute_stroke_plane)

    Returns:
        (points_3d, faces) where points_3d is an Nx3 array (may have more points
        than input if self-intersections exist) and faces is a list of tuples of
        vertex indices, or (None, None) on failure.
    """
    n = len(stroke_pts_3d)
    if n < 3:
        return None, None

    # Build a 2D projection basis from the plane normal
    u_axis, v_axis = _build_projection_basis(plane_normal)
    
    origin = stroke_pts_3d[0]
    pts_2d = []
    for p in stroke_pts_3d:
        d = Vector(p) - Vector(origin)
        pts_2d.append((d.dot(u_axis), d.dot(v_axis)))

    edges = [(i, (i + 1) % n) for i in range(n)]

    try:
        result = mathutils.geometry.delaunay_2d_cdt(pts_2d, edges, [], 2, 1e-6)
    except Exception:
        return None, None

    out_verts, _out_edges, out_faces, orig_verts, _orig_edges, _orig_faces = result

    if not out_faces:
        return None, None

    # Build 3D positions for all output vertices
    num_out = len(out_verts)
    pts_3d = np.empty((num_out, 3), dtype=np.float32)

    # Original vertices map directly
    for out_idx, orig_list in enumerate(orig_verts):
        if len(orig_list) >= 1 and orig_list[0] < n:
            pts_3d[out_idx] = stroke_pts_3d[orig_list[0]]
        else:
            # New vertex at an intersection point - reconstruct 3D from 2D
            ov = out_verts[out_idx]
            pts_3d[out_idx] = (np.array(origin, dtype=np.float32)
                               + float(ov[0]) * np.array(u_axis, dtype=np.float32)
                               + float(ov[1]) * np.array(v_axis, dtype=np.float32))

    return pts_3d, out_faces                                                                                                                                                  
                                                                                                                                                                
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
        for child in [rman_sg_gpencil.sg_node.GetChild(i) for i in range(0, rman_sg_gpencil.sg_node.GetNumChildren())]:
            for grandchild in [child.GetChild(i) for i in range(0, child.GetNumChildren())]:
                child.RemoveChild(grandchild)
                self.rman_scene.sg_scene.DeleteDagNode(grandchild)
            rman_sg_gpencil.sg_node.RemoveChild(child)
            self.rman_scene.sg_scene.DeleteDagNode(child)
        self._get_strokes_(ob, rman_sg_gpencil)                                                                                                                  
        return True  
    
    def _create_boxes(self, ob, i, lyr, points, widths, opacities, normal, mat, layer_sg, rman_sg_material):  
        pts = points.reshape(-1, 3)  
        nverts = []
        verts = []
        stroke_opacity = None
        mesh_sg = self.rman_scene.sg_scene.CreateMesh('%s-BOXES-%d' % (lyr.name, i))                          
        num_pts = int(len(points) / 3)

        u, v = _build_projection_basis(normal)      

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
            stroke_opacity.extend([opacities[j]] * 4)
            vert_idx += 4

        if opacities.any():
            stroke_opacity = np.repeat(opacities, 4)
                                                                                                                                                              
        mesh_sg.Define(num_pts, int(len(mesh_pts)), len(verts))                                                                                                      
        primvar = mesh_sg.GetPrimVars()                                                                                                                          
        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, mesh_pts, "vertex")                                                               
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_nvertices, nverts, "uniform")                                                              
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_vertices, verts, "facevarying")
        if stroke_opacity is not None:
            primvar.SetFloatDetail("stroke_opacity", stroke_opacity.data, "vertex")
        super().export_object_primvars(ob, primvar)                                                                                                              
        mesh_sg.SetPrimVars(primvar)                                                                                                                             
        if rman_sg_material:
            if mat.renderman.rman_material_override:
                scenegraph_utils.set_material(mesh_sg, rman_sg_material.sg_node, rman_sg_material, mat=mat, ob=ob)
            else:
                scenegraph_utils.set_material(mesh_sg, rman_sg_material.sg_stroke_mat, rman_sg_material, mat=mat, ob=ob)
        layer_sg.AddChild(mesh_sg)     
                                                                                                                                                            
    def _create_dots(self, ob, i, lyr, points, widths, opacities, mat, layer_sg, rman_sg_material):                                            
        num_pts = int(len(points) / 3)                                                                       
                                                                                                                                                                                                                                                                                        
        points_sg = self.rman_scene.sg_scene.CreatePoints("%s-DOTS-%d" % (lyr.name, i))
        points_sg.Define(num_pts)                                                                                                                                
        primvar = points_sg.GetPrimVars()                                                                                                                        
        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, points.data, "vertex")                                                                       
        primvar.SetFloatDetail(self.rman_scene.rman.Tokens.Rix.k_width, widths.data, "vertex")
        primvar.SetFloatDetail("stroke_opacity", opacities.data, "vertex")
        super().export_object_primvars(ob, primvar)                                                                                                              
        points_sg.SetPrimVars(primvar)                                                                                                                           
        if rman_sg_material: 
            if mat.renderman.rman_material_override:
                scenegraph_utils.set_material(points_sg, rman_sg_material.sg_node, rman_sg_material, mat=mat, ob=ob)
            else:
                scenegraph_utils.set_material(points_sg, rman_sg_material.sg_stroke_mat, rman_sg_material, mat=mat, ob=ob)
        layer_sg.AddChild(points_sg)                                                                                                              
                                                                                                                                                                
    def _create_mesh(self, ob, i, lyr, points, st, opacities, faces, mat, layer_sg, rman_sg_material):
        nverts = []
        verts = []
        mesh_sg = self.rman_scene.sg_scene.CreateMesh('%s-MESH-%d' % (lyr.name, i))
        num_pts = int(len(points) / 3)

        for face in faces:
            nverts.append(len(face))
            for idx in face:
                verts.append(int(idx))

        mesh_sg.Define(len(faces), num_pts, len(verts))                                                                                                      
        primvar = mesh_sg.GetPrimVars()                                                                                                                          
        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, points.data, "vertex")                                                               
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_nvertices, nverts, "uniform")                                                              
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_vertices, verts, "facevarying")
        primvar.SetFloatDetail("stroke_opacity", opacities.data, "vertex")
        if st is not None:                                                                                                                                       
            primvar.SetFloatArrayDetail("st", st.data, 2, "vertex")                                                                                              
        super().export_object_primvars(ob, primvar)                                                                                                              
        mesh_sg.SetPrimVars(primvar)                                                                                                                             
        if rman_sg_material:
            if mat.renderman.rman_material_override:
                scenegraph_utils.set_material(mesh_sg, rman_sg_material.sg_node, rman_sg_material, mat=mat, ob=ob)
            else:
                scenegraph_utils.set_material(mesh_sg, rman_sg_material.sg_fill_mat, rman_sg_material, mat=mat, ob=ob)
        layer_sg.AddChild(mesh_sg)                                                                                                                
                                                                                                                                                                
    def _create_curve(self, ob, i, lyr, mat, points, widths, opacities, normal_vec, rman_sg_material, layer_sg):                                                                 
        pts = points.reshape(-1, 3)
        diffs = np.diff(pts, axis=0)
        segment_lengths = np.linalg.norm(diffs, axis=1)
        curve_length = np.sum(segment_lengths)

        pts = np.concatenate([pts[:1], pts, pts[-1:]])                                                                                                           
        widths = np.concatenate([widths[:1], widths, widths[-1:]])
        opacities = np.concatenate([opacities[:1], opacities, opacities[-1:]])
        points = pts.ravel()                                                                                                                                     
                                                                                                                                                                
        vertsArray = [int(len(points) / 3)]                                                                                                                      
        curves_sg = self.rman_scene.sg_scene.CreateCurves("%s-STROKE-%d" % (lyr.name, i))
        curves_sg.Define(self.rman_scene.rman.Tokens.Rix.k_cubic, "nonperiodic", "catmull-rom",                                                                  
                        len(vertsArray), int(len(points) / 3))                                                                                                   
        primvar = curves_sg.GetPrimVars()                                                                                                                        
        primvar.SetPointDetail(self.rman_scene.rman.Tokens.Rix.k_P, points.data, "vertex")                                                                       
        primvar.SetIntegerDetail(self.rman_scene.rman.Tokens.Rix.k_Ri_nvertices, vertsArray, "uniform")                                                          
        primvar.SetFloatDetail(self.rman_scene.rman.Tokens.Rix.k_width, widths.data, "vertex")
        primvar.SetFloatDetail("stroke_opacity", opacities.data, "vertex")
        primvar.SetIntegerDetail("cruveID", i, "constant")
        primvar.SetFloatDetail("curveLength", float(curve_length), "constant")
        if normal_vec is not None:    
            primvar.SetNormalDetail("N", normal_vec.data, "constant")
        super().export_object_primvars(ob, primvar)                                                                                                              
        curves_sg.SetPrimVars(primvar)                                                                                                                           
        if rman_sg_material:
            if mat.renderman.rman_material_override:
                scenegraph_utils.set_material(curves_sg, rman_sg_material.sg_node, rman_sg_material, mat=mat, ob=ob)
            elif mat.grease_pencil.show_fill:                                                                                                                                 
                scenegraph_utils.set_material(curves_sg, rman_sg_material.sg_fill_mat, rman_sg_material, mat=mat, ob=ob)
            else:
                scenegraph_utils.set_material(curves_sg, rman_sg_material.sg_stroke_mat, rman_sg_material, mat=mat, ob=ob)                      
        layer_sg.AddChild(curves_sg)                                                                                                              
                                                                                                                                                                
    def _get_strokes_(self, ob, rman_sg_gpencil):
        gp_ob = ob.data
        material_slots = ob.material_slots

        # Use camera view direction as the reference for consistent
        # z-offset direction across all layers
        cam_ob = self.rman_scene.bl_scene.camera
        if cam_ob:
            # Camera looks along its local -Z axis
            cam_forward = cam_ob.matrix_world.to_quaternion() @ Vector((0, 0, -1))
            view_ref = np.array(cam_forward, dtype=np.float32)
        else:
            view_ref = None

        visible_lyr_idx = 0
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

            opacities = np.empty(num_points, dtype=np.float32)                                                                                                                                                                                                                                                           
            opacity_attr = drawing.attributes.get('opacity')                                                                                                                                                                                                                                                             
            if opacity_attr:                                                                                                                                                                                                                                                                                             
                opacity_attr.data.foreach_get('value', opacities)                                                                                                                                                                                                                                                        
            else:                                                                                                                                                                                                                                                                                                        
                opacities.fill(1.0)            

            cyclic_flags = np.empty(num_curves, dtype=np.bool_)                                                          
            drawing.attributes['cyclic'].data.foreach_get('value', cyclic_flags)                                   
                                                                                                                                                                
            mat_index_attr = drawing.attributes.get("material_index")                                                                                            
                                                                                                                                                                
            uv_attr = drawing.attributes.get("uv_fac")                                                                                                           
            uv_coordinates = None                                                                            
            if uv_attr:                                                                                                                                          
                uv_coordinates = np.empty(num_points * 2, dtype=np.float32)                                                                                      
                uv_attr.data.foreach_get('vector', uv_coordinates)
                uv_coordinates = uv_coordinates.reshape(-1, 2)                                                                                                   

            lpe_lyr_name = "%s_%s_%d" % (ob.name, lyr.name, visible_lyr_idx)
            layer_sg = self.rman_scene.sg_scene.CreateGroup(lpe_lyr_name)
            attrs = layer_sg.GetAttributes()
            attrs.SetString("identifier:lpegroup", lpe_lyr_name)
            layer_sg.SetAttributes(attrs)

            rman_sg_gpencil.sg_node.AddChild(layer_sg)
            rman_sg_gpencil.layer_groups.append(layer_sg)
            rman_sg_gpencil.layer_info.append({
                "layer_idx": visible_lyr_idx, 
                "name": lyr.name, 
                "object": ob.name,
                "blend_mode": lyr.blend_mode, 
                "opacity": lyr.opacity
            })
            visible_lyr_idx += 1
            for i in range(num_curves):
                start_idx = curve_offsets[i]
                end_idx = curve_offsets[i + 1]
                is_cyclic = bool(cyclic_flags[i])

                # apply z-offset along plane normal to prevent coplanar Z-fighting
                stroke_pts_raw = positions[start_idx:end_idx]
                world_mat = np.array(ob.matrix_world, dtype=np.float32).reshape(4, 4)
                ones = np.ones((len(stroke_pts_raw), 1), dtype=np.float32)
                stroke_pts_raw = (np.hstack([stroke_pts_raw, ones]) @ world_mat.T)[:, :3]

                plane = _compute_stroke_plane(stroke_pts_raw)
                normal_vec = None
                if plane is not None:
                    normal_vec = np.array(plane[0], dtype=np.float32)

                    # Flip normal to face the camera (same direction as view)
                    if view_ref is not None and np.dot(normal_vec, view_ref) < 0:
                        normal_vec = -normal_vec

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

                stroke_opacities = opacities[start_idx:end_idx]                                                                                                                                                                                                                                                
                if has_fill:
                    ## Not sure if this is needed. 

                    #if not is_cyclic:
                    #    stroke_coords = [Vector(pos) for pos in stroke_pts]    
                    #    stroke_coords.append(stroke_coords[0])
                    #else:
                    #    stroke_coords = [Vector(pos) for pos in stroke_pts]                                      
                    #    if stroke_coords[0] != stroke_coords[-1]:
                    #        stroke_coords.append(stroke_coords[0])

                    stroke_coords = [Vector(pos) for pos in stroke_pts]
                    local_triangles = mathutils.geometry.tessellate_polygon([stroke_coords])
                    if not local_triangles:
                        continue         

                    points_flat = np.ascontiguousarray(fill_pts.ravel())
                    st = None
                    if uv_coordinates is not None:
                        # CDT may add vertices; only original verts have UVs
                        uv_slice = uv_coordinates[start_idx:end_idx]
                        num_orig = end_idx - start_idx
                        if len(fill_pts) > num_orig:
                            pad = np.zeros((len(fill_pts) - num_orig, 2), dtype=np.float32)
                            uv_slice = np.vstack([uv_slice, pad])
                        st = uv_slice.ravel()
                    # Extend opacities for any new intersection vertices
                    if len(fill_pts) > len(stroke_opacities):
                        pad = np.ones(len(fill_pts) - len(stroke_opacities), dtype=np.float32)
                        fill_opacities = np.concatenate([stroke_opacities, pad])
                    else:
                        fill_opacities = stroke_opacities
                    self._create_mesh(ob, i, lyr, points_flat, st, fill_opacities,
                                    local_triangles, mat, layer_sg, rman_sg_material)   
                                                                                                                              
                elif has_stroke:                                                                                                                                                                                                                                   
                    points = np.ascontiguousarray(stroke_pts.ravel())
                    widths = radii[start_idx:end_idx].copy()
                    if gp_mode == 'BOX':
                        if plane is not None:
                            self._create_boxes(ob, i, lyr, points, widths, stroke_opacities, normal_vec, mat,
                                            layer_sg, rman_sg_material)
                        else:
                            widths = widths * 2.0
                            self._create_dots(ob, i, lyr, points, widths, stroke_opacities, mat,                                                                                     
                                            layer_sg, rman_sg_material)

                    elif gp_mode == 'DOTS' or int(len(points)/3) < 2:
                        widths = widths * 2.0
                        self._create_dots(ob, i, lyr, points, widths, stroke_opacities, mat,                                                                                     
                                        layer_sg, rman_sg_material)
                       
                    else: 
                        widths = widths * 2.0
                        self._create_curve(ob, i, lyr, mat, points, widths, stroke_opacities,
                                        normal_vec, rman_sg_material, layer_sg)                        