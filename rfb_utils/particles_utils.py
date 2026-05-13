from mathutils import Vector
import numpy as np
from ..rfb_utils.timer_utils import time_this

def get_particles(ob, psys, inv_mtx, frame, valid_frames=None, get_next_P=False, get_width=True):
    valid_frames = (frame, frame) if valid_frames is None else valid_frames
    rm = psys.settings.renderman                                                                                                                                 
    n = len(psys.particles)                                                                                                                                      
                                                                                                                                                                                                                                                                                                        
    birth = np.zeros(n, dtype=np.float32)                                                                                                                        
    die = np.zeros(n, dtype=np.float32)                                                                                                                          
    psys.particles.foreach_get('birth_time', birth)                                                                                                              
    psys.particles.foreach_get('die_time', die)  

    # mask to check if particle is valid                                                                                                                
    valid_mask = (die >= valid_frames[-1]) & (birth <= valid_frames[0])                                                                                          
                                                                                                                                                                
    locations = np.zeros(n * 3, dtype=np.float32)                                                                                                                
    psys.particles.foreach_get('location', locations)                                                                                                            
    locations = locations.reshape(-1, 3)[valid_mask]                                                                                                             
                                                                                                                                                                
    # matrix multiply
    inv = np.array(inv_mtx, dtype=np.float32).reshape(4, 4)                                                                                                      
    ones = np.ones((len(locations), 1), dtype=np.float32)                                                                                                        
    P = (np.hstack([locations, ones]) @ inv.T)[:, :3]                                                                                                            
                                                                                                                                                                
    next_P = []                                                                                                                                                  
    if get_next_P:                                                                                                                                               
        velocities = np.zeros(n * 3, dtype=np.float32)                                                       
        lifetimes = np.zeros(n, dtype=np.float32)                                                                                                                
        psys.particles.foreach_get('velocity', velocities)                                                                                                       
        psys.particles.foreach_get('lifetime', lifetimes)                                                                                                        
        velocities = velocities.reshape(-1, 3)[valid_mask]                                                                                                       
        lifetimes = lifetimes[valid_mask]                                                                                                                        
        vel_scaled = (velocities / lifetimes[:, np.newaxis]) * rm.scale_velocity_blur                                                                            
        next_P = P + (np.hstack([vel_scaled, np.zeros((len(vel_scaled), 1))]) @ inv.T)[:, :3]                                                                    
                                                                                                                                                                
    width = []                                                                                                                                                   
    if get_width:                                                                                                                                                
        sizes = np.zeros(n, dtype=np.float32)                                                                                                                    
        alive = np.zeros(n, dtype=np.int32)                                                                  
        psys.particles.foreach_get('size', sizes)                                                                                                                
        psys.particles.foreach_get('alive_state', alive)
        sizes = sizes[valid_mask]                                                                                                                                                                                                                                               
        width = sizes                                                                              
                                    
    return (P.ravel(), next_P.ravel() if get_next_P else [], width)       

def get_primvars_particle(primvar, frame, psys, subframes, sample):
    rm = psys.settings.renderman
    if len(rm.prim_vars) < 1:
        return
    
    n = len(psys.particles)                                                                                                                                           
    birth = np.zeros(n, dtype=np.float32)                                                                                                                        
    die = np.zeros(n, dtype=np.float32)                                                                                                                          
    lifetime = np.zeros(n, dtype=np.float32)
    psys.particles.foreach_get('birth_time', birth)                                                                                                              
    psys.particles.foreach_get('die_time', die)                                                                                                                  
    psys.particles.foreach_get('lifetime', lifetime)                                                                                                             
    valid_mask = (die >= subframes[-1]) & (birth <= subframes[0])  

    for p in rm.prim_vars:
        pvars = []
        if p.name == "":
            continue

        if p.data_source in ('VELOCITY', 'ANGULAR_VELOCITY'):
            pvars = np.zeros(n * 3, dtype=np.float32)                                                                                                            
            if p.data_source == 'VELOCITY':                                                                                                                      
                psys.particles.foreach_get('velocity', pvars)                                                                                                    
            else:                                                                                                                                                
                psys.particles.foreach_get('angular_velocity', pvars)                                                                                            
            pvars = pvars.reshape(-1, 3)[valid_mask].ravel()                                                 
            primvar.SetVectorDetail(p.name, pvars.data, "vertex", sample)             

        elif p.data_source in \
                ('SIZE', 'AGE', 'BIRTH_TIME', 'DIE_TIME', 'LIFE_TIME', 'ID'):
            if p.data_source == 'SIZE':                                                                                                                          
                pvars = np.zeros(n, dtype=np.float32)                                                                                                            
                psys.particles.foreach_get('size', pvars)                                                    
                pvars = pvars[valid_mask]                                                                                                                        
            elif p.data_source == 'AGE':                                                                                                                         
                pvars = (frame - birth[valid_mask]) / np.maximum(lifetime[valid_mask], 1e-6)                                                                                                                     
            elif p.data_source == 'BIRTH_TIME':                                                                                                                  
                pvars = birth[valid_mask]                                                                                                                        
            elif p.data_source == 'DIE_TIME':                                                                                                                    
                pvars = die[valid_mask]                                                                                                                          
            elif p.data_source == 'LIFE_TIME':                                                               
                lt = np.zeros(n, dtype=np.float32)                                                                                                               
                psys.particles.foreach_get('lifetime', lt)                                                                                                       
                pvars = lt[valid_mask]                                                                                                                           
            elif p.data_source == 'ID':                                                                                                                          
                pvars = np.arange(n, dtype=np.int32)[valid_mask]                                             
            primvar.SetFloatDetail(p.name, pvars.data, "vertex", sample)             