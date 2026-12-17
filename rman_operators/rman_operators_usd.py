import bpy
import os 
import math
import mathutils

from bpy.props import StringProperty, BoolProperty, FloatProperty, EnumProperty, IntProperty
from ..rfb_utils import register_utils
from ..rfb_utils import string_utils
from ..rfb_utils import object_utils
from ..rfb_logger import rfb_log
from ..rfb_utils.property_utils import __GAINS_TO_ENABLE__, __LOBES_ENABLE_PARAMS__
from pxr import Usd, UsdShade, UsdGeom, UsdLux, Sdf
from pxr import Gf, Vt, Kind

class PRMAN_OT_ImportUSDAssets(bpy.types.Operator):
    """Import RenderMan Assets from a USD file"""

    bl_idname = "renderman.import_usd_assets"
    bl_label = "Import RenderMan USD Assets "
    bl_description = "Import RenderMan assets from a USD file. This will also import geometry and camSDFeras etc. using Blender's import function. Note, not all features are supported."
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(subtype="FILE_PATH")
    filename: StringProperty(subtype="FILE_NAME", default="")
    filter_glob: StringProperty(
        default="*.usd;*.usda;*.usdc;*.usdz",
        options={'HIDDEN'}
    )

    scale: FloatProperty(
        name="Scale",
        default=1.0,
        description="Value by which to enlarge or shrink the objects with respect to the world's origin"
    )

    assign_to_objects: BoolProperty(
        name="Assign to Objects",
        description="Assign imported materials to matching scene objects based on USD material bindings",
        default=True
    )

    import_lights: BoolProperty(
        name="Import Lights",
        description="Import USD lights as RenderMan lights",
        default=True
    )

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if not self.filepath:
            self.report({'ERROR'}, "No file selected")
            return {'CANCELLED'}
        
        # first, import the geometry, cameras etc.
        bpy.ops.wm.usd_import(
            filepath=self.filepath,
            scale=self.properties.scale,
            import_lights=False,
            import_materials=False
        )        

        result = import_materials_from_usd(self.filepath, context, self.assign_to_objects)
        if result['error']:
            self.report({'ERROR'}, result['error'])
            return {'CANCELLED'}

        # Open stage for lights and subdiv import
        stage = Usd.Stage.Open(self.filepath)

        # Import lights
        light_count = 0
        if self.import_lights and stage:
            try:
                light_count = import_lights_from_usd(stage, context)
            except Exception as e:
                rfb_log().warning(f"Light import error: {e}")

        # Import sample/display filters
        import_filters(stage, context)

        # Apply rman attributes USD to matching Blender meshes
        mesh_count = 0
        if stage:
            mesh_count = apply_rman_attributes_from_usd(stage)

        mat_count = result['materials_created']
        bind_count = result['bindings_applied']
        parts = [f"{mat_count} material(s)"]
        if bind_count:
            parts.append(f"{bind_count} binding(s)")
        if light_count:
            parts.append(f"{light_count} light(s)")
        if mesh_count:
            parts.append(f"{mesh_count} mesh(es)")
        self.report({'INFO'}, f"Imported {', '.join(parts)}")
        return {'FINISHED'}


def import_materials_from_usd(filepath, context, assign_to_objects=True):
    """Main entry point for USD material import.

    Returns:
        dict with keys: materials_created, bindings_applied, error
    """

    result = {'materials_created': 0, 'bindings_applied': 0, 'error': None}
    usd_dir = os.path.dirname(os.path.abspath(filepath))

    try:
        stage = Usd.Stage.Open(filepath)
    except Exception as e:
        result['error'] = f"Failed to open USD file: {e}"
        return result

    if stage is None:
        result['error'] = "Failed to open USD file"
        return result

    # Collect material bindings: {material_path: [geometry_prim_paths]}
    bindings = collect_material_bindings(stage)
    rfb_log().info(f"Found {len(bindings)} material binding(s) in USD file")

    if not bindings:
        # No bindings found via geometry traversal, try finding materials directly
        for prim in stage.Traverse():
            if prim.IsA(UsdShade.Material):
                mat_path = str(prim.GetPath())
                if mat_path not in bindings:
                    bindings[mat_path] = []
                    rfb_log().info(f"Found unbound material: {mat_path}")

    # Import each material
    created_materials = {}
    for mat_path in bindings.keys():
        mat_prim = stage.GetPrimAtPath(mat_path)
        if not mat_prim.IsValid():
            rfb_log().warning(f"Material prim not found: {mat_path}")
            continue

        node_graph = read_shader_network(mat_prim)
        if node_graph is None:
            rfb_log().warning(f"Could not read shader network for: {mat_path}")
            continue

        rfb_log().info(
            f"Material '{mat_prim.GetName()}': bxdf={node_graph['bxdf']['shader_id']}, "
            f"{len(node_graph['patterns'])} pattern(s), "
            f"{len(node_graph['connections'])} connection(s)"
        )

        mat_name = mat_prim.GetName()
        bl_material = create_blender_material(mat_name, node_graph, usd_dir)
        if bl_material:
            created_materials[mat_path] = bl_material
            result['materials_created'] += 1

    # Assign materials to objects
    if assign_to_objects:
        result['bindings_applied'] = bind_materials_to_objects(
            bindings, created_materials, context
        )

    return result


USD_TO_RMAN_SUBDIV_SCHEME = {
    'catmullClark': 'catmull-clark',
    'loop': 'loop',
    'bilinear': 'bilinear',
}


def apply_rman_attributes_from_usd(stage):
    """Find USD meshes apply rman attributes to matching Blender objects.

    Args:
        stage: Usd.Stage

    Returns:
        int: number of meshes updated
    """
    count = 0

    # Build lookup of Blender mesh objects by name
    objects_by_name = {}
    for obj in bpy.data.objects:
        if obj.type == 'MESH':
            objects_by_name[obj.name] = obj
            # Also index by base name (without .001 suffix)
            base = obj.name.rsplit('.', 1)[0] if '.' in obj.name and obj.name.rsplit('.', 1)[1].isdigit() else obj.name
            if base not in objects_by_name:
                objects_by_name[base] = obj

    for prim in stage.Traverse():
        # Find matching Blender object
        prim_name = prim.GetName()
        bl_obj = objects_by_name.get(prim_name)
        if not bl_obj:
            # Try path components
            for part in reversed(str(prim.GetPath()).strip('/').split('/')):
                bl_obj = objects_by_name.get(part)
                if bl_obj:
                    break

        if not bl_obj:
            continue

        primv_api = UsdGeom.PrimvarsAPI(prim)

        # Get all primvars defined directly on this mesh
        all_primvars = primv_api.GetPrimvars()

        for pv in all_primvars:
            name = pv.GetPrimvarName()
            if not name.startswith('ri:attributes'):
                continue
            name = name[14:]
            interpol = pv.GetInterpolation()
            value = pv.Get()   
            is_set = False
            for prop_nm, prop_meta in bl_obj.renderman.prop_meta.items():
                if 'riattr' not in prop_meta and 'primvar' not in prop_meta:
                    continue

                if 'riattr' in prop_meta and name == prop_meta['riattr']:
                    setattr(bl_obj.renderman, prop_nm, value)
                    is_set = True
                elif 'primvar' in prop_meta and name == prop_meta['primvar']:
                    setattr(bl_obj.renderman, prop_nm, value)
            if is_set:
                continue

            pmeta = getattr(bl_obj.data.renderman, "prop_meta", dict())

            for prop_nm, prop_meta in pmeta.items():
                if 'primvar' not in prop_meta:
                    continue                
                if name == prop_meta['primvar']:
                    if 'widget' in prop_meta and prop_meta['widget'] in ["mapper", "popup"]:
                        setattr(bl_obj.data.renderman, prop_nm, str(value))
                    else:
                        setattr(bl_obj.data.renderman, prop_nm, value)                

        count += 1            

        if not prim.IsA(UsdGeom.Mesh):
            continue

        mesh = UsdGeom.Mesh(prim)
        scheme = mesh.GetSubdivisionSchemeAttr().Get()
        if not scheme or scheme == 'none':
            continue

        rman_scheme = USD_TO_RMAN_SUBDIV_SCHEME.get(scheme)
        if not rman_scheme:
            continue

        bl_obj.data.renderman.rman_subdiv_scheme = rman_scheme
        bl_obj.update_tag(refresh={'DATA'})
        rfb_log().info(f"Set subdivision scheme '{rman_scheme}' on '{bl_obj.name}'")

    return count


def collect_material_bindings(stage):
    """Traverse the USD stage and collect material bindings.

    Returns:
        dict: {material_prim_path (str): [geometry_prim_paths (str), ...]}
    """

    bindings = {}

    for prim in stage.Traverse():
        # Check geometry prims and xforms with direct bindings
        if not (prim.IsA(UsdGeom.Gprim) or prim.IsA(UsdGeom.Subset) or prim.IsA(UsdGeom.Xform)):
            continue

        binding_api = UsdShade.MaterialBindingAPI(prim)
        bound_material, _ = binding_api.ComputeBoundMaterial()
        if not bound_material:
            continue

        mat_path = str(bound_material.GetPath())
        geo_path = str(prim.GetPath())

        if mat_path not in bindings:
            bindings[mat_path] = []
        bindings[mat_path].append(geo_path)

    return bindings


