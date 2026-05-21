import os
import sys
from .rfb_utils.envconfig_utils import envconfig
from .rfb_utils import scene_utils
from .rfb_logger import rfb_log
from collections import OrderedDict
import numpy as np
import threading

class RmanDenoiser:

    def __init__(self, stats_mgr):
        self.stats_mgr = stats_mgr
        self.width = -1
        self.height = -1
        self.asymmetry = 0.0
        self.use_color_pass = False
        self.device = "CPU"
        self.useGPU = False
        self.gpu_bootstrap_thread = None

        # Denoiser
        self.denoiser = None

    def set_device(self, device):
        self.device = device
        self.useGPU = (self.device == "GPU")

    def set_use_gpu(self, useGPU):
        self.useGPU = useGPU
        
    def boostrap_gpu(self, qn):
        se = qn.SourceEncoder(2)
        model = os.path.join(envconfig().rmantree, "lib", "denoise", "trt", "w1-sym-gen4-float16")
        self.denoiser = qn.Denoiser(model, self.height, self.width, se)
        self.denoiser.freeMemory()        

    def bootstrap(self, width, height, asymmetry, use_color_pass):
        qn = None

        if self.useGPU:
            try:
                import QuicklyNoiselessTRT as qn
            except ImportError as e:
                rfb_log().error("Cannot import QuicklyNoiselessTRT module: %s" % str(e))
                # fallback/try CPU quicklynoiseless
                try:
                    import QuicklyNoiseless as qn
                    self.useGPU = False
                except ImportError as e:
                    rfb_log().error("Cannot import QuicklyNoiseless module: %s" % str(e))
                    self.denoiser = None
                    return             
        else:
            try:
                import QuicklyNoiseless as qn
            except ImportError as e:
                rfb_log().error("Cannot import QuicklyNoiseless module: %s" % str(e))
                self.denoiser = None
                return             

        self.width = width
        self.height = height
        self.asymmetry = asymmetry
        self.use_color_pass = use_color_pass

        if not self.useGPU:
            if asymmetry > 0.0:
                self.parameters = os.path.join(envconfig().rmantree, "lib", "denoise", "14433-renderman.param")
                self.topology = os.path.join(envconfig().rmantree, "lib", "denoise", "full_w1_5s_asym.topo")
            else:
                self.parameters = os.path.join(envconfig().rmantree, "lib", "denoise", "20973-renderman.param")
                self.topology = os.path.join(envconfig().rmantree, "lib", "denoise", "full_w1_5s_sym_gen2.topo")

            self.denoiser = qn.Denoiser(height, width, self.parameters, self.topology)
            #self.denoiser.enableWarping(-1.0, 1.0, False)
            self.denoiser.disableWarping()
        
        else:
            #self.gpu_bootstrap_thread = threading.Thread(target=self.boostrap_gpu, args=(qn,))
            #self.gpu_bootstrap_thread.start()    
            self.boostrap_gpu(qn)

    def denoise(self, passes, render, render_border):
        if self.denoiser is None:
            return None
    
        if self.gpu_bootstrap_thread:
            self.gpu_bootstrap_thread.join()
            self.gpu_bootstrap_thread = None
        
        total = len(passes)
        finished = 0
        self.stats_mgr._progress = int(0)
        self.stats_mgr.draw_message("Denoising (beauty)")

        denoised_passes = OrderedDict()

        # Extract the variance channels
        passInput = passes.get("variance").get("input", None)
        passNormal = passes.get("variance").get("normal", None)
        passNormalVariance = passes.get("variance").get("normal_variance", None)
        passInputVariance = passes.get("variance").get("input_variance", None)
        passAlbedo = passes.get("variance").get("albedo", None)
        passAlbedoVariance = passes.get("variance").get("albedo_variance", None)
        passSampleCount = passes.get("variance").get("sample_count", None)
        passAlpha = passes.get("variance").get("alpha", None)
        passAlphaVariance = passes.get("variance").get("alpha_variance", None)
        passDiffuse = passes.get("variance").get("diffuse", None)
        passDiffuseVariance = passes.get("variance").get("diffuse_variance", None)
        passSpecular = passes.get("variance").get("specular", None)
        passSpecularVariance = passes.get("variance").get("specular_variance", None)

        features = {}    

        if self.useGPU: 
            data_var_nm = 'datavar'
            features['albedo'] = passAlbedo
            features['albedovar'] = passAlbedoVariance
            features['normal'] = passNormal
            features['normalvar'] = passNormalVariance
            features["alpha"] = np.take(passAlpha, [0], axis=2)

        else:
            data_var_nm = 'dataVariance'
            features['albedo'] = passAlbedo
            features['albedoVariance'] = passAlbedoVariance
            features['normal'] = passNormal
            features['normalVariance'] = passNormalVariance
            features['sampleCount'] = passSampleCount
      
            if "asym" in self.topology:
                asymmetry = np.broadcast_to(self.asymmetry, shape=features["data"].shape[:-1] + (1,))
                features["asymmetry"] = asymmetry

            if "full" in self.topology and not "gen2" in self.topology:
                divideAlbedo = np.broadcast_to(0.0, shape=features["data"].shape[:-1] + (1,))
                features["divideAlbedo"] = divideAlbedo

        # first deal with denoising the beauty
        if self.use_color_pass:
            features["data"] = passInput
            features[data_var_nm] = passInputVariance
            self.denoiser.setFeatures(features, 0)
            self.denoiser.computeWeights()
            denoisedBeauty = self.denoiser.applyWeights([passInput])
        else:
            # denoise diffuse & specular
            # and then add together to get beauty
            features["data"] = passDiffuse
            features[data_var_nm] = passDiffuseVariance           
            self.denoiser.setFeatures(features, 0)
            self.denoiser.computeWeights()
            denoisedDiffuse = self.denoiser.applyWeights([passDiffuse])

            features["data"] = passSpecular
            features[data_var_nm] = passSpecularVariance
            self.denoiser.setFeatures(features, 0)
            self.denoiser.computeWeights()
            denoisedSpecular = self.denoiser.applyWeights([passSpecular])

            denoisedBeauty = denoisedDiffuse + denoisedSpecular

        features["data"] = passAlpha
        features[data_var_nm] = passAlphaVariance
        self.denoiser.setFeatures(features, 0)
        self.denoiser.computeWeights()
        denoisedAlpha = self.denoiser.applyWeights([passAlpha])
        

        # check for crop windows and borders
        use_border = render.use_border and not render.use_crop_to_border
        if render_border:
            start_y, end_y, start_x, end_x = render_border
        else: 
            size_x, size_y, start_x, end_x, start_y, end_y = scene_utils.get_render_borders(render, self.height, self.width)
        if use_border:            
            denoisedBeauty = denoisedBeauty[start_y:end_y,start_x:end_x,:]   
            denoisedAlpha = denoisedAlpha[start_y:end_y,start_x:end_x,:]   
        
        denoisedBeauty = denoisedBeauty.reshape((end_y-start_y)*(end_x-start_x), 3)
        denoisedAlpha = denoisedAlpha.reshape((end_y-start_y)*(end_x-start_x), 3)
        
        combined = np.concatenate((denoisedBeauty, denoisedAlpha), axis=1)
        combined = combined[:,:4] # alpha is 3 elements, we just want the first element
        denoised_passes["beauty"] = combined

        finished += 1
        self.stats_mgr._progress = int(100*finished/total)
        self.stats_mgr.draw_message("Denoising (beauty)")

        # now, denoise the other passes if we can
        for i, dspy_nm in enumerate(passes.keys()):
            if i == 0:
                continue
            p = passes[dspy_nm]
            self.stats_mgr.draw_message("Denoising (%s)" % dspy_nm)
            denoise_pass = None
            if p["num_channels"] == 3:
                if p["pass_type"] == "color":
                    features["data"] = passInput
                    features[data_var_nm] = passInputVariance
                else:
                    features["data"] = passAlpha
                    features[data_var_nm] = passAlphaVariance
                self.denoiser.setFeatures(features, 0)
                self.denoiser.computeWeights()
                denoise_pass = self.denoiser.applyWeights([p['input']])
                if use_border:
                    denoise_pass = denoise_pass[start_y:end_y,start_x:end_x,:]
                denoise_pass = denoise_pass.reshape((end_y-start_y)*(end_x-start_x), 3)
            elif p["num_channels"] == 1:
                features["data"] = passAlpha
                features[data_var_nm] = passAlphaVariance
                self.denoiser.setFeatures(features, 0)
                self.denoiser.computeWeights()
                denoise_pass = self.denoiser.applyWeights([p['input']])  
                if use_border:
                    denoise_pass = denoise_pass[start_y:end_y,start_x:end_x,:]  
                denoise_pass = denoise_pass.reshape((end_y-start_y)*(end_x-start_x), 3)
                denoise_pass = denoise_pass[:,:1]  
            denoised_passes[dspy_nm] = denoise_pass   
            finished += 1
            self.stats_mgr._progress = int(100*finished/total)    

        finished += 1
        self.stats_mgr._progress = int(100)               

        return denoised_passes
