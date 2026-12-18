import numpy as np
from ..rman_constants import BLENDER_41

class RmanMesh:
    def __init__(self, *args, **kwargs):
        self.nverts = args[0]
        self.verts = args[1]
        self.P = args[2]
        self.N = args[3]

        self.npolys = len(self.nverts)
        self.npoints = int(len(self.P) / 3)
        self.numnverts = len(self.verts)
        if self.N is not None:
            self.nnormals = int(len(self.N) / 3)

    def __eq__(self, other):
      return (np.array_equal(self.nverts, other.nverts) and                                                    
              np.array_equal(self.verts, other.verts) and                                                                                                          
              np.array_equal(self.P, other.P) and                                                                                                                  
              np.array_equal(self.N, other.N)) 


def get_mats_faces(nverts, material_ids):
    mats = {}                                                                                                                                                    
    unique_ids = np.unique(material_ids)                                                                                                                         
    for mat_id in unique_ids:      
        mats[int(mat_id)] = np.where(material_ids == mat_id)[0].astype(np.int32)                                                                                                  
    return mats    

def is_multi_material(ob, mesh):
    if len(ob.data.materials) < 2 or len(mesh.polygons) == 0:
        return False

    # use 0 as the first material index not the material
    # index of the first polygon
    # all the faces could be set to a different material
    first_mat = 0 #mesh.polygons[0].material_index
    has_geo_nodes = any(m.type == 'NODES' for m in ob.original.modifiers)
    if has_geo_nodes:
        # if this object has geometry nodes, the material used is the last one
        first_mat = len(ob.material_slots)-1
    material_ids = np.zeros(len(mesh.polygons), dtype=np.int32)                                                                                                  
    mesh.polygons.foreach_get("material_index", material_ids)                                                                                                    
    return not np.all(material_ids == first_mat)

def get_material_ids(ob, geo):        
    fast_material_ids = np.zeros(len(geo.polygons), dtype=np.int32)
    geo.polygons.foreach_get("material_index", fast_material_ids)
    material_ids = fast_material_ids
    return material_ids

def get_mesh_points_(mesh):
    '''
    Get just the points for the input mesh.

    Arguments:
    mesh (bpy.types.Mesh) - Blender mesh

    Returns:
    (numpy.ndarray) - the points on the mesh
    '''

    nvertices = len(mesh.vertices)
    P = np.zeros(nvertices*3, dtype=np.float32)
    mesh.vertices.foreach_get('co', P)
    return P

def get_mesh(mesh, get_normals=False):
    '''
    Get the basic primvars needed to render a mesh.

    Arguments:
    mesh (bpy.types.Mesh) - Blender mesh
    get_normals (bool) - Whether or not normals are needed

    Returns:
    (list) - this includes nverts (the number of vertices for each face), 
            vertices list, points, and normals
    '''

    P = get_mesh_points_(mesh)
    N = None  

    npolygons = len(mesh.polygons)
    fastnvertices = np.zeros(npolygons, dtype=np.int32)
    mesh.polygons.foreach_get('loop_total', fastnvertices)
    nverts = fastnvertices

    loops = len(mesh.loops)
    fastvertices = np.zeros(loops, dtype=np.int32)
    mesh.loops.foreach_get('vertex_index', fastvertices)
    verts = fastvertices

    if get_normals:
        if BLENDER_41:
            # Blender 4.1 no longer has the calc_normals_split function
            # It's recommended to always use the corner_normals collection
            fastnormals = np.zeros(loops*3, dtype=np.float32)
            mesh.corner_normals.foreach_get('vector', fastnormals)
            N = fastnormals                
        else:
            fastsmooth = np.zeros(npolygons, dtype=np.int32)
            mesh.polygons.foreach_get('use_smooth', fastsmooth)

            if mesh.use_auto_smooth or True in fastsmooth:
                mesh.calc_normals_split()
                fastnormals = np.zeros(loops*3, dtype=np.float32)
                mesh.loops.foreach_get('normal', fastnormals)
                N = fastnormals
            else:        
                fastnormals = np.zeros(npolygons*3, dtype=np.float32)
                mesh.polygons.foreach_get('normal', fastnormals)
                N = fastnormals

    rman_mesh = RmanMesh(nverts, verts, P, N)
    return rman_mesh