def read_shader_network(material_prim):
    """Read a UsdShade.Material and extract its shader network.

    Returns:
        dict: {
            'bxdf': {'shader_id': str, 'params': dict, 'handle': str},
            'displacement': {'shader_id': str, 'params': dict, 'handle': str} or None,
            'patterns': [{'shader_id': str, 'params': dict, 'handle': str}, ...],
            'connections': [(from_handle, from_output, to_handle, to_input), ...]
        }
    """
    material = UsdShade.Material(material_prim)

    node_graph = {
        'bxdf': None,
        'displacement': None,
        'patterns': [],
        'connections': []
    }

    # Read surface (Bxdf) output - try RenderMan-specific output first, then generic
    surface_output = _get_material_output(material, 'surface')
    if surface_output:
        _read_connected_network(surface_output, node_graph, 'bxdf')

    # Read displacement output - try RenderMan-specific output first, then generic
    disp_output = _get_material_output(material, 'displacement')
    if disp_output:
        _read_connected_network(disp_output, node_graph, 'displacement')

    if node_graph['bxdf'] is None:
        return None

    return node_graph


def _get_material_output(material, output_type):
    """Get a material output, preferring the RenderMan render context.

    Args:
        material: UsdShade.Material
        output_type: 'surface' or 'displacement'

    Returns:
        UsdShade.Output or None
    """
    if output_type == 'surface':
        get_fn = material.GetSurfaceOutput
    else:
        get_fn = material.GetDisplacementOutput

    # Try RenderMan-specific render context first
    output = get_fn('ri')
    if output and _output_has_connection(output):
        return output

    # Fall back to generic output
    output = get_fn()
    if output and _output_has_connection(output):
        return output

    return None


def _output_has_connection(output):
    """Check if a UsdShade.Output has a valid connection."""
    try:
        connected_source = _get_connected_source(output)
        return connected_source is not None
    except:
        pass
    return False


def _get_connected_source(connectable_input_or_output):
    """Get the connected source prim and output name from a UsdShade input/output.

    Handles both old API (GetConnectedSource) and new API (GetConnectedSources).

    Returns:
        (Usd.Prim, str) tuple of (source_prim, source_output_name) or None
    """
  
    # Try new API first (GetConnectedSources returns ([ConnectionSourceInfo], [invalidPaths]))
    try:
        source_info = connectable_input_or_output.GetConnectedSources()
        if source_info and source_info[0]:
            src = source_info[0][0]
            prim = src.source.GetPrim()
            if prim.IsValid():
                return (prim, str(src.sourceName))
    except (AttributeError, IndexError, TypeError):
        pass

    # Try old API (GetConnectedSource returns (source, sourceName, sourceType))
    try:
        result = connectable_input_or_output.GetConnectedSource()
        if result and result[0]:
            prim = result[0].GetPrim()
            if prim.IsValid():
                return (prim, str(result[1]))
    except (AttributeError, IndexError, TypeError):
        pass

    return None


def _read_connected_network(output, node_graph, role):
    """Recursively read a connected shader network starting from an output.

    Args:
        output: UsdShade.Output to follow
        node_graph: dict to populate
        role: 'bxdf' or 'displacement' for the root shader
    """
    connected = _get_connected_source(output)
    if not connected:
        return

    shader_prim, _ = connected

    # Process this shader and all upstream connections
    visited = set()
    _process_shader(shader_prim, node_graph, role, visited)


def _process_shader(shader_prim, node_graph, role, visited):
    """Process a single shader prim and recursively process its inputs.

    Args:
        shader_prim: The USD prim for this shader
        node_graph: dict to populate
        role: 'bxdf' or 'displacement' (only for the root shader)
        visited: set of already-processed prim paths
    """

    prim_path = str(shader_prim.GetPath())
    if prim_path in visited:
        return
    visited.add(prim_path)

    shader = UsdShade.Shader(shader_prim)
    shader_id = shader.GetIdAttr().Get()
    if not shader_id:
        # Try implementationSource
        shader_id = shader.GetImplementationSource()
        if not shader_id:
            return

    # Strip any namespace prefix (e.g. "PxrSurface" from "ri:PxrSurface")
    if ':' in str(shader_id):
        shader_id = str(shader_id).split(':')[-1]
    else:
        shader_id = str(shader_id)

    handle = shader_prim.GetName()

    # Read all input parameters
    params = {}
    for inp in shader.GetInputs():
        inp_name = inp.GetBaseName()

        # Check if this input is connected
        connected = _get_connected_source(inp)
        if connected:
            src_prim, src_output = connected
            src_handle = src_prim.GetName()

            # Record connection
            node_graph['connections'].append(
                (src_handle, src_output, handle, inp_name)
            )

            # Recursively process the upstream shader
            _process_shader(src_prim, node_graph, None, visited)
            continue

        # Not connected - read the value
        value = inp.Get()
        if value is not None:
            params[inp_name] = _convert_usd_value(value, inp.GetTypeName())

    shader_info = {
        'shader_id': shader_id,
        'params': params,
        'handle': handle
    }

    # Assign to the correct slot
    if role == 'bxdf':
        node_graph['bxdf'] = shader_info
    elif role == 'displacement':
        node_graph['displacement'] = shader_info
    else:
        node_graph['patterns'].append(shader_info)


def _convert_usd_value(value, value_type):
    """Convert a USD attribute value to a Python type suitable for Blender properties."""

    value_info = dict()
    value_info["is_array"] = False
    value_info["array_len"] = -1

    if isinstance(value, (int, float, str, bool)):
        value_info['value'] = value
        if isinstance(value, int):
            value_info["type"] = "integer"
        elif isinstance(value, float):
            value_info["type"] = "float"
        elif isinstance(value, str):
            value_info["type"] = "string"            
        elif isinstance(value, bool):
            value_info["type"] = "integer"
        
    elif isinstance(value, Gf.Vec3f):
        value_info['value'] = (value[0], value[1], value[2])
        if value_type == Sdf.ValueTypeNames.Normal3f:
            value_info["type"] = "normal"
        elif value_type == Sdf.ValueTypeNames.Color3f:
            value_info["type"] = "color"
        elif value_type == Sdf.ValueTypeNames.Point3f:        
            value_info["type"] = "point"
        else:
            value_info["type"] = "vector"
    elif isinstance(value, Gf.Vec3d):
        value_info['value'] = (value[0], value[1], value[2])
        if value_type == Sdf.ValueTypeNames.Normal3d:
            value_info["type"] = "normal"
        elif value_type == Sdf.ValueTypeNames.Color3d:
            value_info["type"] = "color"
        elif value_type == Sdf.ValueTypeNames.Point3d:        
            value_info["type"] = "point"
        else:
            value_info["type"] = "vector"        
    elif isinstance(value, Gf.Vec2f):
        value_info['value'] = (value[0], value[1])
        value_info["type"] = "float2"
    elif isinstance(value, Gf.Vec4f):
        value_info['value'] = (value[0], value[1], value[2], value[3])
        if value_type == Sdf.ValueTypeNames.Color3d:
            value_info['value'] = (value[0], value[1], value[2])
            value_info["type"] = "color"
        else:
            value_info['value'] = (value[0], value[1], value[2], value[3])
            value_info["type"] = "float4"
    elif isinstance(value, (Vt.FloatArray, Vt.Vec3fArray)):
        values = list(value)
        value_info['value'] = values
        value_info["is_array"] = True
        value_info["array_len"] = len(values)  
        if value_type == Sdf.ValueTypeNames.FloatArray:
            value_info["type"] = "float"
        elif value_type == Sdf.ValueTypeNames.IntArray:
            value_info["type"] = "integer"
        elif value_type == Sdf.ValueTypeNames.Color3fArray:
            value_info["type"] = "color"
        elif value_type == Sdf.ValueTypeNames.Vector3dArray:
            value_info["type"] = "vector"
        else:
            value_info["type"] = "float"
    elif isinstance(value, Sdf.AssetPath):
        # Prefer the resolved path (absolute); fall back to raw path
        value_info['value'] = value.resolvedPath if value.resolvedPath else value.path
        value_info["type"] = "string"         
    else:
        # Try to convert to a basic Python type
        try:
            value_info['value'] = float(value)
            value_info["type"] = "float"                  
        except (TypeError, ValueError):
            pass
        try:
            value_info['value'] = str(value)
            value_info["type"] = "string"            
        except:
            value_info = None

    return value_info


