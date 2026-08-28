from ..rman_constants import RFB_PREFS_NAME
import bpy
import sys
import os
import site

def get_addon_prefs():
    try:
        addon = bpy.context.preferences.addons[RFB_PREFS_NAME]
        return addon.preferences
    except:
        # try looking for all variants of RFB_PREFS_NAME
        for k, v in bpy.context.preferences.addons.items():
            if RFB_PREFS_NAME in k:
                return v
        return None

class PySideStatus:

    def __init__(self, found, version, source, path):
        self.found = found
        self.version = version
        self.source = source
        self.path = path
    
def _get_pyside6_status():
    """Check if PySide6 is installed and return (installed, version)."""
    try:
        import PySide6
        pyside6_path = PySide6.__path__[0]                                                                                                                                                                                                          
        rmantree = os.environ.get("RMANTREE", "")
        user_site = site.getusersitepackages()                                                                                                                                                                                                          
        if pyside6_path.startswith(sys.prefix):
            source = "Blender"  
        elif user_site and pyside6_path.startswith(user_site):                                                                                                                                                                                                       
            source = "User"                                                                                                                                                                                                                                                   
        elif rmantree and pyside6_path.startswith(rmantree):
            source = "RenderMan"                                                                                                                                                                                                                                     
        else:                                         
            source = "External"        
        return PySideStatus(True, PySide6.__version__, source, PySide6.__path__[0])
    except ImportError:
        return PySideStatus(False, None, None, None)

def using_qt():
    if bpy.app.background:
        return False
    return get_pref('rman_ui_framework') == 'QT'

def show_wip_qt():
    if bpy.app.background:
        return False
    if not _have_pyside():
        return False        
    return get_pref('rman_show_wip_qt')

def single_node_view():
    return get_pref('rman_single_node_view')

def get_pref(pref_name='', default=None):
    """ Return the value of a preference

    Args:
        pref_name (str) - name of the preference to look up
        default (AnyType) - default to return, if pref_name doesn't exist

    Returns:
        (AnyType) - preference value.
    """

    prefs = get_addon_prefs()
    if not prefs:
        if default is None:
            from ..preferences import __DEFAULTS__
            default = __DEFAULTS__.get(pref_name, None)
        return default
    return getattr(prefs, pref_name, default)

def get_bl_temp_dir():
    return bpy.context.preferences.filepaths.temporary_directory