def create_blender_material(name, node_graph, usd_dir=None):
    """Create a Blender material with RenderMan shader node tree from parsed USD data.

    Args:
        name: Material name
        node_graph: dict from read_shader_network()
        usd_dir: directory of the USD file for resolving relative paths

    Returns:
        bpy.types.Material or None
    """
    from .. import rman_bl_nodes
    from ..rfb_utils import shadergraph_utils

    bxdf_info = node_graph['bxdf']
    shader_id = bxdf_info['shader_id']

    # Check if this shader type is available
    bxdf_node_type = rman_bl_nodes.__BL_NODES_MAP__.get(shader_id)
    if not bxdf_node_type:
        rfb_log().warning(f"Unknown Bxdf type: {shader_id}")
        return None

    # Create material and node tree
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    shadergraph_utils.hide_cycles_nodes(mat)

    # Create output node
    output = nt.nodes.new('RendermanOutputNode')
    output.location = (300, 0)

    # Create Bxdf node
    bxdf_node = nt.nodes.new(bxdf_node_type)
    bxdf_node.name = bxdf_info['handle']
    bxdf_node.location = (0, 0)
    nt.links.new(bxdf_node.outputs[0], output.inputs[0])

    # if this is a PxrSurface, turn on all of the enable gains.
    if hasattr(bxdf_node, 'plugin_name') and bxdf_node.plugin_name in ['PxrLayer', 'PxrSurface']:
        for enable in __LOBES_ENABLE_PARAMS__:
            setattr(bxdf_node, enable, True)    

    # Set Bxdf parameters
    _set_node_params(bxdf_node, bxdf_info['params'], usd_dir)

    # Track created nodes by handle
    nodes_by_handle = {bxdf_info['handle']: bxdf_node}

    # Create displacement node if present
    if node_graph['displacement']:
        disp_info = node_graph['displacement']
        disp_node_type = rman_bl_nodes.__BL_NODES_MAP__.get(disp_info['shader_id'])
        if disp_node_type:
            disp_node = nt.nodes.new(disp_node_type)
            disp_node.name = disp_info['handle']
            disp_node.location = (0, -300)
            nt.links.new(disp_node.outputs[0], output.inputs['displace_in'])
            _set_node_params(disp_node, disp_info['params'], usd_dir)
            nodes_by_handle[disp_info['handle']] = disp_node

    # Create pattern nodes
    for i, pattern_info in enumerate(node_graph['patterns']):
        pattern_id = pattern_info['shader_id']
        pattern_node_type = rman_bl_nodes.__BL_NODES_MAP__.get(pattern_id)
        if not pattern_node_type:
            rfb_log().warning(f"Unknown pattern type: {pattern_id}")
            continue

        pattern_node = nt.nodes.new(pattern_node_type)
        pattern_node.name = pattern_info['handle']
        # Position patterns to the left of Bxdf, stacked vertically
        pattern_node.location = (-300, 150 - (i * 200))
        _set_node_params(pattern_node, pattern_info['params'], usd_dir)
        nodes_by_handle[pattern_info['handle']] = pattern_node

    # Create connections
    for (from_handle, from_output, to_handle, to_input) in node_graph['connections']:
        from_node = nodes_by_handle.get(from_handle)
        to_node = nodes_by_handle.get(to_handle)

        if not from_node or not to_node:
            rfb_log().warning(
                f"Could not create connection: {from_handle}.{from_output} -> {to_handle}.{to_input}"
            )
            continue

        # Find the matching output socket
        from_socket = None
        if from_output in from_node.outputs:
            from_socket = from_node.outputs[from_output]
        else:
            # Try case-insensitive match or partial match
            for out in from_node.outputs:
                if out.name.lower() == from_output.lower():
                    from_socket = out
                    break
            if not from_socket and len(from_node.outputs) > 0:
                from_socket = from_node.outputs[0]

        # Find the matching input socket
        to_socket = None
        if to_input in to_node.inputs:
            to_socket = to_node.inputs[to_input]
        else:
            for inp in to_node.inputs:
                if inp.name.lower() == to_input.lower():
                    to_socket = inp
                    break

        if from_socket and to_socket:
            nt.links.new(from_socket, to_socket)
        else:
            rfb_log().warning(
                f"Socket not found for connection: {from_handle}.{from_output} -> {to_handle}.{to_input}"
            )

    # Update material
    bxdf_node.update_mat(mat)

    return mat


def _set_node_params(node, params, usd_dir=None):
    """Set parameter values on a Blender shader node.

    Args:
        node: Blender shader node
        params: dict of {param_name: {"value": Any, "type":...}}
        usd_dir: directory of the USD file for resolving relative paths
    """

    for param_name, value_info in params.items():
        if value_info is None:
            continue

        value = value_info['value']

        # Resolve relative file paths against the USD file's directory
        if usd_dir and isinstance(value, str) and not os.path.isabs(value) and value:
            # Check if this looks like a file path (has extension or path separator)
            if os.sep in value or '/' in value or '.' in os.path.basename(value):
                value = os.path.normpath(os.path.join(usd_dir, value))
        try:
            if hasattr(node, param_name):
                if type(getattr(node,param_name)) == type(""):
                    setattr(node, param_name, str(value))
                elif type(getattr(node, param_name)) == bpy.types.EnumProperty:
                    setattr(node, param_name, str(value))
                else:
                    setattr(node, param_name, value)                    
        except (TypeError, AttributeError) as e:
            rfb_log().debug(f"Could not set param {param_name} on {node.name}: {e}")


def bind_materials_to_objects(bindings, created_materials, context):
    """Assign imported materials to Blender objects based on USD material bindings.

    Args:
        bindings: dict {material_path: [geometry_prim_paths]}
        created_materials: dict {material_path: bpy.types.Material}
        context: Blender context

    Returns:
        int: number of bindings applied
    """
    bind_count = 0

    # Build a lookup of Blender objects by name
    objects_by_name = {}
    for obj in bpy.data.objects:
        objects_by_name[obj.name] = obj
        # Also store without .001 suffix for matching
        base_name = obj.name.rsplit('.', 1)[0] if '.' in obj.name and obj.name.rsplit('.', 1)[1].isdigit() else obj.name
        if base_name not in objects_by_name:
            objects_by_name[base_name] = obj

    for mat_path, geo_paths in bindings.items():
        bl_material = created_materials.get(mat_path)
        if not bl_material:
            continue

        for geo_path in geo_paths:
            # Extract the prim name (last path component)
            prim_name = geo_path.rsplit('/', 1)[-1]

            # Try to find matching Blender object
            bl_obj = objects_by_name.get(prim_name)
            if not bl_obj:
                # Try without namespace or with parent path
                # Blender sometimes uses parent_child naming
                parts = geo_path.strip('/').split('/')
                for i in range(len(parts) - 1, -1, -1):
                    candidate = parts[i]
                    bl_obj = objects_by_name.get(candidate)
                    if bl_obj:
                        break

            if not bl_obj:
                rfb_log().debug(f"No Blender object found for USD prim: {geo_path}")
                continue

            # Assign material
            if bl_obj.type == 'EMPTY':
                bl_obj.renderman.rman_material_override = bl_material
            else:
                if bl_obj.data and hasattr(bl_obj.data, 'materials'):
                    if len(bl_obj.data.materials) == 0:
                        bl_obj.data.materials.append(bl_material)
                    else:
                        bl_obj.data.materials[0] = bl_material
                else:
                    bl_obj.active_material = bl_material

            bind_count += 1
            rfb_log().info(f"Bound material '{bl_material.name}' to object '{bl_obj.name}'")

    return bind_count


# --------------------------------------------------------------------------
# Light Import
# --------------------------------------------------------------------------

# Map USD light schema types to RenderMan light shader names
USD_LIGHT_TYPE_MAP = {
    'DomeLight': 'PxrDomeLight',
    'DomeLight_1': 'PxrDomeLight',
    'RectLight': 'PxrRectLight',
    'SphereLight': 'PxrSphereLight',
    'DistantLight': 'PxrDistantLight',
    'DiskLight': 'PxrDiskLight',
    'CylinderLight': 'PxrCylinderLight',
}

# Map USD light input names to RenderMan light node property names
USD_LIGHT_PARAM_MAP = {
    'intensity': 'intensity',
    'exposure': 'exposure',
    'color': 'lightColor',
    'colorTemperature': 'colorTemperature',
    'enableColorTemperature': 'enableTemperature',
    'diffuse': 'diffuse',
    'specular': 'specular',
    'normalize': 'areaNormalize',
    'texture:file': 'lightColorMap',
    'texture:format': 'colorMapType',
    # RectLight / SphereLight specific
    #'width': 'width',
    #'height': 'height',
    #'radius': 'radius',
    # DistantLight specific
    'angle': 'angleExtent',
}


def import_lights_from_usd(stage, context):
    """Import all lights and light filters from a USD stage as RenderMan
    lights, then wire up the light:filters relationships.

    Args:
        stage: Usd.Stage
        context: Blender context

    Returns:
        int: number of lights and light filters imported
    """
    from ..rfb_utils import shadergraph_utils

    light_count = 0
    usd_path_to_blender_ob = {}   # {usd_prim_path_str: blender_object}
    light_prims = []              # [(usd_prim, blender_object)]


    # First, create all the lights and light filters
    for prim in stage.Traverse():
        # Check if this prim is a light
        rman_type = 'RMAN_LIGHT'
        usd_light_type = _get_usd_light_type(prim)
        if not usd_light_type:
            usd_light_type = _get_usd_lightfilter_type(prim)
            if not usd_light_type:
                continue
            rman_type = 'RMAN_LIGHTFILTER'

        # Skip lights inside asset reference scopes — these are embedded in
        # referenced assets and not scene-level lights authored by the user.
        if _is_inside_asset_reference(prim):
            rfb_log().debug(f"Skipping light inside asset reference: {prim.GetPath()}")
            continue

        if rman_type == 'RMAN_LIGHT':
            rman_light_name = USD_LIGHT_TYPE_MAP.get(usd_light_type)
            if not rman_light_name:
                rfb_log().warning(f"Unsupported USD light type: {usd_light_type}")
                continue
        else:
            rman_light_name = usd_light_type

        prim_name = prim.GetName()
        rfb_log().info(f"Importing light '{prim_name}' as {rman_light_name}")

        # Create Blender light
        light_data = bpy.data.lights.new(prim_name, 'AREA')
        light_ob = bpy.data.objects.new(prim_name, light_data)

        # Configure as RenderMan light
        light_data.renderman.renderman_light_role = rman_type
        light_data.renderman.renderman_lock_light_type = True
        light_data.use_nodes = True
        light_data.renderman.use_renderman_node = True
        shadergraph_utils.hide_cycles_nodes(light_data)

        # Create shader node tree
        nt = light_data.node_tree
        output = nt.nodes.new('RendermanOutputNode')
        if rman_type == 'RMAN_LIGHT':
            light_node = nt.nodes.new('%sLightNode' % rman_light_name)
            light_node.location = output.location
            light_node.location[0] -= 300
            nt.links.new(light_node.outputs[0], output.inputs[1])
            output.inputs[0].hide = True
            output.inputs[2].hide = True
            output.inputs[3].hide = True
            light_data.renderman.renderman_light_shader = rman_light_name
        else:
            light_node = nt.nodes.new('%sLightfilterNode' % rman_light_name)
            light_node.location = output.location
            light_node.location[0] -= 300
            nt.links.new(light_node.outputs[0], output.inputs[3])
            output.inputs[0].hide = True
            output.inputs[1].hide = True
            output.inputs[2].hide = True
            light_data.renderman.renderman_light_filter_shader = rman_light_name

        # Read and set light parameters from USD
        _set_light_params_from_usd(prim, light_node, usd_light_type)

        # Link to scene
        context.scene.collection.objects.link(light_ob)

        # Set transform
        _set_transform_from_usd(prim, light_ob)

        # Track for pass 2
        usd_path_to_blender_ob[str(prim.GetPath())] = light_ob
        if rman_type == 'RMAN_LIGHT':
            light_prims.append((prim, light_ob))

        light_count += 1
        rfb_log().info(f"Created RenderMan light '{prim_name}' ({rman_light_name})")

    # Now, figure out which light filter belongs to which light
    for light_prim, light_ob in light_prims:
        light_api = UsdLux.LightAPI(light_prim)
        filters_rel = light_api.GetFiltersRel()
        if not filters_rel:
            continue
        targets = filters_rel.GetTargets()
        for target_path in targets:
            filter_ob = usd_path_to_blender_ob.get(str(target_path))
            if filter_ob:
                lf_item = light_ob.data.renderman.light_filters.add()
                lf_item.linked_filter_ob = filter_ob
                rfb_log().info(f"Linked filter '{filter_ob.name}' to light '{light_ob.name}'")
            else:
                rfb_log().warning(f"Light filter target not found: {target_path}")

    return light_count


def _is_inside_asset_reference(prim):
    """Check if a prim is inside an asset reference scope.

    Walks up the prim hierarchy looking for ancestors that are Scope prims
    with a 'component' kind, or that have references/payloads composed in.
    These represent imported assets whose lights should be skipped.

    Args:
        prim: Usd.Prim

    Returns:
        bool
    """

    parent = prim.GetParent()
    while parent and parent.GetPath() != Sdf.Path('/'):
        # Check if parent is a Scope with component kind (asset reference pattern)
        if parent.GetTypeName() == 'Scope':
            model_api = Usd.ModelAPI(parent)
            kind = model_api.GetKind()
            if kind == 'component' or kind == 'assembly':
                return True

        # Check if parent has references or payloads (is a referenced asset)
        if parent.HasAuthoredReferences() or parent.HasAuthoredPayloads():
            return True

        parent = parent.GetParent()

    return False


def _get_usd_light_type(prim):
    """Determine if a prim is a USD light and return its type string.

    Returns:
        str or None: e.g. 'DomeLight', 'RectLight', 'SphereLight', etc.
    """

    # Check against known light types
    type_name = prim.GetTypeName()
    if type_name in USD_LIGHT_TYPE_MAP:
        return type_name

    # Also check via IsA for typed schemas
    light_type_checks = [
        (UsdLux.DomeLight, 'DomeLight'),
        (UsdLux.RectLight, 'RectLight'),
        (UsdLux.SphereLight, 'SphereLight'),
        (UsdLux.DistantLight, 'DistantLight'),
        (UsdLux.DiskLight, 'DiskLight'),
        (UsdLux.CylinderLight, 'CylinderLight'),
    ]

    for lux_type, name in light_type_checks:
        try:
            if prim.IsA(lux_type):
                return name
        except:
            continue

    return None

def _get_usd_lightfilter_type(prim):
    """Determine if a prim is a light filter and return its type string.

    Returns:
        str or None: e.g. 'PxrCookieLightFilter'
    """    
    from .. import rman_bl_nodes

    USD_LIGHTFILTER_TYPE_MAP = [n.name for n in rman_bl_nodes.__RMAN_LIGHTFILTER_NODES__]

    type_name = prim.GetTypeName()
    if type_name in USD_LIGHTFILTER_TYPE_MAP:
        return type_name
    return None


def _set_light_params_from_usd(prim, light_node, usd_light_type):
    """Read USD light attributes and set them on the RenderMan light node.

    Args:
        prim: USD light prim
        light_node: Blender RenderMan light shader node
        usd_light_type: str type name (e.g. 'DomeLight')
    """

    # Get the USD file directory for resolving relative paths
    stage = prim.GetStage()
    usd_dir = os.path.dirname(stage.GetRootLayer().realPath)

    # Use UsdShade.Shader interface to read inputs
    shader = UsdShade.Shader(prim)

    ri_lightfilter_prefix = 'ri:lightFilter:'

    for inp in shader.GetInputs():
        inp_name = inp.GetBaseName()
        value = inp.Get()

        if value is None:
            continue

        # Map USD input name to RenderMan property name
        rman_param = USD_LIGHT_PARAM_MAP.get(inp_name)
        if not rman_param:
            # Try direct name match (some params have same name)
            rman_param = inp_name
            if rman_param.startswith(ri_lightfilter_prefix):
                rman_param = rman_param[len(ri_lightfilter_prefix):]

        # Convert value
        value_info = _convert_usd_value(value, inp.GetTypeName())
        if value_info is None:
            continue

        converted = value_info['value']

        asset_path_convert = False
        # Handle texture file paths specially (AssetPath)
        if isinstance(converted, str):
            if inp_name == 'texture:file':
                rman_param = 'lightColorMap'
                asset_path_convert = True
            elif converted.startswith('@') and converted.endswith('@'):
                asset_path_convert = True
        
        if asset_path_convert:
            # Resolve relative paths against the USD file's directory
            if converted and not os.path.isabs(converted):
                converted = os.path.normpath(os.path.join(usd_dir, converted))            

        # Set on node
        if hasattr(light_node, rman_param):
            try:
                setattr(light_node, rman_param, converted)
                rfb_log().debug(f"  Set {rman_param} = {converted}")
            except (TypeError, AttributeError) as e:
                rfb_log().debug(f"  Could not set {rman_param}: {e}")


def _set_transform_from_usd(prim, blender_object):
    """Read the USD prim's world transform and apply it to a Blender object,
    converting from the USD stage's coordinate system to Blender's Z-up system.

    Args:
        prim: USD prim with transform ops
        blender_object: Blender object to set transform on
    """

    xformable = UsdGeom.Xformable(prim)
    #if not xformable:
    #    return

    # Use the full local-to-world transform so that parent xforms are included
    try:
        xform_matrix = xformable.ComputeLocalToWorldTransform(Usd.TimeCode.Default())
    except:
        return

    if xform_matrix is None:
        return

    # Convert USD 4x4 matrix (row-major Gf.Matrix4d) to Blender Matrix
    # by transposing from row-vector to column-vector convention
    bl_matrix = mathutils.Matrix((
        (xform_matrix[0][0], xform_matrix[1][0], xform_matrix[2][0], xform_matrix[3][0]),
        (xform_matrix[0][1], xform_matrix[1][1], xform_matrix[2][1], xform_matrix[3][1]),
        (xform_matrix[0][2], xform_matrix[1][2], xform_matrix[2][2], xform_matrix[3][2]),
        (xform_matrix[0][3], xform_matrix[1][3], xform_matrix[2][3], xform_matrix[3][3]),
    ))

    # If the USD stage is Y-up, convert to Blender's Z-up coordinate system.
    # Left-multiplying converts world coordinates while preserving the
    # object's local frame (so light emission direction stays correct).
    stage = prim.GetStage()
    up_axis = UsdGeom.GetStageUpAxis(stage)
    if up_axis == UsdGeom.Tokens.y:
        y_to_z = mathutils.Matrix((
            (1, 0,  0, 0),
            (0, 0, -1, 0),
            (0, 1,  0, 0),
            (0, 0,  0, 1),
        ))
        bl_matrix = y_to_z @ bl_matrix

    blender_object.matrix_world = bl_matrix

def import_filters(stage, context):
    from ..rfb_utils import shadergraph_utils
    from .. import rman_bl_nodes

    USD_DISPLAYFILTER_TYPE_MAP = [n.name for n in rman_bl_nodes.__RMAN_DISPLAYFILTER_NODES__]
    USD_SAMPLEFILTER_TYPE_MAP = [n.name for n in rman_bl_nodes.__RMAN_SAMPLEFILTER_NODES__]    

    world = context.scene.world
    nt = world.node_tree

    for prim in stage.Traverse():
        type_name = prim.GetTypeName()
        if type_name in USD_DISPLAYFILTER_TYPE_MAP:
            output = shadergraph_utils.find_node(world, 'RendermanDisplayfiltersOutputNode')
            idx = 0
            if not output:
                bpy.ops.material.rman_add_displayfilters_nodetree('EXEC_DEFAULT')
                output = shadergraph_utils.find_node(world, 'RendermanDisplayfiltersOutputNode')
            else:
                bpy.ops.node.rman_add_displayfilter_node_socket('EXEC_DEFAULT')
                idx = len(output.inputs)-1
            newnode = nt.nodes.new('%sDisplayfilterNode' % type_name)
            newnode.select = False
            newnode.location = output.location
            newnode.location[0] -= 300
            nt.links.new(newnode.outputs[0], output.inputs[idx])
            _set_filter_params_from_usd(prim, newnode)

        elif type_name in USD_SAMPLEFILTER_TYPE_MAP:
            output = shadergraph_utils.find_node(world, 'RendermanSamplefiltersOutputNode')
            idx = 0
            if not output:
                bpy.ops.material.rman_add_samplefilters_nodetree('EXEC_DEFAULT')   
                output = shadergraph_utils.find_node(world, 'RendermanSamplefiltersOutputNode')         
            else:
                bpy.ops.node.rman_add_samplefilter_node_socket('EXEC_DEFAULT')   
                idx = len(output.inputs)-1
            newnode = nt.nodes.new('%sSamplefilterNode' % type_name)
            newnode.select = False
            newnode.location = output.location
            newnode.location[0] -= 300        
            nt.links.new(newnode.outputs[0], output.inputs[idx])         
            _set_filter_params_from_usd(prim, newnode)   

def _set_filter_params_from_usd(prim, light_node):
    """Read USD light attributes and set them on the RenderMan light node.

    Args:
        prim: USD light prim
        light_node: Blender RenderMan light shader node
    """

    # Get the USD file directory for resolving relative paths
    stage = prim.GetStage()
    usd_dir = os.path.dirname(stage.GetRootLayer().realPath)

    # Use UsdShade.Shader interface to read inputs
    shader = UsdShade.Shader(prim)

    ri_prefix = 'ri:'

    for inp in shader.GetInputs():
        inp_name = inp.GetBaseName()
        value = inp.Get()

        if value is None:
            continue

        rman_param = inp_name
        if rman_param.startswith(ri_prefix):
            rman_param = rman_param[len(ri_prefix):]        

        # Convert value
        value_info = _convert_usd_value(value, inp.GetTypeName())
        if value_info is None:
            continue

        converted = value_info['value']

        asset_path_convert = False
        # Handle texture file paths specially (AssetPath)
        if isinstance(converted, str):
            if inp_name == 'texture:file':
                rman_param = 'lightColorMap'
                asset_path_convert = True
            elif converted.startswith('@') and converted.endswith('@'):
                asset_path_convert = True
        
        if asset_path_convert:
            # Resolve relative paths against the USD file's directory
            if converted and not os.path.isabs(converted):
                converted = os.path.normpath(os.path.join(usd_dir, converted))            

        # Set on node
        if hasattr(light_node, rman_param):
            try:
                setattr(light_node, rman_param, converted)
                rfb_log().debug(f"  Set {rman_param} = {converted}")
            except (TypeError, AttributeError) as e:
                rfb_log().debug(f"  Could not set {rman_param}: {e}") 


# ==========================================================================
# USD Export
# ==========================================================================

# Reverse map: RenderMan light name -> USD light type
RMAN_TO_USD_LIGHT_MAP = {v: k for k, v in USD_LIGHT_TYPE_MAP.items()}
# Normalize to canonical USD types (prefer non-suffixed)
RMAN_TO_USD_LIGHT_MAP['PxrDomeLight'] = 'DomeLight'
RMAN_TO_USD_LIGHT_MAP['PxrRectLight'] = 'RectLight'
RMAN_TO_USD_LIGHT_MAP['PxrSphereLight'] = 'SphereLight'
RMAN_TO_USD_LIGHT_MAP['PxrDistantLight'] = 'DistantLight'
RMAN_TO_USD_LIGHT_MAP['PxrDiskLight'] = 'DiskLight'
RMAN_TO_USD_LIGHT_MAP['PxrCylinderLight'] = 'CylinderLight'

# Reverse param map for lights: RenderMan name -> USD input name
RMAN_TO_USD_LIGHT_PARAM_MAP = {v: k for k, v in USD_LIGHT_PARAM_MAP.items()}

# RenderMan type -> USD Sdf type mapping
RMAN_TYPE_TO_SDF = {
    'float': Sdf.ValueTypeNames.Float,
    'int': Sdf.ValueTypeNames.Int,
    'color': Sdf.ValueTypeNames.Color3f,
    'normal': Sdf.ValueTypeNames.Normal3f,
    'point': Sdf.ValueTypeNames.Point3f,
    'vector': Sdf.ValueTypeNames.Vector3f,
    'string': Sdf.ValueTypeNames.String,
}


class PRMAN_OT_ExportUSDAssets(bpy.types.Operator):
    """Export RenderMan materials and lights to a USD file"""

    bl_idname = "renderman.export_usd_assets"
    bl_label = "Export RenderMan USD Assets"
    bl_description = "Export RenderMan materials and lights to a standalone USD file. Note, not all features are supported."
    bl_options = {'REGISTER'}

    filepath: StringProperty(subtype="FILE_PATH")
    filename: StringProperty(subtype="FILE_NAME", default="")
    filter_glob: StringProperty(
        default="*.usd;*.usda;*.usdc",
        options={'HIDDEN'}
    )

    export_materials: BoolProperty(
        name="Export Materials",
        description="Export all RenderMan materials",
        default=True
    )

    export_lights: BoolProperty(
        name="Export Lights",
        description="Export all RenderMan lights",
        default=True
    )

    export_bindings: BoolProperty(
        name="Export Material Bindings",
        description="Write material binding relationships for scene objects",
        default=True
    )

    export_geometry: BoolProperty(
        name="Export Geometry",
        description="Export geometry, cameras, etc. using Blender's USD exporter first",
        default=True
    )

    convert_orientation: BoolProperty(
        name = "Convert Orientation",
        description="Convert orientation axis to a different convention to match other applications ",
        default=False
    )

    export_global_forward_selection: EnumProperty(
        name="Forward Axis",
        default='NEGATIVE_Z',
        items=(
            ('X', 'X', ''),
            ('Y', 'Y', ''), 
            ('Z', 'Z', ''), 
            ('NEGATIVE_X', '-X', ''),
            ('NEGATIVE_Y', '-Y', ''),
            ('NEGATIVE_Z', '-Z', '')
        ),
        description="Negative Z Axis"
    )
    export_global_up_selection: EnumProperty(
        name="Up Axis",
        default='Y',
        items=(
            ('X', 'X', ''),
            ('Y', 'Y', ''), 
            ('Z', 'Z', ''), 
            ('NEGATIVE_X', '-X', ''),
            ('NEGATIVE_Y', '-Y', ''),
            ('NEGATIVE_Z', '-Z', '')
        ),
        description="Positive Y Axis"
    )    

    selected_objects_only: BoolProperty(
        name="Selected Objects Only",
        description="Only export selected objects. Unselected parents of selected objects are exported as empty transform",
        default=False
    )

    export_animation: BoolProperty(
        name="Animation",
        description="Export all frames in the render frame range, rather than only the current frame",
        default=False
    )

    incremental_frames: IntProperty(
        name="Incremental Save",
        description="Incrementally save after the specified number of frames to reduce peak memory usage. Incremental saves can result in longer export times and potential issues with some file synchronization services. Zero disables incremental save",
        default = 0,
        min=0
    )

    def invoke(self, context, event):
        if not self.filepath:
            self.filepath = "untitled.usda"
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}   

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        col = box.column(align=False)
        col.prop(self, "export_materials")
        col.prop(self, "export_lights")
        col.prop(self, "export_bindings")
        col.prop(self, "export_geometry")
        if self.export_geometry:
            col.prop(self, "convert_orientation")
            if self.convert_orientation:    
                col.prop(self, "export_global_forward_selection")
                col.prop(self, "export_global_up_selection")
        col.prop(self, "selected_objects_only")
        col.prop(self, "export_animation")
        if self.export_animation:
            col.prop(self, "incremental_frames")

    def execute(self, context):
        if not self.filepath:
            self.report({'ERROR'}, "No file path specified")
            return {'CANCELLED'}

        # Step 1: Export geometry via Blender's built-in USD exporter
        if self.export_geometry:
            try:
                # Let Blender export geometry, cameras, etc.
                # Skip materials (we handle those) and lights (if we're exporting RenderMan lights)
                export_kwargs = {
                    'filepath': self.filepath,
                    'export_materials': False,
                    'convert_orientation': self.convert_orientation,
                    'export_global_forward_selection': self.export_global_forward_selection,
                    'export_global_up_selection': self.export_global_up_selection,
                    'selected_objects_only': self.selected_objects_only,
                    'export_animation': self.export_animation,
                    'incremental_frames': self.incremental_frames
                }
                if self.export_lights:
                    export_kwargs['export_lights'] = False

                bpy.ops.wm.usd_export(**export_kwargs)
            except Exception as e:
                self.report({'ERROR'}, f"Blender USD export failed: {e}")
                return {'CANCELLED'}

        # Step 2: Append RenderMan materials and lights to the same file
        result = export_usd_assets(
            self.filepath, context,
            export_materials=self.export_materials,
            export_lights=self.export_lights,
            export_bindings=self.export_bindings,
            append=self.export_geometry,
            convert_orientation=self.convert_orientation,
            selected_objects_only=self.selected_objects_only
        )

        if result['error']:
            self.report({'ERROR'}, result['error'])
            return {'CANCELLED'}

        parts = []
        if self.export_geometry:
            parts.append("geometry")
        if result['materials_exported']:
            parts.append(f"{result['materials_exported']} material(s)")
        if result['lights_exported']:
            parts.append(f"{result['lights_exported']} light(s)")
        self.report({'INFO'}, f"Exported {', '.join(parts)} to {self.filepath}")
        return {'FINISHED'}


def export_usd_assets(filepath, context, export_materials=True, export_lights=True, export_bindings=True, 
                      append=False, convert_orientation=False,
                      selected_objects_only=False):
    """Export RenderMan materials and lights to a USD file.

    Args:
        filepath: Output file path
        context: Blender context
        export_materials: Whether to export materials
        export_lights: Whether to export lights
        export_bindings: Whether to write material bindings
        append: If True, open existing file and append; if False, create new
        convert_orientation: Whether we need to convert the orientation (ex: Z-up to Y-up)
        selected_objects_only: Whether to export only selected objects

    Returns:
        dict with keys: materials_exported, lights_exported, error
    """
    from ..rfb_utils import shadergraph_utils

    result = {'materials_exported': 0, 'lights_exported': 0, 'error': None}

    if append:
        stage = Usd.Stage.Open(filepath)
    else:
        stage = Usd.Stage.CreateNew(filepath)
    if not stage:
        result['error'] = f"Failed to open/create USD stage at: {filepath}"
        return result

    # Determine root prefix: when appending to a Blender USD export,
    # everything must go under the defaultPrim (usually "/root") so that
    # referencing the file via defaultPrim includes materials and lights.
    root_prefix = ''
    if append:
        default_prim = stage.GetDefaultPrim()
        if default_prim and default_prim.IsValid():
            root_prefix = str(default_prim.GetPath())

    # Map of material name -> USD material path (for bindings)
    materials_map = {}

    # Export materials
    if export_materials:
        mtl_path = f'{root_prefix}/mtl'
        mtl_scope = UsdGeom.Scope.Define(stage, mtl_path)

        for mat in bpy.data.materials:
            output_node = shadergraph_utils.is_renderman_nodetree(mat)
            if not output_node:
                continue

            if selected_objects_only:
                export_mat = False
                for obj in bpy.context.selected_objects:
                    if mat == object_utils.get_active_material(obj):
                        export_mat = True
                        break
                if not export_mat:
                    continue

            mat_prim_path = f'{mtl_path}/{_sanitize_name(mat.name)}'
            success = export_material_to_usd(stage, mat, output_node, mat_prim_path)
            if success:
                materials_map[mat.name] = mat_prim_path
                result['materials_exported'] += 1

    # Export lights
    if export_lights:
        lights_path = f'{root_prefix}/lights'
        lights_xform = UsdGeom.Xform.Define(stage, lights_path)

        for obj in bpy.data.objects:
            if obj.type != 'LIGHT':
                continue
            if selected_objects_only and not obj.select_get():
                continue

            light_data = obj.data
            if not hasattr(light_data, 'renderman'):
                continue
            if not light_data.renderman.use_renderman_node:
                continue

            light_shader_name = light_data.renderman.renderman_light_shader
            if not light_shader_name:
                continue

            light_prim_path = f'{lights_path}/{_sanitize_name(obj.name)}'
            success = export_light_to_usd(stage, obj, light_prim_path, convert_orientation=convert_orientation)
            if success:
                result['lights_exported'] += 1

    # Export material bindings
    if export_bindings and materials_map:
        export_material_bindings(stage, materials_map)

    # Export geometry attributes
    export_geometry_attributes(stage, selected_objects_only=selected_objects_only)

    stage.GetRootLayer().Save()
    rfb_log().info(f"USD export saved to: {filepath}")
    return result


def export_material_to_usd(stage, material, output_node, mat_path):
    """Export a single RenderMan material to the USD stage.

    Args:
        stage: Usd.Stage
        material: bpy.types.Material
        output_node: RendermanOutputNode
        mat_path: str - USD path for this material (e.g. '/mtl/MyMaterial')

    Returns:
        bool: success
    """
    from ..rfb_utils import shadergraph_utils

    usd_mat = UsdShade.Material.Define(stage, mat_path)

    # --- Export Bxdf ---
    bxdf_socket = output_node.inputs.get('bxdf_in') or output_node.inputs.get('Bxdf')
    if bxdf_socket and bxdf_socket.is_linked:
        bxdf_node = bxdf_socket.links[0].from_node
        all_nodes = shadergraph_utils.gather_nodes(bxdf_node)

        # Export all nodes in the network
        shader_prims = {}
        for node in all_nodes:
            if not hasattr(node, 'renderman_node_type'):
                continue
            shader_prim = _export_shader_node(stage, node, mat_path, shader_prims)

        # Connect material surface output to bxdf
        if bxdf_node.name in shader_prims:
            bxdf_prim = shader_prims[bxdf_node.name]
            bxdf_shader = UsdShade.Shader(bxdf_prim)
            bxdf_output = bxdf_shader.CreateOutput('bxdf_out', Sdf.ValueTypeNames.Token)
            surface_output = usd_mat.CreateSurfaceOutput('ri')
            surface_output.ConnectToSource(bxdf_output)

        # Export connections between nodes
        _export_connections(stage, all_nodes, mat_path, shader_prims)

    # --- Export Displacement ---
    disp_socket = output_node.inputs.get('displace_in') or output_node.inputs.get('Displacement')
    if disp_socket and disp_socket.is_linked:
        disp_node = disp_socket.links[0].from_node
        disp_nodes = shadergraph_utils.gather_nodes(disp_node)

        shader_prims_disp = {} if 'shader_prims' not in dir() else shader_prims
        for node in disp_nodes:
            if not hasattr(node, 'renderman_node_type'):
                continue
            if node.name not in shader_prims:
                _export_shader_node(stage, node, mat_path, shader_prims)

        if disp_node.name in shader_prims:
            disp_prim = shader_prims[disp_node.name]
            disp_shader = UsdShade.Shader(disp_prim)
            disp_output = disp_shader.CreateOutput('displace_out', Sdf.ValueTypeNames.Token)
            disp_out = usd_mat.CreateDisplacementOutput('ri')
            disp_out.ConnectToSource(disp_output)

        _export_connections(stage, disp_nodes, mat_path, shader_prims)

    return True


def _export_shader_node(stage, node, mat_path, shader_prims):
    """Export a single shader node as a UsdShade.Shader prim.

    Args:
        stage: Usd.Stage
        node: Blender shader node
        mat_path: parent material path
        shader_prims: dict to track created prims {node_name: Usd.Prim}

    Returns:
        Usd.Prim or None
    """
    from ..rfb_utils.property_utils import BlPropInfo
    from ..rfb_utils import string_utils
    from ..rfb_utils import texture_utils

    node_name = _sanitize_name(node.name)
    shader_path = f'{mat_path}/{node_name}'

    shader = UsdShade.Shader.Define(stage, shader_path)
    shader_id = node.bl_label
    shader.CreateIdAttr(shader_id)

    # Export parameters
    if hasattr(node, 'prop_meta'):
        for prop_name, meta in node.prop_meta.items():
            bl_prop = BlPropInfo(node, prop_name, meta)

            if not bl_prop.do_export:
                continue

            # Skip connected inputs (handled separately in _export_connections)
            if bl_prop.is_linked:
                continue

            value = bl_prop.prop
            if value is None:
                continue

            rman_name = bl_prop.renderman_name
            rman_type = bl_prop.renderman_type

            # String properties (especially file paths/textures) may need
            # special handling. The value can be stored as a custom ID property
            # (node[name]) or as an RNA property (getattr).
            if rman_type == 'string':
                # Try multiple sources for the value:
                # 1. Custom ID property by prop_name (update callbacks store paths here)
                # 2. Custom ID property by renderman_name
                # 3. The RNA property (bl_prop.prop / getattr)
                for key in [prop_name, rman_name]:
                    try:
                        id_val = node[key]
                        if id_val:
                            value = str(id_val)
                            break
                    except (KeyError, TypeError):
                        continue

                # Expand any tokens in the string
                if bl_prop.is_texture:
                    tx_val = texture_utils.get_txmanager().get_output_tex_from_path(node, bl_prop.renderman_name, value)
                    value = tx_val if tx_val != '' else value
                elif isinstance(value, str):
                    value = string_utils.expand_string(value)

                # Log empty texture paths for debugging
                if bl_prop.is_texture and not value:
                    rfb_log().warning(
                        f"Empty texture path for {node.name}.{rman_name} "
                        f"(prop_name={prop_name}, prop={bl_prop.prop!r})"
                    )

            _create_usd_input(shader, rman_name, rman_type, value)

    shader_prims[node.name] = shader.GetPrim()
    return shader.GetPrim()


def _export_connections(stage, nodes, mat_path, shader_prims):
    """Export connections between shader nodes.

    Args:
        stage: Usd.Stage
        nodes: list of Blender shader nodes
        mat_path: parent material path
        shader_prims: dict {node_name: Usd.Prim}
    """
    from ..rfb_utils.property_utils import BlPropInfo

    for node in nodes:
        if not hasattr(node, 'prop_meta'):
            continue

        node_name = node.name
        if node_name not in shader_prims:
            continue

        to_prim = shader_prims[node_name]
        to_shader = UsdShade.Shader(to_prim)

        for prop_name, meta in node.prop_meta.items():
            bl_prop = BlPropInfo(node, prop_name, meta)

            if not bl_prop.is_linked:
                continue
            if not bl_prop.from_node or not bl_prop.from_socket:
                continue

            from_node = bl_prop.from_node
            from_socket_name = bl_prop.from_socket.name

            if from_node.name not in shader_prims:
                continue

            from_prim = shader_prims[from_node.name]
            from_shader = UsdShade.Shader(from_prim)

            # Determine output type
            output_type = _get_sdf_type_for_socket(bl_prop.from_socket)
            from_output = from_shader.CreateOutput(from_socket_name, output_type)

            # Create input on destination and connect
            input_type = _get_sdf_type_for_param(bl_prop.renderman_type)
            to_input = to_shader.CreateInput(bl_prop.renderman_name, input_type)
            to_input.ConnectToSource(from_output)


def _create_usd_input(shader, param_name, rman_type, value):
    """Create a USD shader input with the given value.

    Args:
        shader: UsdShade.Shader
        param_name: RenderMan parameter name
        rman_type: RenderMan type string (float, color, int, string, etc.)
        value: Python value
    """
    # Don't write empty string values
    if rman_type == 'string' and (not value or str(value) == ''):
        return

    try:
        if rman_type == 'color':
            inp = shader.CreateInput(param_name, Sdf.ValueTypeNames.Color3f)
            if hasattr(value, '__len__') and len(value) >= 3:
                inp.Set(Gf.Vec3f(value[0], value[1], value[2]))
            else:
                inp.Set(Gf.Vec3f(float(value), float(value), float(value)))
        elif rman_type in ('normal', 'point', 'vector'):
            inp = shader.CreateInput(param_name, Sdf.ValueTypeNames.Vector3f)
            if hasattr(value, '__len__') and len(value) >= 3:
                inp.Set(Gf.Vec3f(value[0], value[1], value[2]))
        elif rman_type == 'float':
            inp = shader.CreateInput(param_name, Sdf.ValueTypeNames.Float)
            inp.Set(float(value))
        elif rman_type == 'int':
            inp = shader.CreateInput(param_name, Sdf.ValueTypeNames.Int)
            inp.Set(int(value))
        elif rman_type == 'string':
            # File paths become asset paths
            if '/' in str(value) or '\\' in str(value) or '.' in str(value):
                inp = shader.CreateInput(param_name, Sdf.ValueTypeNames.Asset)
                inp.Set(Sdf.AssetPath(str(value)))
            else:
                inp = shader.CreateInput(param_name, Sdf.ValueTypeNames.String)
                inp.Set(str(value))
    except Exception as e:
        rfb_log().debug(f"Could not set USD input {param_name}: {e}")


def _get_sdf_type_for_param(rman_type):
    """Map a RenderMan type string to an Sdf.ValueTypeName."""
    return RMAN_TYPE_TO_SDF.get(rman_type, Sdf.ValueTypeNames.Token)


def _get_sdf_type_for_socket(socket):
    """Determine the Sdf type for a Blender node socket."""
    socket_type = socket.type if hasattr(socket, 'type') else 'CUSTOM'
    if socket_type == 'RGBA' or socket_type == 'VECTOR':
        return Sdf.ValueTypeNames.Color3f
    elif socket_type == 'VALUE':
        return Sdf.ValueTypeNames.Float
    else:
        return Sdf.ValueTypeNames.Token


def export_light_to_usd(stage, light_obj, light_path, convert_orientation=False):
    """Export a RenderMan light to the USD stage.

    Args:
        stage: Usd.Stage
        light_obj: Blender light object
        light_path: USD prim path

    Returns:
        bool: success
    """

    light_data = light_obj.data
    light_shader_name = light_data.renderman.renderman_light_shader
    usd_type = RMAN_TO_USD_LIGHT_MAP.get(light_shader_name)

    if not usd_type:
        rfb_log().warning(f"No USD light type mapping for: {light_shader_name}")
        return False

    # Create the appropriate UsdLux light prim
    light_prim = None
    if usd_type == 'DomeLight':
        light_prim = UsdLux.DomeLight.Define(stage, light_path)
    elif usd_type == 'RectLight':
        light_prim = UsdLux.RectLight.Define(stage, light_path)
    elif usd_type == 'SphereLight':
        light_prim = UsdLux.SphereLight.Define(stage, light_path)
    elif usd_type == 'DistantLight':
        light_prim = UsdLux.DistantLight.Define(stage, light_path)
    elif usd_type == 'DiskLight':
        light_prim = UsdLux.DiskLight.Define(stage, light_path)
    elif usd_type == 'CylinderLight':
        light_prim = UsdLux.CylinderLight.Define(stage, light_path)

    if not light_prim:
        return False

    # Get the light shader node
    light_node = light_data.renderman.get_light_node()
    if not light_node:
        return False

    # Set light attributes via the typed API
    _set_light_attrs(light_obj, light_prim, light_node)

    # Set transform
    _set_usd_transform(light_prim.GetPrim(), light_obj.matrix_world, convert_orientation=convert_orientation)

    return True


def _set_light_attrs(ob, light_prim, light_node):
    """Set attributes on a light prim from a RenderMan light node.

    Args:
        light_prim: UsdLux light (e.g. UsdLux.DomeLight)
        light_node: Blender RenderMan light shader node
    """
    from ..rfb_utils.property_utils import BlPropInfo
    from ..rfb_utils import texture_utils

    for prop_name, meta in light_node.prop_meta.items():
        bl_prop_info = BlPropInfo(light_node, prop_name, meta)

        if not bl_prop_info.do_export:
            continue

        prop = bl_prop_info.prop
        param_widget = bl_prop_info.widget
        param_name = bl_prop_info.renderman_name 
        param_type = bl_prop_info.renderman_type    

        if param_name == 'intensity':
            light_prim.CreateIntensityAttr(float(getattr(light_node, 'intensity', 1.0)))
        elif param_name == 'exposure':
            light_prim.CreateExposureAttr(float(getattr(light_node, 'exposure', 0.0)))
        elif param_name == 'lightColor':
            color = getattr(light_node, 'lightColor', (1, 1, 1))
            light_prim.CreateColorAttr(Gf.Vec3f(color[0], color[1], color[2]))
        elif param_name == 'enableTemperature':
            light_prim.CreateEnableColorTemperatureAttr(bool(getattr(light_node, 'enableTemperature', False)))
        elif param_name == 'colorTemperature':
            light_prim.CreateColorTemperatureAttr(float(getattr(light_node, 'colorTemperature', 6500)))
        elif param_name == 'diffuse':
            light_prim.CreateDiffuseAttr(float(getattr(light_node, 'diffuse', 1.0)))
        elif param_name == 'specular':
            light_prim.CreateSpecularAttr(float(getattr(light_node, 'specular', 1.0)))
        elif param_name == 'areaNormalize':
            try:
                light_prim.CreateNormalizeAttr(bool(getattr(light_node, 'areaNormalize', False)))
            except:
                pass   
        elif param_name == 'lightColorMap':
            tex_path = getattr(light_node, 'lightColorMap', '')
            if tex_path:
                tx_val = texture_utils.get_txmanager().get_output_tex_from_path(light_node, "lightColorMap", tex_path, ob=ob)
                tex_path = tx_val if tx_val != '' else tex_path
                light_prim.GetPrim().CreateAttribute(
                    'inputs:texture:file', Sdf.ValueTypeNames.Asset
                ).Set(Sdf.AssetPath(str(tex_path)))    
        elif param_name == 'angleExtent' and hasattr(light_prim, 'CreateAngleAttr'):
            light_prim.CreateAngleAttr(float(getattr(light_node, 'angleExtent', 0.53)))  
        elif param_type == 'array':
            continue
        elif param_type == 'colorramp':
            continue
        elif param_type == 'floatramp':
            continue       
        elif param_type == 'string':        
            val = string_utils.expand_string(prop)
            attr = light_prim.GetPrim().CreateAttribute(
                    'inputs:ri:light:%s' % param_name, Sdf.ValueTypeNames.String)   
            attr.Set(val)
        else:
            val = string_utils.convert_val(prop, type_hint=param_type)
            usd_type = Sdf.ValueTypeNames.Float
            if param_widget == 'checkbox':
                usd_type = Sdf.ValueTypeNames.Bool
                val = bool(val)
            elif param_type == "integer":
                usd_type = Sdf.ValueTypeNames.Int
            elif param_type == "normal":
                usd_type = Sdf.ValueTypeNames.Normal3f
                val = Gf.Vec3f(val[0], val[1], val[2])
            elif param_type == "vector":
                usd_type = Sdf.ValueTypeNames.Vector3f  
                val = Gf.Vec3f(val[0], val[1], val[2])  
            elif param_type == "color":
                usd_type = Sdf.ValueTypeNames.Color3f       
                val = Gf.Vec3f(val[0], val[1], val[2])          
                        
            attr = light_prim.GetPrim().CreateAttribute(
                    'inputs:ri:light:%s' % param_name, usd_type)  
            attr.Set(val)       

def _set_usd_transform(prim, bl_matrix, convert_orientation=False):
    """Set the USD transform on a prim from a Blender matrix_world.

    Args:
        prim: Usd.Prim
        bl_matrix: mathutils.Matrix (4x4)
    """
    xformable = UsdGeom.Xformable(prim)
    xform_op = xformable.AddTransformOp()

    # Convert Blender column-major to USD row-major
    m = bl_matrix
    usd_matrix = Gf.Matrix4d(
        m[0][0], m[1][0], m[2][0], m[3][0],
        m[0][1], m[1][1], m[2][1], m[3][1],
        m[0][2], m[1][2], m[2][2], m[3][2],
        m[0][3], m[1][3], m[2][3], m[3][3],
    )
    if convert_orientation:
        if prim.GetTypeName() == 'DomeLight':
            z_to_y = Gf.Matrix4d().SetRotate(Gf.Rotation(Gf.Vec3d.XAxis(), 90))
            usd_matrix = usd_matrix * z_to_y
    xform_op.Set(usd_matrix)


def export_material_bindings(stage, materials_map):
    """Write material bindings for scene objects.

    When the stage already contains geometry (from Blender's USD export),
    finds matching prims by name and applies bindings directly. Otherwise,
    creates over prims.

    Args:
        stage: Usd.Stage
        materials_map: dict {material_name: usd_material_path}
    """
    # Build a lookup of existing prims in the stage by name
    existing_prims = {}
    for prim in stage.Traverse():
        prim_name = prim.GetName()
        if prim_name not in existing_prims:
            existing_prims[prim_name] = prim
        # Also store sanitized name for matching
        sanitized = _sanitize_name(prim_name)
        if sanitized not in existing_prims:
            existing_prims[sanitized] = prim

    for obj in bpy.data.objects:
        if obj.type in ('LIGHT', 'CAMERA', 'SPEAKER'):
            continue

        # Get assigned material
        mat = None
        if obj.type == 'EMPTY' and hasattr(obj, 'renderman'):
            mat = getattr(obj.renderman, 'rman_material_override', None)
        elif hasattr(obj, 'active_material'):
            mat = obj.active_material

        if not mat or mat.name not in materials_map:
            continue

        mat_path = materials_map[mat.name]
        mat_prim = UsdShade.Material(stage.GetPrimAtPath(mat_path))

        # Try to find the matching geometry prim in the stage
        obj_prim = existing_prims.get(obj.name) or existing_prims.get(_sanitize_name(obj.name))

        if obj_prim:
            # Bind to the existing geometry prim
            binding_api = UsdShade.MaterialBindingAPI.Apply(obj_prim)
            binding_api.Bind(mat_prim)
        else:
            # No existing prim found — create an over prim
            obj_path = f'/{_sanitize_name(obj.name)}'
            over_prim = stage.OverridePrim(obj_path)
            binding_api = UsdShade.MaterialBindingAPI.Apply(over_prim)
            binding_api.Bind(mat_prim)

def set_prim_primvar(primvars_api, val, meta, is_riattr, ri_name):
    param_type = meta['renderman_type'] 
    if param_type not in RMAN_TYPE_TO_SDF:
        return
    sdf_type = RMAN_TYPE_TO_SDF[param_type]
    val = string_utils.convert_val(val, type_hint=param_type)      
    if param_type in ['color', 'vector', 'normal', 'point']:
        val = Gf.Vec3f(val)    
    primvarname = "ri:attributes:%s" % ri_name if is_riattr else "ri:%s" % ri_name
    primvar = primvars_api.CreatePrimvar(
        primvarname,
        sdf_type,
        UsdGeom.Tokens.constant,
    )
    primvar.Set(val)     

def export_geometry_attributes(stage, selected_objects_only=False):
    existing_prims = {}
    for prim in stage.Traverse():
        prim_name = prim.GetName()
        if prim_name not in existing_prims:
            existing_prims[prim_name] = prim
        # Also store sanitized name for matching
        sanitized = _sanitize_name(prim_name)
        if sanitized not in existing_prims:
            existing_prims[sanitized] = prim

    rm_scene = bpy.context.scene.renderman
    for obj in bpy.data.objects:
        if obj.type in ('LIGHT', 'CAMERA', 'SPEAKER'):
            continue    

        if selected_objects_only and not obj.select_get():
            continue

        obj_prim = existing_prims.get(obj.name) or existing_prims.get(_sanitize_name(obj.name))
        rm = getattr(obj, 'renderman', None)
        if rm is None:
            continue
        if obj.parent and hasattr(obj.parent, 'renderman'):
            inherit_node = None
        else:
            inherit_node = rm_scene
        primvars_api = UsdGeom.PrimvarsAPI(obj_prim)
        for prop_name, meta in rm.prop_meta.items():   
            if 'riattr' not in meta and 'primvar' not in meta:
                continue

            is_riattr = 'riattr' in meta
            if is_riattr:
                ri_name = meta['riattr']
            else:
                ri_name = meta['primvar']
            val = getattr(rm, prop_name)
            if not val:
                continue
            if 'inheritable' in meta:
                if float(val) == meta['inherit_true_value']:
                    if inherit_node == rm_scene:
                        for k, v in rm_scene.prop_meta.items():
                            if 'riattr' not in v and 'primvar' not in v:
                                continue
                            if 'riattr' in v and v['riattr'] == ri_name:
                                val = getattr(rm_scene, k)
                                break
                            elif 'primvar' in v and v['primvar'] == ri_name:
                                val = getattr(rm_scene, k)
                                break
                        if float(val) == meta['inherit_true_value']:
                            continue

            set_prim_primvar(primvars_api, val, meta, is_riattr, ri_name)  

        if hasattr(obj, 'data') and hasattr(obj.data, 'renderman'):
            # look for primvars on the datablock
            rm = obj.data.renderman
            for prop_name, meta in rm.prop_meta.items(): 
                if 'primvar' not in meta:
                    continue

                ri_name = meta['primvar']
                val = getattr(rm, prop_name)
                if not val:
                    continue
                set_prim_primvar(primvars_api, val, meta, False, ri_name)                    

def _sanitize_name(name):
    """Sanitize a name for use as a USD prim name.

    USD prim names can only contain alphanumeric chars and underscores,
    and cannot start with a digit.
    """
    sanitized = ''.join(c if c.isalnum() or c == '_' else '_' for c in name)
    if sanitized and sanitized[0].isdigit():
        sanitized = '_' + sanitized
    return sanitized


classes = [
    PRMAN_OT_ImportUSDAssets,
    PRMAN_OT_ExportUSDAssets,
]


def register():
    register_utils.rman_register_classes(classes)


def unregister():
    register_utils.rman_unregister_classes(classes)
