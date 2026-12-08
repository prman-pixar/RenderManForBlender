from bpy.props import (StringProperty, BoolProperty, EnumProperty)

from ...rman_ui.rman_ui_base import CollectionPanel   
from ...rfb_utils import scene_utils
from ...rfb_utils import shadergraph_utils
from ...rfb_logger import rfb_log
from ... import rfb_icons
from ...rman_constants import RFB_PLATFORM
from ...rfb_utils.prefs_utils import using_qt, show_wip_qt, _get_pyside6_status
from ...rman_operators.rman_operators_collections import return_empty_list   
from ...rman_config import __RFB_CONFIG_DICT__ as rfb_config
from ...rman_ui import rfb_qt as rfb_qt
import bpy
import re
import os
import math

LIGHT_MIXER_WINDOW = None 
RMAN_QT_LIGHTMIXER = None
UI_FILE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ui_files')

def _kelvin_to_rgb(kelvin):
    """Convert colour temperature in Kelvin to an (r, g, b) tuple (0-255).
    Based on Tanner Helland's algorithm with boosted blue above 6600K
    to match the visible sky-blue at high colour temperatures."""
    _math = __import__('math')
    temp = max(1000, min(40000, kelvin)) / 100.0
    if temp <= 66:
        r = 255
        g = 99.4708025861 * _math.log(temp) - 161.1195681661
        g = max(0, min(255, g))
    else:
        r = 329.698727446 * ((temp - 60) ** -0.1332047592)
        r = max(0, min(255, r))
        g = 288.1221695283 * ((temp - 60) ** -0.0755148492)
        g = max(0, min(255, g))
    if temp >= 66:
        b = 255
    elif temp <= 19:
        b = 0
    else:
        b = 138.5177312231 * _math.log(temp - 10) - 305.0447927307
        b = max(0, min(255, b))
    return int(r), int(g), int(b)


def _qt_light_icon_path(shader_name):
    """Resolve an existing RenderMan light PNG from the add-on's rfb_icons folder."""
    try:
        icon_dir = os.path.dirname(os.path.abspath(rfb_icons.__file__))
    except Exception:
        # rman_operators/rman_operators_editors -> RenderManForBlender/rfb_icons
        icon_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "rfb_icons")

    if not os.path.isdir(icon_dir):
        return None

    def norm(value):
        return re.sub(r'[^a-z0-9]+', '', value.lower())

    shader_key = norm(shader_name or "")
    type_keys = {
        "pxrdomelight": ("pxrdomelight", "domelight", "dome"),
        "pxrrectlight": ("pxrrectlight", "rectlight", "rect"),
        "pxrdisklight": ("pxrdisklight", "disklight", "disk"),
        "pxrspherelight": ("pxrspherelight", "spherelight", "sphere"),
        "pxrcylinderlight": ("pxrcylinderlight", "cylinderlight", "cylinder"),
        "pxrdistantlight": ("pxrdistantlight", "distantlight", "distant"),
        "pxrenvdaylight": ("pxrenvdaylight", "envdaylight", "daylight", "dome"),
    }
    wanted = type_keys.get(shader_key, (shader_key,))

    candidates = []
    try:
        for filename in os.listdir(icon_dir):
            if not filename.lower().endswith((".png", ".jpg", ".jpeg")):
                continue
            file_key = norm(os.path.splitext(filename)[0])
            score = 0
            for rank, key in enumerate(wanted):
                if key and file_key == key:
                    score = max(score, 100 - rank)
                elif key and key in file_key:
                    score = max(score, 70 - rank)
            if score:
                candidates.append((score, len(filename), os.path.join(icon_dir, filename)))
    except Exception:
        return None

    if not candidates:
        return None
    candidates.sort(key=lambda item: (-item[0], item[1], item[2].lower()))
    return candidates[0][2]

def get_qt_lightmixer_class():
    try:
        from rman_utils.vendor.Qt import QtCore, QtWidgets, QtGui 
        from rman_utils.vendor.Qt import QtCompat
    except ModuleNotFoundError as e:
        rfb_log().error("Cannot import PySide: %s" % str(e))
        return None
    except ImportError as e:
        rfb_log().error("Cannot import PySide: %s" % str(e))
        return None
    
    global RMAN_QT_LIGHTMIXER
    RmanQtWrapper = rfb_qt.get_rman_qt_wrapper()
    class LightMixerQtLightCard(QtWidgets.QWidget):
        def __init__(self, *args, **kwargs): 
            super(LightMixerQtLightCard, self).__init__(parent=kwargs.get("parent", None))            
            self.m_ui = QtCompat.loadUi(os.path.join(UI_FILE_DIR, "Light_Mixer_Light_Card.ui"), self)
            self.setObjectName("LightMixerCardWrapper")
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
            self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
            self._collapsed_height = 117
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            if self.m_ui:
                self.m_ui.setMinimumHeight(0)
                self.m_ui.setMaximumHeight(16777215)
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)

            self.parent = kwargs["parent"]
            self._focus_opacity_effect = None
            # Treat clicks on non-interactive card surfaces as a focus-card click.
            # Controls keep their normal behaviour and are deliberately excluded.
            for _w in [self] + self.findChildren(QtWidgets.QWidget):
                if isinstance(_w, (QtWidgets.QAbstractButton, QtWidgets.QAbstractSlider,
                                   QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox,
                                   QtWidgets.QLineEdit)):
                    continue
                _w.installEventFilter(self)
            
            self.ob = kwargs['ob']
            self.light_name = self.ob.name
            self.light_shader = shadergraph_utils.get_light_node(self.ob) 

            # get widgets
            self.light_name_lbl = self.m_ui.findChild(QtWidgets.QLabel, "lightName")
            self.light_name_lbl.setText(self.light_name)
            self.light_icon_lbl = self.m_ui.findChild(QtWidgets.QLabel, "lightIcon")
            if self.light_icon_lbl:
                icon_path = _qt_light_icon_path(self.light_shader.bl_label)
                if icon_path and os.path.exists(icon_path):
                    pix = QtGui.QPixmap(icon_path)
                    if not pix.isNull():
                        self.light_icon_lbl.setPixmap(pix.scaled(20, 20, QtCore.Qt.AspectRatioMode.KeepAspectRatio, QtCore.Qt.TransformationMode.SmoothTransformation))
                        self.light_icon_lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.intensity_lbl = self.m_ui.findChild(QtWidgets.QLabel, "intensityLabel")
            self.intensity_slider = self.m_ui.findChild(QtWidgets.QSlider, "intensitySlider")
            self.intensity_value_wdgt = self.m_ui.findChild(QtWidgets.QDoubleSpinBox, "intensityValue")
            self.exposure_slider = self.m_ui.findChild(QtWidgets.QSlider, "exposureSlider")
            self.exposure_value_wdgt = self.m_ui.findChild(QtWidgets.QDoubleSpinBox, "exposureValue")
            self.color_lbl = self.m_ui.findChild(QtWidgets.QLabel, "colorLabel")
            self.color_btn = self.m_ui.findChild(QtWidgets.QPushButton, "colorButton")
            self.temperature_lbl = self.m_ui.findChild(QtWidgets.QLabel, "temperatureLabel")
            self.enable_temp_btn = self.m_ui.findChild(QtWidgets.QPushButton, "enableTempButton")
            self.temperature_slider = self.m_ui.findChild(QtWidgets.QSlider, "temperatureSlider")
            self.temperature_value_wdgt = self.m_ui.findChild(QtWidgets.QSpinBox, "temperatureValue")
            self.diff_btn = None
            self.spec_btn = None
            self.mute_btn = self.m_ui.findChild(QtWidgets.QPushButton, "muteButton")
            self.solo_btn = self.m_ui.findChild(QtWidgets.QPushButton, "soloButton")
            self.advanced_toggle_btn = self.m_ui.findChild(QtWidgets.QToolButton, "advancedToggleButton")
            self.advanced_panel = self.m_ui.findChild(QtWidgets.QFrame, "advancedPanel")
            self.rotation_group = self.m_ui.findChild(QtWidgets.QWidget, "rotationGroup")
            self.map_sat_group = self.m_ui.findChild(QtWidgets.QWidget, "mapSatGroup")
            self.spec_amount_group = self.m_ui.findChild(QtWidgets.QWidget, "specAmountGroup")
            self.diffuse_amount_group = self.m_ui.findChild(QtWidgets.QWidget, "diffuseAmountGroup")
            self.int_near_dist_group = self.m_ui.findChild(QtWidgets.QWidget, "intNearDistGroup")
            self.cone_angle_group = self.m_ui.findChild(QtWidgets.QWidget, "coneAngleGroup")
            self.cone_softness_group = self.m_ui.findChild(QtWidgets.QWidget, "coneSoftnessGroup")
            self.normalize_group = self.m_ui.findChild(QtWidgets.QWidget, "normalizeGroup")
            self.viz_refract_group = self.m_ui.findChild(QtWidgets.QWidget, "vizRefractGroup")

            # Advanced light-control widgets.
            self.rotation_slider = self.m_ui.findChild(QtWidgets.QSlider, "rotationSlider")
            self.rotation_value_wdgt = self.m_ui.findChild(QtWidgets.QSpinBox, "rotationValue")
            self.map_sat_slider = self.m_ui.findChild(QtWidgets.QSlider, "mapSatSlider")
            self.map_sat_value_wdgt = self.m_ui.findChild(QtWidgets.QDoubleSpinBox, "mapSatValue")
            self.spec_amount_slider = self.m_ui.findChild(QtWidgets.QSlider, "specAmountSlider")
            self.spec_amount_value_wdgt = self.m_ui.findChild(QtWidgets.QDoubleSpinBox, "specAmountValue")
            self.diffuse_amount_slider = self.m_ui.findChild(QtWidgets.QSlider, "diffuseAmountSlider")
            self.diffuse_amount_value_wdgt = self.m_ui.findChild(QtWidgets.QDoubleSpinBox, "diffuseAmountValue")
            self.int_near_dist_slider = self.m_ui.findChild(QtWidgets.QSlider, "intNearDistSlider")
            self.int_near_dist_value_wdgt = self.m_ui.findChild(QtWidgets.QDoubleSpinBox, "intNearDistValue")
            self.cone_angle_slider = self.m_ui.findChild(QtWidgets.QSlider, "coneAngleSlider")
            self.cone_angle_value_wdgt = self.m_ui.findChild(QtWidgets.QSpinBox, "coneAngleValue")
            self.cone_softness_slider = self.m_ui.findChild(QtWidgets.QSlider, "coneSoftnessSlider")
            self.cone_softness_value_wdgt = self.m_ui.findChild(QtWidgets.QDoubleSpinBox, "coneSoftnessValue")
            self.normalize_btn = self.m_ui.findChild(QtWidgets.QPushButton, "normalizeButton")
            self.viz_refract_btn = self.m_ui.findChild(QtWidgets.QPushButton, "vizRefractButton")

            # Show the relevant extra controls by RenderMan light type.
            light_type = getattr(self.light_shader, "bl_label", "") if self.light_shader else ""
            is_dome = light_type == "PxrDomeLight"
            is_shape = light_type in ("PxrRectLight", "PxrDiskLight", "PxrSphereLight", "PxrCylinderLight", "PxrDistantLight")
            dome_groups = (self.rotation_group, self.map_sat_group, self.spec_amount_group, self.diffuse_amount_group)
            shape_groups = (self.spec_amount_group, self.diffuse_amount_group, self.int_near_dist_group, self.cone_angle_group, self.cone_softness_group, self.normalize_group, self.viz_refract_group)
            all_groups = (self.rotation_group, self.map_sat_group, self.spec_amount_group, self.diffuse_amount_group, self.int_near_dist_group, self.cone_angle_group, self.cone_softness_group, self.normalize_group, self.viz_refract_group)
            visible_groups = dome_groups if is_dome else (shape_groups if is_shape else ())
            for group in all_groups:
                if group:
                    group.setVisible(group in visible_groups)
            # Arrange the advanced controls explicitly per light type.
            # This preserves the reference layout instead of letting hidden widgets
            # leave gaps in the shared Designer grid.
            advanced_layout = self.advanced_panel.layout() if self.advanced_panel else None
            if advanced_layout:
                for group in all_groups:
                    if group:
                        advanced_layout.removeWidget(group)

                if is_dome:
                    dome_layout = (
                        (self.rotation_group, 0, 0),
                        (self.map_sat_group, 0, 1),
                        (self.spec_amount_group, 0, 2),
                        (self.diffuse_amount_group, 0, 3),
                    )
                    for group, row, col in dome_layout:
                        if group:
                            advanced_layout.addWidget(group, row, col)
                elif is_shape:
                    # Exact two-row layout from the approved reference:
                    # SPEC | DIFFUSE | INT NEAR DIST | NORMALIZE
                    # CONE ANGLE | CONE SOFTNESS | [blank] | VIZ REFRACT
                    shape_layout = (
                        (self.spec_amount_group, 0, 0),
                        (self.diffuse_amount_group, 0, 1),
                        (self.int_near_dist_group, 0, 2),
                        (self.normalize_group, 0, 3),
                        (self.cone_angle_group, 1, 0),
                        (self.cone_softness_group, 1, 1),
                        (self.viz_refract_group, 1, 3),
                    )
                    for group, row, col in shape_layout:
                        if group:
                            if group in (self.normalize_group, self.viz_refract_group):
                                # Keep these controls in the advanced drawer, but push
                                # them to the far right so they visually sit beneath
                                # the main DIFF / SPEC buttons.
                                group.setFixedWidth(100)
                                gl = group.layout()
                                if gl:
                                    for i in range(gl.count()):
                                        item = gl.itemAt(i)
                                        w = item.widget()
                                        if w:
                                            gl.setAlignment(w, QtCore.Qt.AlignHCenter)
                                advanced_layout.addWidget(group, row, col, 1, 1, QtCore.Qt.AlignRight)
                            else:
                                advanced_layout.addWidget(group, row, col)

            self._advanced_row_count = 1 if is_dome else (2 if is_shape else 0)
            if self.advanced_toggle_btn:
                self.advanced_toggle_btn.setVisible(True)
                self.advanced_toggle_btn.toggled.connect(self._toggle_advanced_controls)
            if self.advanced_panel:
                self.advanced_panel.setVisible(False)

            # hide/unhide
            show = self.parent.show_intensity
            self.intensity_slider.setVisible(show)
            self.intensity_value_wdgt.setVisible(show)
            self.intensity_lbl.setVisible(show) 
            show = self.parent.show_color
            self.color_btn.setVisible(show)

            # set values:
            self.update_values()

            # connect
            self.color_btn.pressed.connect(self.onColorPicker)
            self.intensity_slider.valueChanged.connect(self.intensity_slider_changed)
            self.intensity_value_wdgt.valueChanged.connect(self.intensity_value_changed)
            self.exposure_slider.valueChanged.connect(self.exposure_slider_changed)
            self.exposure_value_wdgt.valueChanged.connect(self.exposure_value_changed)
            self.enable_temp_btn.toggled.connect(self.enable_temp_pushed)
            self.temperature_slider.valueChanged.connect(self.temperature_slider_changed)
            self.temperature_value_wdgt.valueChanged.connect(self.temperature_value_changed)
            if self.diff_btn:
                self.diff_btn.toggled.connect(self.diff_button_pushed)
            if self.spec_btn:
                self.spec_btn.toggled.connect(self.spec_button_pushed)
            self.mute_btn.toggled.connect(self.mute_button_pushed)
            self.solo_btn.toggled.connect(self.solo_button_pushed)

            # Double-click on slider handle snaps back to previous value
            for slider in (self.intensity_slider, self.exposure_slider, self.temperature_slider):
                if slider:
                    slider._prev_value = slider.value()
                    slider.sliderPressed.connect(lambda s=slider: setattr(s, '_prev_value', s.value()))
                    slider.installEventFilter(self._SliderDoubleClickFilter(slider, self))

            # Restyle M/S with icons (buttons are positioned in the .ui)
            rfb_icon_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                "rfb_icons"
            )
            mute_off = os.path.join(rfb_icon_dir, "muteRig_unselected.png")
            mute_on = os.path.join(rfb_icon_dir, "muteRig_selected.png")
            solo_off = os.path.join(rfb_icon_dir, "muteSolo_unselected.png")
            solo_on = os.path.join(rfb_icon_dir, "muteSolo_selected.png")
            self._mute_icons = (mute_off, mute_on)
            self._solo_icons = (solo_off, solo_on)

            for btn, off_icon in [(self.mute_btn, mute_off), (self.solo_btn, solo_off)]:
                btn.setText("")
                btn.setFixedSize(15, 15)
                if os.path.exists(off_icon):
                    btn.setIcon(QtGui.QIcon(off_icon))
                    btn.setIconSize(QtCore.QSize(15, 15))
                btn.setStyleSheet(
                    "QPushButton { background:transparent; border:none; padding:0; margin:0; }"
                    "QPushButton:checked { background:transparent; }"
                )

            def update_mute_icon(checked):
                icon = self._mute_icons[1] if checked else self._mute_icons[0]
                if os.path.exists(icon):
                    self.mute_btn.setIcon(QtGui.QIcon(icon))
            def update_solo_icon(checked):
                icon = self._solo_icons[1] if checked else self._solo_icons[0]
                if os.path.exists(icon):
                    self.solo_btn.setIcon(QtGui.QIcon(icon))
            self.mute_btn.toggled.connect(update_mute_icon)
            self.solo_btn.toggled.connect(update_solo_icon)

            self.mute_btn.setChecked(self.ob.renderman.mute)
            self.solo_btn.setChecked(self.ob.renderman.solo)

            # Close button with icon
            rfb_icon_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                "rfb_icons"
            )
            close_off = os.path.join(rfb_icon_dir, "close_un_selected.png")
            close_on = os.path.join(rfb_icon_dir, "close_highlights.png")
            self.close_btn = QtWidgets.QPushButton()
            self.close_btn.setFixedSize(15, 15)
            if os.path.exists(close_off):
                self.close_btn.setIcon(QtGui.QIcon(close_off))
                self.close_btn.setIconSize(QtCore.QSize(15, 15))
            self.close_btn.setStyleSheet(
                "QPushButton { background:transparent; border:none; padding:0; margin:0; }"
            )
            if os.path.exists(close_on):
                self.close_btn.enterEvent = lambda e, btn=self.close_btn, icon=close_on: btn.setIcon(QtGui.QIcon(icon))
                self.close_btn.leaveEvent = lambda e, btn=self.close_btn, icon=close_off: btn.setIcon(QtGui.QIcon(icon))
            state_layout = self.m_ui.findChild(QtWidgets.QLayout, "stateButtonsLayout")
            if state_layout:
                state_layout.insertStretch(0)
                state_layout.addWidget(self.close_btn)
            self.close_btn.clicked.connect(self._close_card)

            # Advanced controls.  Sliders use integer UI ranges but write the
            # native RenderMan float parameters.
            if self.rotation_slider:
                self.rotation_slider.valueChanged.connect(self.rotation_slider_changed)
            if self.rotation_value_wdgt:
                self.rotation_value_wdgt.valueChanged.connect(self.rotation_value_changed)
            if self.map_sat_slider:
                self.map_sat_slider.valueChanged.connect(self.map_sat_slider_changed)
            if self.map_sat_value_wdgt:
                self.map_sat_value_wdgt.valueChanged.connect(self.map_sat_value_changed)
            if self.spec_amount_slider:
                self.spec_amount_slider.valueChanged.connect(self.spec_amount_slider_changed)
            if self.spec_amount_value_wdgt:
                self.spec_amount_value_wdgt.valueChanged.connect(self.spec_amount_value_changed)
            if self.diffuse_amount_slider:
                self.diffuse_amount_slider.valueChanged.connect(self.diffuse_amount_slider_changed)
            if self.diffuse_amount_value_wdgt:
                self.diffuse_amount_value_wdgt.valueChanged.connect(self.diffuse_amount_value_changed)
            if self.int_near_dist_slider:
                self.int_near_dist_slider.valueChanged.connect(self.int_near_dist_slider_changed)
            if self.int_near_dist_value_wdgt:
                self.int_near_dist_value_wdgt.valueChanged.connect(self.int_near_dist_value_changed)
            if self.cone_angle_slider:
                self.cone_angle_slider.valueChanged.connect(self.cone_angle_slider_changed)
            if self.cone_angle_value_wdgt:
                self.cone_angle_value_wdgt.valueChanged.connect(self.cone_angle_value_changed)
            if self.cone_softness_slider:
                self.cone_softness_slider.valueChanged.connect(self.cone_softness_slider_changed)
            if self.cone_softness_value_wdgt:
                self.cone_softness_value_wdgt.valueChanged.connect(self.cone_softness_value_changed)
            if self.normalize_btn:
                self.normalize_btn.toggled.connect(self.normalize_button_pushed)
            if self.viz_refract_btn:
                self.viz_refract_btn.toggled.connect(self.viz_refract_button_pushed)

        def _toggle_advanced_controls(self, checked):
            if not self.advanced_panel:
                return

            self.advanced_panel.setVisible(checked)

            if self.m_ui:
                self.m_ui.setMinimumHeight(0)
                self.m_ui.setMaximumHeight(16777215)

            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)

            if self.advanced_toggle_btn:
                self.advanced_toggle_btn.setText(("⌄" if checked else "▸") + "  LIGHT CONTROLS")

            self.adjustSize()
            if self.m_ui:
                self.m_ui.adjustSize()
            self.updateGeometry()

        def update_values(self):        
            if self.light_shader.bl_label == 'PxrEnvDayLight':
                clr = self.light_shader.skyTint
                self.color_param = "skyTint"
                self.intensity_value = self.light_shader.intensity
                self.exposure_value = self.light_shader.exposure                
            else:
                clr = self.light_shader.lightColor
                self.color_param = "lightColor"
                self.intensity_value = self.light_shader.intensity
                self.exposure_value = self.light_shader.exposure

            self._default = QtGui.QColor.fromRgbF(clr[0], clr[1], clr[2])
            self._color = self._default
            self.color_dlg = None
            self.color_btn.setStyleSheet("background-color: %s;" % self._default.name())

            self.intensity_slider.setValue(self.intensity_value)
            self.intensity_value_wdgt.setValue(self.intensity_value)

            self.exposure_slider.setValue(self.exposure_value)
            self.exposure_value_wdgt.setValue(self.exposure_value)

            self._update_intensity_color()
            self._update_exposure_color()

            # Temperature and contribution controls are available on standard Pxr lights.
            has_temperature = hasattr(self.light_shader, "temperature")
            if has_temperature:
                enable_temperature = bool(getattr(self.light_shader, "enableTemperature"))
                self.enable_temp_btn.blockSignals(True)
                self.enable_temp_btn.setChecked(enable_temperature)
                self.enable_temp_btn.setText("ON" if enable_temperature else "OFF")
                self.enable_temp_btn.blockSignals(False)

                self.color_lbl.setVisible(not enable_temperature)
                self.color_btn.setVisible(not enable_temperature)

                self.temperature_slider.setEnabled(enable_temperature)
                self.temperature_value_wdgt.setEnabled(enable_temperature)
                self.temperature_slider.setVisible(enable_temperature)
                self.temperature_value_wdgt.setVisible(enable_temperature)
                temperature = int(getattr(self.light_shader, "temperature"))
                temperature = max(1000, min(12000, temperature))
                self.temperature_slider.setValue(temperature)
                self.temperature_value_wdgt.setValue(temperature)
                self._update_temperature_color(temperature)
            else:
                self.enable_temp_btn.setVisible(False)
                self.temperature_slider.setVisible(False)
                self.temperature_value_wdgt.setVisible(False) 
                self.temperature_lbl.setVisible(False)               

            has_diffuse = hasattr(self.light_shader, "diffuse")
            has_specular = hasattr(self.light_shader, "specular")
            if self.diff_btn:
                self.diff_btn.setEnabled(has_diffuse)
                self.diff_btn.setChecked(bool(getattr(self.light_shader, "diffuse", 1.0)) if has_diffuse else False)
            if self.spec_btn:
                self.spec_btn.setEnabled(has_specular)
                self.spec_btn.setChecked(bool(getattr(self.light_shader, "specular", 1.0)) if has_specular else False)


            # Advanced controls: pull current values from the light/object.
            if self.rotation_slider and self.rotation_value_wdgt:
                deg = int(round(math.degrees(self.ob.rotation_euler[2]) % 360.0))
                self._set_pair(self.rotation_slider, self.rotation_value_wdgt, deg, deg)

            self._load_scaled_pair(self.map_sat_slider, self.map_sat_value_wdgt, "colorMapSaturation", 100.0)
            self._load_scaled_pair(self.spec_amount_slider, self.spec_amount_value_wdgt, "specular", 100.0)
            self._load_scaled_pair(self.diffuse_amount_slider, self.diffuse_amount_value_wdgt, "diffuse", 100.0)
            self._load_scaled_pair(self.int_near_dist_slider, self.int_near_dist_value_wdgt, "intensityNearDist", 1.0)
            self._load_scaled_pair(self.cone_angle_slider, self.cone_angle_value_wdgt, "coneAngle", 1.0)
            self._load_scaled_pair(self.cone_softness_slider, self.cone_softness_value_wdgt, "coneSoftness", 100.0)

            if self.normalize_btn:
                self.normalize_btn.setEnabled(hasattr(self.light_shader, "areaNormalize"))
                self.normalize_btn.blockSignals(True)
                self.normalize_btn.setChecked(bool(getattr(self.light_shader, "areaNormalize", 0)))
                self.normalize_btn.setText("ON" if self.normalize_btn.isChecked() else "OFF")
                self.normalize_btn.blockSignals(False)
            if self.viz_refract_btn:
                self.viz_refract_btn.setEnabled(hasattr(self.light_shader, "visibleInRefractionPath"))
                self.viz_refract_btn.blockSignals(True)
                self.viz_refract_btn.setChecked(bool(getattr(self.light_shader, "visibleInRefractionPath", 0)))
                self.viz_refract_btn.setText("ON" if self.viz_refract_btn.isChecked() else "OFF")
                self.viz_refract_btn.blockSignals(False)

        def _set_pair(self, slider, value_widget, slider_value, display_value):
            if not slider or not value_widget:
                return
            slider.blockSignals(True)
            value_widget.blockSignals(True)
            slider.setValue(int(round(slider_value)))
            value_widget.setValue(display_value)
            slider.blockSignals(False)
            value_widget.blockSignals(False)

        def _load_scaled_pair(self, slider, value_widget, param, scale):
            if not slider or not value_widget:
                return
            enabled = bool(self.light_shader and hasattr(self.light_shader, param))
            slider.setEnabled(enabled)
            value_widget.setEnabled(enabled)
            if enabled:
                val = float(getattr(self.light_shader, param))
                self._set_pair(slider, value_widget, val * scale, val)

        def _write_scaled_pair_from_slider(self, slider, value_widget, param, scale):
            val = float(slider.value()) / scale
            value_widget.blockSignals(True)
            value_widget.setValue(val)
            value_widget.blockSignals(False)
            self.update_shader(param, val)

        def _write_scaled_pair_from_value(self, slider, value_widget, param, scale):
            val = float(value_widget.value())
            slider.blockSignals(True)
            slider.setValue(int(round(val * scale)))
            slider.blockSignals(False)
            self.update_shader(param, val)

        def rotation_slider_changed(self, val):
            self.rotation_value_wdgt.blockSignals(True)
            self.rotation_value_wdgt.setValue(int(val))
            self.rotation_value_wdgt.blockSignals(False)
            self.ob.rotation_euler[2] = math.radians(float(val))
            self.ob.update_tag()

        def rotation_value_changed(self, val):
            val = int(val)
            self.rotation_slider.blockSignals(True)
            self.rotation_slider.setValue(val)
            self.rotation_slider.blockSignals(False)
            self.ob.rotation_euler[2] = math.radians(float(val))
            self.ob.update_tag()

        def map_sat_slider_changed(self, val):
            self._write_scaled_pair_from_slider(self.map_sat_slider, self.map_sat_value_wdgt, "colorMapSaturation", 100.0)
        def map_sat_value_changed(self, val):
            self._write_scaled_pair_from_value(self.map_sat_slider, self.map_sat_value_wdgt, "colorMapSaturation", 100.0)
        def spec_amount_slider_changed(self, val):
            self._write_scaled_pair_from_slider(self.spec_amount_slider, self.spec_amount_value_wdgt, "specular", 100.0)
            if self.spec_btn:
                self.spec_btn.blockSignals(True); self.spec_btn.setChecked(float(val) > 0.0); self.spec_btn.blockSignals(False)
        def spec_amount_value_changed(self, val):
            self._write_scaled_pair_from_value(self.spec_amount_slider, self.spec_amount_value_wdgt, "specular", 100.0)
            if self.spec_btn:
                self.spec_btn.blockSignals(True); self.spec_btn.setChecked(float(val) > 0.0); self.spec_btn.blockSignals(False)
        def diffuse_amount_slider_changed(self, val):
            self._write_scaled_pair_from_slider(self.diffuse_amount_slider, self.diffuse_amount_value_wdgt, "diffuse", 100.0)
            if self.diff_btn:
                self.diff_btn.blockSignals(True); self.diff_btn.setChecked(float(val) > 0.0); self.diff_btn.blockSignals(False)
        def diffuse_amount_value_changed(self, val):
            self._write_scaled_pair_from_value(self.diffuse_amount_slider, self.diffuse_amount_value_wdgt, "diffuse", 100.0)
            if self.diff_btn:
                self.diff_btn.blockSignals(True); self.diff_btn.setChecked(float(val) > 0.0); self.diff_btn.blockSignals(False)
        def int_near_dist_slider_changed(self, val):
            self._write_scaled_pair_from_slider(self.int_near_dist_slider, self.int_near_dist_value_wdgt, "intensityNearDist", 1.0)
        def int_near_dist_value_changed(self, val):
            self._write_scaled_pair_from_value(self.int_near_dist_slider, self.int_near_dist_value_wdgt, "intensityNearDist", 1.0)
        def cone_angle_slider_changed(self, val):
            self._write_scaled_pair_from_slider(self.cone_angle_slider, self.cone_angle_value_wdgt, "coneAngle", 1.0)
        def cone_angle_value_changed(self, val):
            self._write_scaled_pair_from_value(self.cone_angle_slider, self.cone_angle_value_wdgt, "coneAngle", 1.0)
        def cone_softness_slider_changed(self, val):
            self._write_scaled_pair_from_slider(self.cone_softness_slider, self.cone_softness_value_wdgt, "coneSoftness", 100.0)
        def cone_softness_value_changed(self, val):
            self._write_scaled_pair_from_value(self.cone_softness_slider, self.cone_softness_value_wdgt, "coneSoftness", 100.0)
        def normalize_button_pushed(self, state):
            self.normalize_btn.setText("ON" if state else "OFF")
            self.update_shader("areaNormalize", 1 if state else 0)
        def viz_refract_button_pushed(self, state):
            self.viz_refract_btn.setText("ON" if state else "OFF")
            self.update_shader("visibleInRefractionPath", 1 if state else 0)

        def setColor(self, qcolor):
            if qcolor != self._color:
                self._color = qcolor

            if self._color:
                self.color_btn.setStyleSheet("background-color: %s;" % qcolor.name())
            else:
                self.color_btn.setStyleSheet("")

            if self.light_shader:
                setattr(self.light_shader, self.color_param, (qcolor.redF(), qcolor.greenF(), qcolor.blueF()))
            self._update_intensity_color()
            self._update_exposure_color()

        def color(self):
            return self._color            

        def onColorPicker(self):
            if self.color_dlg is None:
                self.color_dlg = QtWidgets.QColorDialog(self)
                self.color_dlg.setOption(QtWidgets.QColorDialog.DontUseNativeDialog)
                self.color_dlg.currentColorChanged.connect(self.currentColorChanged)
                self.color_dlg.accepted.connect(self.color_dlg_accept)
                self.color_dlg.rejected.connect(self.color_dlg_rejected)

            self.color_dlg.setCurrentColor(self._color)
            self.color_dlg.open()        

        def color_dlg_accept(self):
            self.setColor(self.color_dlg.currentColor())

        def color_dlg_rejected(self):
            self.setColor(self._color)

        def currentColorChanged(self, qcolor):
            if self.light_shader:
                setattr(self.light_shader, self.color_param, (qcolor.redF(), qcolor.greenF(), qcolor.blueF()))

        def intensity_value_changed(self, val):
            val = self.intensity_value_wdgt.value()
            self.intensity_slider.blockSignals(True)
            self.intensity_slider.setValue(val)
            self.intensity_slider.blockSignals(False)
            self.update_shader("intensity", val)
            self._update_intensity_color()

        def intensity_slider_changed(self):
            val = self.intensity_slider.value()
            self.intensity_value_wdgt.blockSignals(True)
            self.intensity_value_wdgt.setValue(val)
            self.intensity_value_wdgt.blockSignals(False)
            self.update_shader("intensity", val)
            self._update_intensity_color()

        def exposure_value_changed(self, val):
            val = self.exposure_value_wdgt.value()
            self.exposure_slider.blockSignals(True)
            self.exposure_slider.setValue(val)
            self.exposure_slider.blockSignals(False)
            self.update_shader("exposure", val)
            self._update_exposure_color()

        def exposure_slider_changed(self):
            val = self.exposure_slider.value()
            self.exposure_value_wdgt.blockSignals(True)
            self.exposure_value_wdgt.setValue(val)
            self.exposure_value_wdgt.blockSignals(False)
            self.update_shader("exposure", val)
            self._update_exposure_color()            

        class _SliderDoubleClickFilter(QtCore.QObject):
            def __init__(self, slider, card):
                super().__init__(slider)
                self.slider = slider
                self.card = card

            def eventFilter(self, obj, event):
                if event.type() == QtCore.QEvent.MouseButtonDblClick:
                    prev = getattr(self.slider, '_prev_value', None)
                    if prev is not None:
                        self.slider.setValue(prev)
                    return True
                return False

        def _update_slider_color(self, slider, fraction):
            """Color a slider based on light color, brightened by fraction (0-1).
            Caps at a brighter version of the light color, not white."""
            c = self._color if hasattr(self, '_color') and self._color else QtGui.QColor(255, 255, 255)
            r, g, b = c.red(), c.green(), c.blue()
            cap = 0.7
            r = min(255, int(r + (255 - r) * fraction * cap))
            g = min(255, int(g + (255 - g) * fraction * cap))
            b = min(255, int(b + (255 - b) * fraction * cap))
            # Base light color (dark end of ramp)
            c = self._color if hasattr(self, '_color') and self._color else QtGui.QColor(255, 255, 255)
            br, bg, bb = c.red(), c.green(), c.blue()
            # Bright end (capped, not white)
            cap = 0.7
            er = min(255, int(br + (255 - br) * cap))
            eg = min(255, int(bg + (255 - bg) * cap))
            eb = min(255, int(bb + (255 - bb) * cap))

            slider.setStyleSheet(
                "QSlider::groove:horizontal { height:4px; border-radius:2px;"
                "  background: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
                "    stop:0 rgb(%d,%d,%d), stop:1 rgb(%d,%d,%d)); }"
                "QSlider::sub-page:horizontal { border-radius:2px;"
                "  background: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
                "    stop:0 rgb(%d,%d,%d), stop:1 rgb(%d,%d,%d)); }"
                "QSlider::add-page:horizontal { background:#0F1112; border-radius:2px; }"
                "QSlider::handle:horizontal { background: rgb(%d,%d,%d); width:12px; margin:-4px 0; border:none; border-radius:6px; }"
                % (br, bg, bb, er, eg, eb,
                   br, bg, bb, r, g, b,
                   r, g, b)
            )
            return r, g, b

        def _update_intensity_color(self):
            if not getattr(self, '_colored_sliders', getattr(self.parent, 'colored_sliders', False)):
                return
            slider = self.intensity_slider
            mn, mx = slider.minimum(), slider.maximum()
            val = slider.value()
            frac = (val - mn) / max(1, mx - mn)
            r, g, b = self._update_slider_color(slider, frac)
            self.intensity_value_wdgt.setStyleSheet(
                "color: rgb(%d,%d,%d);" % (r, g, b)
            )

        def _update_exposure_color(self):
            if not getattr(self, '_colored_sliders', getattr(self.parent, 'colored_sliders', False)):
                return
            slider = self.exposure_slider
            mn, mx = slider.minimum(), slider.maximum()
            val = slider.value()
            frac = (val - mn) / max(1, mx - mn)
            r, g, b = self._update_slider_color(slider, frac)
            self.exposure_value_wdgt.setStyleSheet(
                "color: rgb(%d,%d,%d);" % (r, g, b)
            )

        def _update_temperature_color(self, kelvin):
            if not getattr(self, '_colored_sliders', getattr(self.parent, 'colored_sliders', False)):
                return
            r, g, b = _kelvin_to_rgb(kelvin)
            self.temperature_value_wdgt.setStyleSheet(
                "color: rgb(%d, %d, %d);" % (r, g, b)
            )
            self.temperature_slider.setStyleSheet(
                "QSlider::sub-page:horizontal { background: rgb(%d, %d, %d); border-radius: 2px; }"
                "QSlider::handle:horizontal { background: rgb(%d, %d, %d); width:12px; margin:-4px 0; border:none; border-radius:6px; }"
                % (r, g, b, r, g, b)
            )

        def enable_temp_pushed(self, state):
            if state:
                self.light_shader.enableTemperature = True
                self.enable_temp_btn.setText("ON")
                self.temperature_slider.setEnabled(True)
                self.temperature_value_wdgt.setEnabled(True)
                self.temperature_slider.setVisible(True)
                self.temperature_value_wdgt.setVisible(True) 
                self.color_lbl.setVisible(False)
                self.color_btn.setVisible(False)
            else:
                self.light_shader.enableTemperature = False
                self.enable_temp_btn.setText("OFF")
                self.temperature_slider.setEnabled(False)
                self.temperature_value_wdgt.setEnabled(False)
                self.temperature_slider.setVisible(False)
                self.temperature_value_wdgt.setVisible(False)   
                self.color_lbl.setVisible(True)
                self.color_btn.setVisible(True)                 

        def temperature_value_changed(self, val):
            val = int(self.temperature_value_wdgt.value())
            self.temperature_slider.blockSignals(True)
            self.temperature_slider.setValue(val)
            self.temperature_slider.blockSignals(False)

            self.update_shader("temperature", val)
            self._update_temperature_color(val)

        def temperature_slider_changed(self, val):
            val = int(self.temperature_slider.value())
            self.temperature_value_wdgt.blockSignals(True)
            self.temperature_value_wdgt.setValue(val)
            self.temperature_value_wdgt.blockSignals(False)
            self.update_shader("temperature", val)
            self._update_temperature_color(val)

        def diff_button_pushed(self, state):
            if self.light_shader and hasattr(self.light_shader, "diffuse"):
                self.light_shader.diffuse = 1.0 if state else 0.0

        def spec_button_pushed(self, state):
            if self.light_shader and hasattr(self.light_shader, "specular"):
                self.light_shader.specular = 1.0 if state else 0.0

        def update_shader(self, param, val):
            if self.light_shader and hasattr(self.light_shader, param):
                setattr(self.light_shader, param, val)

        def mute_button_pushed(self, state):
            if self.ob:
                if state:
                    self.ob.renderman.mute = True
                else:
                    self.ob.renderman.mute = False
                self.ob.update_tag()
            
        def solo_button_pushed(self, state):
            if self.ob:
                if state:
                    # self.parent.update_solo(self.ob)
                    self.ob.renderman.solo = True
                else:
                    self.ob.renderman.solo = False
                #self.ob.update_tag()

        def _close_card(self):
            mixer = self.parent
            name = self.ob.name if self.ob else None
            if name and name in mixer.lightcard_wdgts:
                del mixer.lightcard_wdgts[name]
            if name and mixer.scene_lights_list:
                for row in range(mixer.scene_lights_list.count()):
                    item = mixer.scene_lights_list.item(row)
                    if item and (item.data(QtCore.Qt.ItemDataRole.UserRole) or item.text()) == name:
                        item.setSelected(False)
                        break
            if name and mixer.scene_rig_tree:
                for ri in range(mixer.scene_rig_tree.topLevelItemCount()):
                    rig = mixer.scene_rig_tree.topLevelItem(ri)
                    for ci in range(rig.childCount()):
                        child = rig.child(ci)
                        if (child.data(0, QtCore.Qt.ItemDataRole.UserRole) or child.text(0)) == name:
                            child.setSelected(False)
            self.setParent(None)
            self.deleteLater()

        def set_intensity_visiblity(self, is_enabled):
            self.intensity_slider.setVisible(is_enabled)
            self.intensity_value_wdgt.setVisible(is_enabled)
            self.intensity_lbl.setVisible(is_enabled)

        def set_color_visibility(self, is_enabled):
            self.color_btn.setVisible(is_enabled)

        def set_colored_sliders(self, is_enabled):
            self._colored_sliders = is_enabled
            if is_enabled:
                self._update_intensity_color()
                self._update_exposure_color()
                kelvin = self.temperature_slider.value() if self.temperature_slider else 6500
                self._update_temperature_color(kelvin)
            else:
                for slider in (self.intensity_slider, self.exposure_slider, self.temperature_slider):
                    if slider:
                        slider.setStyleSheet("")
                self.intensity_value_wdgt.setStyleSheet("")
                self.exposure_value_wdgt.setStyleSheet("")
                self.temperature_value_wdgt.setStyleSheet("")     

        def set_focus_dimmed(self, dimmed):
            # QGraphicsOpacityEffect fades the complete card without changing any
            # RenderMan/Blender values.  Remove it entirely at full brightness.
            if dimmed:
                if self._focus_opacity_effect is None:
                    self._focus_opacity_effect = QtWidgets.QGraphicsOpacityEffect(self)
                self._focus_opacity_effect.setOpacity(0.40)
                self.setGraphicsEffect(self._focus_opacity_effect)
            else:
                self.setGraphicsEffect(None)
                self._focus_opacity_effect = None

        def eventFilter(self, obj, event):
            if event.type() == QtCore.QEvent.Type.MouseButtonPress and event.button() == QtCore.Qt.LeftButton:
                if self.parent:
                    self.parent.focus_light_card(self)
                return False
            return super(LightMixerQtLightCard, self).eventFilter(obj, event)

        def mousePressEvent(self, e):
            if e.button() == QtCore.Qt.RightButton:
                self.setColor(self._default)
            elif e.button() == QtCore.Qt.LeftButton and self.parent:
                self.parent.focus_light_card(self)

            return super(LightMixerQtLightCard, self).mousePressEvent(e)  

        def save_preset(self, params):
            param = params.add()
            param.type = "float"
            param.name = "intensity"
            param.value_float = getattr(self.light_shader, "intensity") 

            param = params.add()
            param.type = "float"
            param.name = "exposure"
            param.value_float = getattr(self.light_shader, "exposure") 

            param = params.add()
            param.type = "color"
            param.name = self.color_param
            param.value_color = (self._color.redF(), self._color.greenF(), self._color.blueF())

            if hasattr(self.light_shader, "temperature"):
                param = params.add()
                param.type = "int"
                param.name = "enableTemperature"
                param.value_int = int(getattr(self.light_shader, "enableTemperature"))

                param = params.add()
                param.type = "float"
                param.name = "temperature"
                param.value_float = getattr(self.light_shader, "temperature")

            if hasattr(self.light_shader, "diffuse"):
                param = params.add()
                param.type = "float"
                param.name = "diffuse"
                param.value_float = getattr(self.light_shader, "diffuse")     

            if hasattr(self.light_shader, "specular"):
                param = params.add()
                param.type = "float"
                param.name = "specular"
                param.value_float = getattr(self.light_shader, "specular")      

            if hasattr(self.light_shader, "colorMapSaturation"):
                param = params.add()
                param.type = "float"
                param.name = "colorMapSaturation"
                param.value_float = getattr(self.light_shader, "colorMapSaturation") 

            if hasattr(self.light_shader, "intensityNearDist"):
                param = params.add()
                param.type = "float"
                param.name = "intensityNearDist"
                param.value_float = getattr(self.light_shader, "intensityNearDist")     

            if hasattr(self.light_shader, "coneAngle"):
                param = params.add()
                param.type = "float"
                param.name = "coneAngle"
                param.value_float = getattr(self.light_shader, "coneAngle")          

            if hasattr(self.light_shader, "coneSoftness"):
                param = params.add()
                param.type = "float"
                param.name = "coneSoftness"
                param.value_float = getattr(self.light_shader, "coneSoftness")     

            if hasattr(self.light_shader, "areaNormalize"):
                param = params.add()
                param.type = "int"
                param.name = "areaNormalize"
                param.value_int = int(getattr(self.light_shader, "areaNormalize"))   

            if hasattr(self.light_shader, "visibleInRefractionPath"):
                param = params.add()
                param.type = "int"
                param.name = "visibleInRefractionPath"
                param.value_int = int(getattr(self.light_shader, "visibleInRefractionPath"))
    class LightMixerQtWrapper(RmanQtWrapper):
        override_stylesheet = True

        def __init__(self) -> None:
            super(LightMixerQtWrapper, self).__init__()
            self.m_ui = QtCompat.loadUi(os.path.join(UI_FILE_DIR, "Light_Mixer.ui"), self)

            # Load the supplied LIGHT BOX header artwork directly from ui_files.
            header_label = self.m_ui.findChild(QtWidgets.QLabel, "lightBoxHeader")
            if header_label:
                header_path = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                    "rfb_icons", "RENDERMAN_LIGHT_BOX.png"
                )
                header_pixmap = QtGui.QPixmap(header_path)
                if not header_pixmap.isNull():
                    scaled = header_pixmap.scaled(
                        header_pixmap.width() // 2,
                        header_pixmap.height() // 2,
                        QtCore.Qt.KeepAspectRatio,
                        QtCore.Qt.SmoothTransformation,
                    )
                    header_label.setPixmap(scaled)
                    header_label.setScaledContents(False)
                    header_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)

            logo_label = self.m_ui.findChild(QtWidgets.QLabel, "renderManLogo")
            if logo_label:
                logo_path = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                    "rfb_icons", "RENDERMAN_for_Blender.png"
                )
                logo_pixmap = QtGui.QPixmap(logo_path)
                if not logo_pixmap.isNull():
                    logo_label.setPixmap(logo_pixmap)
                    logo_label.setScaledContents(False)
                else:
                    rfb_log().warning("Light Mixer logo could not be loaded: %s" % logo_path)
            else:
                rfb_log().warning("Light Mixer UI could not find QLabel 'renderManLogo'")

            with open(os.path.join(UI_FILE_DIR, "Light_Mixer.qss")) as f:
                self.setStyleSheet(f.read())

            # Disable autoDefault on all buttons so Enter in text fields
            # doesn't trigger random buttons in the dialog.
            for btn in self.m_ui.findChildren(QtWidgets.QPushButton):
                btn.setAutoDefault(False)
                btn.setDefault(False)

            self.light_nms = set()

            self.show_intensity = True
            self.show_color = True
            self.colored_sliders = False

            # get widgets
            self.lightcard_wdgts = dict()
            self._focused_light_card = None
            self._rig_expanded_states = {}
            self._current_rig_key = None
            self.card_dimming_enabled = True
            self.my_layout = self.m_ui.findChild(QtWidgets.QLayout, "lightsLayout")
            if self.my_layout is None:
                lights_container = self.m_ui.findChild(QtWidgets.QWidget, "lightsContainer")
                if lights_container is not None:
                    self.my_layout = lights_container.layout()
            if self.my_layout is None:
                raise RuntimeError("RenderMan Light Mixer: could not find lightsLayout in RenderMan_Light_Mixer.ui")
            self.my_layout.setContentsMargins(0, 0, 0, 0)
            self.my_layout.setSpacing(10)
            # Keep cards packed at the top-left of the mixer.  Without this,
            # QVBoxLayout can distribute spare height and the loaded .ui cards
            # can appear pushed toward the right.
            self.my_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignLeft)

            self.lights_scroll = self.m_ui.findChild(QtWidgets.QScrollArea, "lightsScrollArea")
            if self.lights_scroll is not None:
                self.lights_scroll.viewport().installEventFilter(self)
            self.add_all_btn = self.m_ui.findChild(QtWidgets.QPushButton, "addAllButton")
            self.add_select_btn = self.m_ui.findChild(QtWidgets.QPushButton, "addSelectedButton")
            self.refresh_btn = self.m_ui.findChild(QtWidgets.QPushButton, "refreshButton")
            self.collection_comboBox = self.m_ui.findChild(QtWidgets.QComboBox, "collectionCombo")
            self.collection_load_btn = self.m_ui.findChild(QtWidgets.QPushButton, "loadCollectionButton")
            self.collection_save_btn = self.m_ui.findChild(QtWidgets.QPushButton, "saveCollectionButton")
            self.collection_delete_btn = self.m_ui.findChild(QtWidgets.QPushButton, "deleteCollectionButton")

            # Scene-light hierarchy panel (all RenderMan lights currently in the scene)
            self.scene_lights_list = self.m_ui.findChild(QtWidgets.QListWidget, "sceneLightsList")
            self.scene_lights_filter = self.m_ui.findChild(QtWidgets.QLineEdit, "sceneLightsFilter")
            self.scene_lights_count = self.m_ui.findChild(QtWidgets.QLabel, "sceneLightsCount")
            if self.scene_lights_filter:
                self.scene_lights_filter.textChanged.connect(self.filter_scene_lights)
            _icon_size = QtCore.QSize(20, 20)
            if self.scene_lights_list:
                self.scene_lights_list.setIconSize(_icon_size)
                self.scene_lights_list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
                self.scene_lights_list.itemClicked.connect(self.scene_light_clicked)
                self.scene_lights_list.setDragEnabled(True)
                self.scene_lights_list.setDragDropMode(QtWidgets.QAbstractItemView.DragDrop)
                self.scene_lights_list.setAcceptDrops(True)
                self.scene_lights_list.viewport().installEventFilter(self._SceneLightsDropFilter(self))

            # Light Rig panel
            self.scene_rig_tree = self.m_ui.findChild(QtWidgets.QTreeWidget, "sceneRigTree")
            self.scene_rig_filter = self.m_ui.findChild(QtWidgets.QLineEdit, "sceneRigFilter")
            self.add_rig_btn = self.m_ui.findChild(QtWidgets.QPushButton, "addRigButton")
            self.delete_rig_btn = self.m_ui.findChild(QtWidgets.QPushButton, "deleteRigButton")
            self._rig_counter = 0

            if self.scene_rig_tree:
                self.scene_rig_tree.setHeaderHidden(True)
                self.scene_rig_tree.setColumnCount(1)
                self.scene_rig_tree.setIconSize(_icon_size)
                self.scene_rig_tree.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
                self.scene_rig_tree.setIndentation(14)
                self.scene_rig_tree.setAcceptDrops(True)
                self.scene_rig_tree.setDragEnabled(True)
                self.scene_rig_tree.setDragDropMode(QtWidgets.QAbstractItemView.DragDrop)
                self.scene_rig_tree.setDefaultDropAction(QtCore.Qt.CopyAction)
                self.scene_rig_tree.viewport().installEventFilter(self._RigDropFilter(self))
                self.scene_rig_tree.itemClicked.connect(self._rig_item_clicked)
                self.scene_rig_tree.itemDoubleClicked.connect(self._rig_item_double_clicked)

            if self.add_rig_btn:
                self.add_rig_btn.clicked.connect(self._add_rig)
            if self.delete_rig_btn:
                self.delete_rig_btn.clicked.connect(self._delete_rig)
            if self.scene_rig_filter:
                self.scene_rig_filter.textChanged.connect(self._filter_rigs)

            # connect signals
            if self.add_all_btn:
                self.add_all_btn.clicked.connect(self.add_all_lights)
            if self.add_select_btn:
                self.add_select_btn.clicked.connect(self.add_select_lights)
            if self.refresh_btn:
                self.refresh_btn.clicked.connect(self.refresh_lights)
            if self.collection_save_btn:
                self.collection_save_btn.clicked.connect(self.add_lights_to_collection)
            if self.collection_load_btn:
                self.collection_load_btn.clicked.connect(self.load_lights_from_collection)
            if self.collection_delete_btn:
                self.collection_delete_btn.clicked.connect(self.delete_collection)

            # Collapse toggles for rig and lights panels
            self._setup_panel_collapse()

            # Help button
            self.help_btn = self.m_ui.findChild(QtWidgets.QPushButton, "helpButton")
            if self.help_btn:
                help_icon_path = self._rfb_icon("rman_help.png")
                if os.path.exists(help_icon_path):
                    self.help_btn.setIcon(QtGui.QIcon(help_icon_path))
                    self.help_btn.setIconSize(QtCore.QSize(20, 20))
                self.help_btn.clicked.connect(self._toggle_help_overlay)
            self._help_overlay = None

            # menu
            menu_container = self.m_ui.findChild(QtWidgets.QWidget, "menuContainer")
            self.container_layout = super(LightMixerQtWrapper, self).addMenu(menu_container)

            # Default to always on top
            for action in self.window_menu.actions():
                if "Always on Top" in action.text():
                    action.setChecked(True)
                    self.setWindowFlag(QtCore.Qt.WindowType.WindowStaysOnTopHint, True)
                    self.show()
                    break

            self.add_view_menu()

            # update values
            if self.collection_comboBox:
                self.update_collections()
            self.populate_scene_lights()
            self._restore_rigs_from_blend()
            if self.refresh_btn: self.refresh_btn.setEnabled(False)

            self.add_handlers()

            # Restore saved state
            self._settings = QtCore.QSettings("Pixar", "RenderManLightMixer")
            geo = self._settings.value("geometry")
            if geo:
                self.restoreGeometry(geo)
            self._restore_card_state()

        def closeEvent(self, event):
            if hasattr(self, '_settings'):
                self._settings.setValue("geometry", self.saveGeometry())
                self._save_card_state()
            self.remove_handlers()
            super(LightMixerQtWrapper, self).closeEvent(event)

        def _save_card_state(self):
            card_names = []
            expanded = []
            for name, wdgt in self.lightcard_wdgts.items():
                card_names.append(name)
                if wdgt.advanced_toggle_btn and wdgt.advanced_toggle_btn.isChecked():
                    expanded.append(name)
            self._settings.setValue("open_cards", card_names)
            self._settings.setValue("expanded_cards", expanded)

        def _restore_card_state(self):
            card_names = self._settings.value("open_cards") or []
            expanded = self._settings.value("expanded_cards") or []
            if not card_names:
                return
            if isinstance(card_names, str):
                card_names = [card_names]
            for name in card_names:
                ob = bpy.context.view_layer.objects.get(name)
                if ob:
                    self.add_light(ob)
            for name in expanded:
                wdgt = self.lightcard_wdgts.get(name)
                if wdgt and wdgt.advanced_toggle_btn:
                    wdgt.advanced_toggle_btn.setChecked(True)            

        def add_handlers(self):       
            if self.depsgraph_update_post not in bpy.app.handlers.depsgraph_update_post:
                bpy.app.handlers.depsgraph_update_post.append(self.depsgraph_update_post)            

        def remove_handlers(self):
            if self.depsgraph_update_post in bpy.app.handlers.depsgraph_update_post:
                bpy.app.handlers.depsgraph_update_post.remove(self.depsgraph_update_post)             

        def depsgraph_update_post(self, bl_scene, depsgraph):
            for dps_update in reversed(depsgraph.updates):
                if isinstance(dps_update.id, bpy.types.Collection):
                    self.update_scene_lights()
                elif isinstance(dps_update.id, bpy.types.Object):
                    ob = dps_update.id
                    if ob.type == "LIGHT" or shadergraph_utils.is_mesh_light(ob):
                        # check if obj has been renamed
                        if ob.name not in self.light_nms:
                            self.update_scene_lights()

        _excluded_light_types = {"PxrAovLight", "PxrBarnLightFilter", "PxrBlockerLightFilter",
                                   "PxrCheatShadowLightFilter", "PxrCookieLightFilter",
                                   "PxrGoboLightFilter", "PxrIntMultLightFilter",
                                   "PxrRampLightFilter", "PxrRodLightFilter"}

        def add_light_to_scene_list_wdgt(self, ob):
            try:
                light_shader = shadergraph_utils.get_light_node(ob)
            except Exception:
                light_shader = None
            if light_shader is None:
                return False
            if getattr(light_shader, "bl_label", "") in self._excluded_light_types:
                return False            
            item = QtWidgets.QListWidgetItem(ob.name)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, ob.name)
            item.setData(QtCore.Qt.ItemDataRole.UserRole + 1, light_shader.bl_label if light_shader else "")
            icon_path = _qt_light_icon_path(light_shader.bl_label)
            if icon_path and os.path.exists(icon_path):
                item.setIcon(QtGui.QIcon(icon_path))
            self.scene_lights_list.addItem(item)
            return True
        
        def _lights_in_rigs(self):
            """Return a set of light names currently assigned to any rig (recursive)."""
            names = set()
            if self.scene_rig_tree:
                for ri in range(self.scene_rig_tree.topLevelItemCount()):
                    names.update(self._collect_descendant_lights(
                        self.scene_rig_tree.topLevelItem(ri)
                    ))
            return names

        def update_scene_lights(self):
            try:
                self._update_scene_lights_impl()
            except ReferenceError:
                pass

        def _update_scene_lights_impl(self):
            # Build a set of all current scene light names
            scene_light_names = set()
            for ob in bpy.context.scene.objects:
                try:
                    if ob.type == 'LIGHT' or shadergraph_utils.is_mesh_light(ob):
                        scene_light_names.add(ob.name)
                except ReferenceError:
                    continue

            # Detect renamed lights in the card deck
            for old_name in list(self.lightcard_wdgts.keys()):
                if old_name not in scene_light_names:
                    wdgt = self.lightcard_wdgts[old_name]
                    try:
                        ob_valid = wdgt.ob and wdgt.ob.name != old_name and wdgt.ob.name in scene_light_names
                    except ReferenceError:
                        ob_valid = False
                    if ob_valid:
                        new_name = wdgt.ob.name
                        self.lightcard_wdgts[new_name] = self.lightcard_wdgts.pop(old_name)
                        wdgt.light_name = new_name
                        if wdgt.light_name_lbl:
                            wdgt.light_name_lbl.setText(new_name)

            # Detect renamed lights in the scene list
            for index in range(self.scene_lights_list.count()):
                item = self.scene_lights_list.item(index)
                old_name = item.data(QtCore.Qt.ItemDataRole.UserRole) or item.text()
                if old_name not in scene_light_names:
                    ob = next((o for o in bpy.context.scene.objects
                               if (o.type == 'LIGHT' or shadergraph_utils.is_mesh_light(o))
                               and o.name not in self.light_nms
                               and o.name in scene_light_names), None)
                    if ob:
                        item.setText(ob.name)
                        item.setData(QtCore.Qt.ItemDataRole.UserRole, ob.name)
                        self.light_nms.discard(old_name)
                        self.light_nms.add(ob.name)

            # Detect renamed lights in rigs
            if self.scene_rig_tree:
                changed = False
                for ri in range(self.scene_rig_tree.topLevelItemCount()):
                    rig = self.scene_rig_tree.topLevelItem(ri)
                    for ci in range(rig.childCount()):
                        child = rig.child(ci)
                        old_name = child.data(0, QtCore.Qt.ItemDataRole.UserRole) or child.text(0)
                        if old_name not in scene_light_names:
                            ob = next((o for o in bpy.context.scene.objects
                                       if (o.type == 'LIGHT' or shadergraph_utils.is_mesh_light(o))
                                       and (o.name not in scene_light_names or o.name == old_name)), None)
                            if ob and ob.name != old_name and ob.name in scene_light_names:
                                child.setText(0, ob.name)
                                child.setData(0, QtCore.Qt.ItemDataRole.UserRole, ob.name)
                                changed = True
                if changed:
                    self._save_rigs_to_blend()

            rig_lights = self._lights_in_rigs()

            # Add new lights
            for ob in bpy.context.scene.objects:
                if ob.type != 'LIGHT':
                    if not shadergraph_utils.is_mesh_light(ob):
                        continue
                if ob.name not in self.light_nms and ob.name not in rig_lights:
                    if self.add_light_to_scene_list_wdgt(ob):
                        self.light_nms.add(ob.name)

            # Remove truly deleted lights from scene list
            for index in range(self.scene_lights_list.count()-1, -1, -1):
                item = self.scene_lights_list.item(index)
                ob_name = item.data(QtCore.Qt.ItemDataRole.UserRole) or item.text()
                if ob_name not in scene_light_names:
                    self.scene_lights_list.takeItem(index)
                    self.light_nms.discard(ob_name)

            # Remove truly deleted lights from rigs (skip sub-rigs)
            if self.scene_rig_tree:
                changed = False
                def remove_deleted_from_rig(rig_item):
                    nonlocal changed
                    for ci in range(rig_item.childCount()-1, -1, -1):
                        child = rig_item.child(ci)
                        if self._is_rig_item(child):
                            remove_deleted_from_rig(child)
                            continue
                        name = child.data(0, QtCore.Qt.ItemDataRole.UserRole) or child.text(0)
                        if name not in scene_light_names:
                            rig_item.removeChild(child)
                            changed = True
                for ri in range(self.scene_rig_tree.topLevelItemCount()):
                    remove_deleted_from_rig(self.scene_rig_tree.topLevelItem(ri))
                if changed:
                    self._save_rigs_to_blend()

            # Remove truly deleted lights from the card deck
            for name in list(self.lightcard_wdgts.keys()):
                if name not in scene_light_names:
                    wdgt = self.lightcard_wdgts.pop(name)
                    wdgt.setParent(None)
                    wdgt.deleteLater()

            self._update_scene_lights_count()

        def populate_scene_lights(self):
            """Populate the left panel with every RenderMan light in the current view layer."""
            if not self.scene_lights_list:
                return
            self.scene_lights_list.clear()
            self.light_nms.clear()
            count = 0
            # Discover actual Blender LIGHT objects that have a RenderMan light shader.
            # This avoids depending on renderman_light_role / scene utility filtering.
            for ob in bpy.context.scene.objects:
                if ob.type != 'LIGHT':
                    if not shadergraph_utils.is_mesh_light(ob):
                        continue
                if self.add_light_to_scene_list_wdgt(ob):
                    self.light_nms.add(ob.name)
                    count += 1
            if self.scene_lights_count:
                self.scene_lights_count.setText("%d RenderMan light%s" % (count, "" if count == 1 else "s"))
            try:
                raw_light_count = sum(1 for ob in bpy.context.scene.objects if ob.type == 'LIGHT')
                print("[RenderMan Light Mixer] Scene LIGHT objects: %d, RenderMan shader lights: %d" % (raw_light_count, count))
            except Exception:
                pass
            self.filter_scene_lights(self.scene_lights_filter.text() if self.scene_lights_filter else "")

        def filter_scene_lights(self, text):
            if not self.scene_lights_list:
                return
            needle = text.strip().lower()
            for i in range(self.scene_lights_list.count()):
                item = self.scene_lights_list.item(i)
                name = item.text().lower()
                light_type = (item.data(QtCore.Qt.ItemDataRole.UserRole + 1) or "").lower()
                # Strip "pxr" prefix for convenience — "dome" matches "PxrDomeLight"
                light_type_short = light_type.replace("pxr", "").replace("light", "")
                visible = (needle in name
                           or needle in light_type
                           or needle in light_type_short)
                item.setHidden(not visible)

        def scene_light_clicked(self, item):
            """Single-click shows just this light. Ctrl/Shift+click adds to deck."""
            modifiers = QtWidgets.QApplication.keyboardModifiers()
            multi = bool(modifiers & (QtCore.Qt.ShiftModifier | QtCore.Qt.ControlModifier))
            if not multi:
                self._save_expanded_state()
                self.refresh_lights()
                self._current_rig_key = "__scene__"
            for sel_item in self.scene_lights_list.selectedItems():
                name = sel_item.data(QtCore.Qt.ItemDataRole.UserRole) or sel_item.text()
                ob = bpy.context.view_layer.objects.get(name)
                if ob and ob.name not in self.lightcard_wdgts:
                    self.add_light(ob)
            self._restore_expanded_state(self._current_rig_key)
            if self.scene_lights_list.selectedItems():
                if self.refresh_btn: self.refresh_btn.setEnabled(True)

        def add_view_menu(self):

            # presets menu
            self.presets_menu = QtWidgets.QMenu("&Presets")
            self.menu_bar.insertMenu(self.window_menu.menuAction(), self.presets_menu)

            load_preset_action = QtGui.QAction("&Load Preset...", self)
            load_preset_action.triggered.connect(self._load_preset)
            self.presets_menu.addAction(load_preset_action)

            save_preset_action = QtGui.QAction("&Save Preset...", self)
            save_preset_action.triggered.connect(self._save_preset)
            self.presets_menu.addAction(save_preset_action)

            self.presets_menu.addSeparator()

            delete_preset_action = QtGui.QAction("&Delete Preset...", self)
            delete_preset_action.triggered.connect(self._delete_preset)
            self.presets_menu.addAction(delete_preset_action)

            # view menu
            self.view_menu = QtWidgets.QMenu("&View")
            self.menu_bar.insertMenu(self.window_menu.menuAction(), self.view_menu)

            self.show_intensity_action = QtGui.QAction("Show &Intensity", self)
            self.show_intensity_action.setCheckable(True)
            self.show_intensity_action.setChecked(True)
            self.show_intensity_action.triggered.connect(self.view_menu_action_toggled)
            self.view_menu.addAction(self.show_intensity_action) 

            self.show_color_action = QtGui.QAction("Show &Color", self)
            self.show_color_action.setCheckable(True)
            self.show_color_action.setChecked(True)
            self.show_color_action.triggered.connect(self.view_menu_action_toggled)
            self.view_menu.addAction(self.show_color_action)

            self.colored_sliders_action = QtGui.QAction("Colored &Sliders", self)
            self.colored_sliders_action.setCheckable(True)
            self.colored_sliders_action.setChecked(False)
            self.colored_sliders_action.triggered.connect(self.view_menu_action_toggled)
            self.view_menu.addAction(self.colored_sliders_action)

            self.view_menu.addSeparator()
            self.card_dimming_action = QtGui.QAction("Enable Card &Dimming", self)
            self.card_dimming_action.setCheckable(True)
            self.card_dimming_action.setChecked(True)
            self.card_dimming_action.triggered.connect(self.view_menu_action_toggled)
            self.view_menu.addAction(self.card_dimming_action)

        def view_menu_action_toggled(self):

            sender = self.sender()
            is_enabled = sender.isChecked()
            if sender == self.show_intensity_action:
                self.show_intensity = is_enabled 
            elif sender == self.show_color_action:
                self.show_color = is_enabled
            elif sender == self.colored_sliders_action:
                self.colored_sliders = is_enabled
                for wdgt in self.lightcard_wdgts.values():
                    wdgt.set_colored_sliders(is_enabled)
                return
            elif sender == self.card_dimming_action:
                self.card_dimming_enabled = is_enabled
                if not is_enabled:
                    self._focused_light_card = None
                    for wdgt in self.lightcard_wdgts.values():
                        wdgt.set_focus_dimmed(False)
                return

            for nm, wdgt in self.lightcard_wdgts.items():
                if sender == self.show_intensity_action:
                    wdgt.set_intensity_visiblity(is_enabled)
                elif sender == self.show_color_action:
                    wdgt.set_color_visibility(is_enabled)

        def _sync_card_widths(self):
            """Make every light card fill the mixer viewport from the LEFT edge."""
            if getattr(self, "lights_scroll", None) is None:
                return
            width = max(0, self.lights_scroll.viewport().width() - 2)
            if width <= 0:
                return
            for card in self.lightcard_wdgts.values():
                card.setMinimumWidth(width)
                card.setMaximumWidth(width)
                if getattr(card, "m_ui", None) is not None and card.m_ui is not card:
                    card.m_ui.setMinimumWidth(width)
                    card.m_ui.setMaximumWidth(width)

        def eventFilter(self, obj, event):
            if (getattr(self, "lights_scroll", None) is not None
                    and obj is self.lights_scroll.viewport()
                    and event.type() == QtCore.QEvent.Type.Resize):
                QtCore.QTimer.singleShot(0, self._sync_card_widths)
            return super(LightMixerQtWrapper, self).eventFilter(obj, event)

        def focus_light_card(self, card):
            # Card clicks always keep Blender selection in sync.  The View menu
            # option controls only the visual dimming/focus treatment.
            if not self.card_dimming_enabled:
                try:
                    bpy.ops.object.select_all(action='DESELECT')
                    card.ob.select_set(True)
                    bpy.context.view_layer.objects.active = card.ob
                except Exception:
                    pass
                return

            # Clicking the focused card again restores the full deck.
            if self._focused_light_card is card:
                self._focused_light_card = None
                for _card in self.lightcard_wdgts.values():
                    _card.set_focus_dimmed(False)
                return

            self._focused_light_card = card
            for _card in self.lightcard_wdgts.values():
                _card.set_focus_dimmed(_card is not card)

            # Keep Blender selection in sync with the focused light.
            try:
                bpy.ops.object.select_all(action='DESELECT')
                card.ob.select_set(True)
                bpy.context.view_layer.objects.active = card.ob
            except Exception:
                pass

        def add_light(self, ob):
            if ob.name in self.lightcard_wdgts:
                light_card = self.lightcard_wdgts[ob.name]
                light_card.update_values()
            else:
                light_card = LightMixerQtLightCard(parent=self, ob=ob)
                self.lightcard_wdgts[ob.name] = light_card
                self.my_layout.addWidget(light_card, 0, QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignLeft)
                self._sync_card_widths()

            return light_card

        def add_all_lights(self):
            context = bpy.context
            self.populate_scene_lights()

            for ob in context.scene.objects:
                if ob.type != 'LIGHT':
                    continue
                try:
                    light_shader = shadergraph_utils.get_light_node(ob)
                except Exception:
                    light_shader = None
                if light_shader is None:
                    continue
                self.add_light(ob)

            if self.lightcard_wdgts:
                if self.refresh_btn: self.refresh_btn.setEnabled(True)

        def add_select_lights(self):
            context = bpy.context
            self.populate_scene_lights()
            obs = getattr(context, 'selected_objects', None)
            if obs is None:
                obs = context.view_layer.objects.selected              
            for ob in obs:
                if ob.type != 'LIGHT':
                    continue
                try:
                    light_shader = shadergraph_utils.get_light_node(ob)
                except Exception:
                    light_shader = None
                if light_shader is None:
                    continue
                self.add_light(ob)

            if self.lightcard_wdgts:
                if self.refresh_btn: self.refresh_btn.setEnabled(True)                    

        def clear_layout(self, layout):
            while layout.count():
                item = layout.takeAt(0)
                widget = item.widget()
            
                if widget is not None:
                    widget.deleteLater()  
                elif item.layout() is not None:
                    # Recursively clear sub-layouts
                    self.clear_layout(item.layout())            

        def refresh_lights(self):
            self.clear_layout(self.my_layout)                 
            for nm, wdget in self.lightcard_wdgts.items():
                del wdget
            self.lightcard_wdgts.clear()
            if self.refresh_btn: self.refresh_btn.setEnabled(False)

        def add_lights_to_collection(self):
            context = bpy.context
            scene = context.scene
            rm = scene.renderman    
            if not self.lightcard_wdgts:
                return
            
            grp_name = ""
            
            while grp_name == "":
                grp_name, ok = QtWidgets.QInputDialog.getText(self, "Collection Name", "Enter a name:")
                if ok is False:
                    return
                if grp_name == "":
                    QtWidgets.QMessageBox.critical(self, "Error", "Must enter a name")
                elif grp_name != "":
                    found = False
                    for grp in rm.light_mixer_groups:
                        if grp.name == grp_name:
                            found = True
                            continue
                    if found:
                        QtWidgets.QMessageBox.critical(self, "Error", "Name already exists")
                        grp_name = ""

            grp = rm.light_mixer_groups.add()
            grp.name = grp_name #'mixerGroup_%d' % len(rm.light_mixer_groups)
            rm.light_mixer_groups_index = len(rm.light_mixer_groups)-1
            for nm, wdgt in self.lightcard_wdgts.items():
                do_add = True
                for member in grp.members:
                    if member.light_ob == wdgt.ob:
                        do_add = False
                        break
                if do_add:
                    ob_in_group = grp.members.add()
                    ob_in_group.name = wdgt.ob.name
                    ob_in_group.light_ob = wdgt.ob  
            
            self.collection_comboBox.addItem(grp.name)

        def load_lights_from_collection(self):
            context = bpy.context
            scene = context.scene
            rm = scene.renderman   
            current_text = self.collection_comboBox.currentText()
            for grp in rm.light_mixer_groups:
                if grp.name == current_text:
                    self.refresh_lights()
                    for member in grp.members:
                        self.add_light(member.light_ob)          

        def delete_collection(self):
            context = bpy.context
            scene = context.scene
            rm = scene.renderman   
            current_text = self.collection_comboBox.currentText()
            current_index = self.collection_comboBox.currentIndex()
            idx = -1
            for i, grp in enumerate(rm.light_mixer_groups):
                if grp.name == current_text:
                    idx = i
                    break

            if idx > -1:
                rm.light_mixer_groups.remove(idx)
                self.refresh_lights()
                self.collection_comboBox.removeItem(current_index)

        def update_collections(self):
            context = bpy.context
            scene = context.scene
            rm = scene.renderman 

            for grp in rm.light_mixer_groups:
                self.collection_comboBox.addItem(grp.name)

        def update_solo(self, ob):
            for nm, wdgt in self.lightcard_wdgts.items():
                if nm != ob.name:
                    wdgt.solo_btn.setChecked(False)

        # --- Light Rig panel methods ---

        class _RenameKeyFilter(QtCore.QObject):
            """This filter is needed to intercept the Enter/Return key
            so that when renaming light rigs, the rigs panel doesn't collapse
            """
            def __init__(self, line_edit, callback):
                super().__init__(line_edit)
                self._callback = callback

            def eventFilter(self, obj, event):                                                                                                                                                                                                                                                                                  
                if (event.type() == QtCore.QEvent.KeyPress
                        and event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter)):                                                                                                                                                                                                                                        
                    self._callback()                                                                                                                                                                                                                                                                                            
                    return True  # eat the event                                                                                                                                                                                                                                                                                
                return False          

        class _RigDropFilter(QtCore.QObject):
            """Event filter that intercepts drops on the rig tree
            from the scene lights list."""

            def __init__(self, mixer):
                super().__init__(mixer)
                self.mixer = mixer
                self._hover_item = None

            def eventFilter(self, obj, event):
                if event.type() == QtCore.QEvent.Drop:
                    self._clear_hover()
                    self._handle_drop(event)
                    event.setDropAction(QtCore.Qt.IgnoreAction)
                    event.accept()
                    return True
                if event.type() == QtCore.QEvent.DragEnter:
                    event.acceptProposedAction()
                    return True
                if event.type() == QtCore.QEvent.DragMove:
                    self._update_hover(event)
                    event.acceptProposedAction()
                    return True
                if event.type() == QtCore.QEvent.DragLeave:                                                                                                                                                                                                                                                                     
                    self._clear_hover()                                                                                                                                                                                                                                                                                         
                    return False                   
                return False
            
            def _update_hover(self, event):                                                                                                                                                                                                                                                                                     
                tree = self.mixer.scene_rig_tree                                                                                       
                pos = event.position().toPoint() if hasattr(event, 'position') else event.pos()                                                                                                                                                                                                                                 
                item = tree.itemAt(pos)                                                                                                                                                                                                                                                                                         
                                                                                                                                                                                                                                                                                                                                
                if item is self._hover_item:                                                                                                                                                                                                                                                                                    
                    return                                                                                                                                                                                                                                                                                                      
                                                                                                                                                                                                                                                                                                                                
                self._clear_hover()                                                                                                                                                                                                                                                                                             
                                                                                                                                                                                                                                                                                                                                
                if item and self.mixer._is_rig_item(item):                                                                                                                                                                                                                                                                      
                    self._hover_item = item                                                                                            
                    # item.setBackground(0, QtGui.QBrush(QtGui.QColor("#0099FF")))                                                                                                                                                                                                                                                
                    # Also tint the label if using a custom widget                                                                                                                                                                                                                                                              
                    w = tree.itemWidget(item, 0)                                                                                                                                                                                                                                                                                
                    if w and hasattr(w, '_name_label'):                                                                                                                                                                                                                                                                         
                        w._name_label.setStyleSheet(                                                                                                                                                                                                                                                                            
                            "color:#FFFFFF; font-family:Arial; font-size:11px; "                                                                                                                                                                                                                                                
                            "background:#0099FF; border:none;"                                                                                                                                                                                                                                                              
                        )                                                                                                                                                                                                                                                                                                       
                                                                                                                                                                                                                                                                                                                                
            def _clear_hover(self):                                                                                                                                                                                                                                                                                             
                if self._hover_item is None:                                                                                                                                                                                                                                                                                    
                    return                                                                                                                                                                                                                                                                                                      
                self._hover_item.setBackground(0, QtGui.QBrush())                                                                      
                w = self.mixer.scene_rig_tree.itemWidget(self._hover_item, 0)                                                                                                                                                                                                                                                   
                if w and hasattr(w, '_name_label'):                                                                                                                                                                                                                                                                             
                    w._name_label.setStyleSheet(                                                                                                                                                                                                                                                                                
                        "color:#BFC3C6; font-family:Arial; font-size:11px; "                                                                                                                                                                                                                                                    
                        "background:transparent; border:none;"                                                                                                                                                                                                                                                                  
                    )                                                                                                                                                                                                                                                                                                           
                self._hover_item = None              

            def _handle_drop(self, event):
                mixer = self.mixer
                tree = mixer.scene_rig_tree
                lights_list = mixer.scene_lights_list
                if not tree:
                    return

                pos = event.position().toPoint() if hasattr(event, 'position') else event.pos()
                target_item = tree.itemAt(pos)

                # Find the drop target and position
                drop_indicator = tree.dropIndicatorPosition()

                # Internal tree drag: reorder or move
                tree_selected = tree.selectedItems()
                internal_items = [i for i in tree_selected if i.parent() is not None or
                                  mixer._is_rig_item(i)]
                if internal_items and target_item:
                    for item in internal_items:
                        if item is target_item:
                            continue
                        is_rig = mixer._is_rig_item(item)
                        saved_name = mixer._get_rig_name(item) if is_rig else None

                        if is_rig and mixer._is_ancestor_of(item, target_item):
                            continue

                        old_parent = item.parent()
                        old_idx = old_parent.indexOfChild(item) if old_parent else tree.indexOfTopLevelItem(item)

                        # Remove from current position
                        if old_parent:
                            old_parent.removeChild(item)
                        elif is_rig:
                            if old_idx >= 0:
                                tree.takeTopLevelItem(old_idx)

                        target_is_rig = mixer._is_rig_item(target_item)
                        target_parent = target_item.parent()
                        same_parent = (old_parent is target_parent) or (old_parent is None and target_parent is None)

                        if same_parent and not target_is_rig:
                            # Reorder within same parent — insert at target's position
                            target_idx = target_parent.indexOfChild(target_item) if target_parent else tree.indexOfTopLevelItem(target_item)
                            if target_parent:
                                target_parent.insertChild(target_idx, item)
                            else:
                                tree.insertTopLevelItem(target_idx, item)
                        elif same_parent and target_is_rig:
                            # Same parent, target is a rig sibling
                            # If dragged item was below target, insert above target
                            # If dragged item was above target, insert below target
                            target_idx = target_parent.indexOfChild(target_item) if target_parent else tree.indexOfTopLevelItem(target_item)
                            if old_idx > target_idx:
                                insert_idx = target_idx
                            else:
                                insert_idx = target_idx + 1
                            if target_parent:
                                target_parent.insertChild(insert_idx, item)
                            else:
                                tree.insertTopLevelItem(insert_idx, item)
                        elif target_is_rig:
                            # Different parent, dropping on a rig — insert inside
                            if is_rig:
                                target_item.addChild(item)
                            else:
                                mixer._insert_light_in_rig(target_item, item)
                            target_item.setExpanded(True)
                        else:
                            # Different parent, dropping on a light — insert as sibling
                            if target_parent:
                                target_idx = target_parent.indexOfChild(target_item) + 1
                                target_parent.insertChild(target_idx, item)
                            else:
                                target_idx = tree.indexOfTopLevelItem(target_item) + 1
                                tree.insertTopLevelItem(target_idx, item)

                        # Re-attach widget for rig items (Qt destroys it on remove)
                        if is_rig and saved_name:
                            mixer._attach_rig_buttons(item)
                            item.setText(0, '')
                            w = tree.itemWidget(item, 0)
                            if w and hasattr(w, '_name_label'):
                                w._name_label.setText(saved_name)

                    mixer._save_rigs_to_blend()
                    # return

                # Find the nearest rig item for external drops
                rig_item = None
                if target_item:
                    if mixer._is_rig_item(target_item):
                        rig_item = target_item
                    else:
                        parent = target_item.parent()
                        while parent:
                            if mixer._is_rig_item(parent):
                                rig_item = parent
                                break
                            parent = parent.parent()

                if rig_item is None:
                    return

                # Second: external drag from scene lights list
                if not lights_list:
                    return
                selected_items = lights_list.selectedItems()
                for list_item in selected_items:
                    light_name = list_item.data(QtCore.Qt.ItemDataRole.UserRole)
                    if not light_name:
                        light_name = list_item.text()

                    # Check not already in this rig
                    already_in = False
                    for ci in range(rig_item.childCount()):
                        if rig_item.child(ci).text(0) == light_name:
                            already_in = True
                            break
                    if already_in:
                        continue

                    child = QtWidgets.QTreeWidgetItem([light_name])
                    child.setData(0, QtCore.Qt.ItemDataRole.UserRole, light_name)
                    child.setFlags(
                        child.flags() & ~QtCore.Qt.ItemFlag.ItemIsDropEnabled
                    )

                    # Copy the icon from the list item
                    icon = list_item.icon()
                    if not icon.isNull():
                        child.setIcon(0, icon)

                    mixer._insert_light_in_rig(rig_item, child)
                    rig_item.setExpanded(True)

                    # Remove from scene lights list
                    row = lights_list.row(list_item)
                    lights_list.takeItem(row)
                    mixer.light_nms.discard(light_name)

                mixer._update_scene_lights_count()
                mixer._save_rigs_to_blend()

        class _SceneLightsDropFilter(QtCore.QObject):
            """Intercepts drops on the scene lights list from the rig tree,
            returning lights back to the scene list."""

            def __init__(self, mixer):
                super().__init__(mixer)
                self.mixer = mixer

            def eventFilter(self, obj, event):
                if event.type() == QtCore.QEvent.Drop:
                    self._handle_drop(event)
                    event.setDropAction(QtCore.Qt.IgnoreAction)
                    event.accept()
                    return True
                if event.type() == QtCore.QEvent.DragEnter:
                    event.acceptProposedAction()
                    return True
                if event.type() == QtCore.QEvent.DragMove:
                    event.acceptProposedAction()
                    return True
                return False

            def _handle_drop(self, event):
                mixer = self.mixer
                tree = mixer.scene_rig_tree
                if not tree:
                    return

                selected_items = tree.selectedItems()
                for item in selected_items:
                    if item.parent() is None:
                        continue
                    light_name = item.data(0, QtCore.Qt.ItemDataRole.UserRole) or item.text(0)
                    parent = item.parent()
                    parent.removeChild(item)
                    mixer._return_light_to_scene_list(light_name)

                mixer._save_rigs_to_blend()

        def _update_scene_lights_count(self):
            if self.scene_lights_count:
                count = self.scene_lights_list.count() if self.scene_lights_list else 0
                self.scene_lights_count.setText("%d RenderMan lights" % count)

        _RIG_ROLE = QtCore.Qt.ItemDataRole.UserRole + 10

        def _is_rig_item(self, item):
            return bool(item.data(0, self._RIG_ROLE))

        def _mark_as_rig(self, item):
            item.setData(0, self._RIG_ROLE, True)

        def _collect_descendant_lights(self, item):
            lights = []
            for ci in range(item.childCount()):
                child = item.child(ci)
                if self._is_rig_item(child):
                    lights.extend(self._collect_descendant_lights(child))
                else:
                    name = child.data(0, QtCore.Qt.ItemDataRole.UserRole) or child.text(0)
                    lights.append(name)
            return lights

        def _set_mute_solo_recursive(self, item, attr, value):
            for ci in range(item.childCount()):
                child = item.child(ci)
                if self._is_rig_item(child):
                    self._set_mute_solo_recursive(child, attr, value)
                else:
                    name = child.data(0, QtCore.Qt.ItemDataRole.UserRole) or child.text(0)
                    ob = bpy.context.scene.objects.get(name)
                    if ob and hasattr(ob, 'renderman'):
                        setattr(ob.renderman, attr, value)
                        ob.update_tag()
                        
            # refresh light cards
            rig_key = "rig:" + self._get_rig_name(item)
            light_names = self._collect_descendant_lights(item)
            if light_names:
                self._save_expanded_state()
                self.refresh_lights()
                for light_name in light_names:
                    ob = bpy.context.view_layer.objects.get(light_name)
                    if ob:
                        self.add_light(ob)
                self._restore_expanded_state(rig_key)
                if self.refresh_btn: self.refresh_btn.setEnabled(True)

        def _collect_all_descendant_lights_and_remove(self, item):
            lights = []
            for ci in range(item.childCount() - 1, -1, -1):
                child = item.child(ci)
                if self._is_rig_item(child):
                    lights.extend(self._collect_all_descendant_lights_and_remove(child))
                    item.removeChild(child)
                else:
                    name = child.data(0, QtCore.Qt.ItemDataRole.UserRole) or child.text(0)
                    lights.append(name)
            return lights

        def _is_ancestor_of(self, potential_ancestor, item):
            parent = item.parent()
            while parent:
                if parent is potential_ancestor:
                    return True
                parent = parent.parent()
            return False

        def _insert_light_in_rig(self, rig_item, light_item):
            """Insert a light child before the first sub-rig, so lights
            always appear above sub-rigs in the hierarchy."""
            insert_idx = rig_item.childCount()
            for ci in range(rig_item.childCount()):
                if self._is_rig_item(rig_item.child(ci)):
                    insert_idx = ci
                    break
            rig_item.insertChild(insert_idx, light_item)

        def _get_rig_name(self, item):
            w = self.scene_rig_tree.itemWidget(item, 0)
            if w and hasattr(w, '_name_label'):
                return w._name_label.text()
            return item.text(0)

        def _rfb_icon(self, name):
            return os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                "rfb_icons", name
            )

        def _attach_rig_buttons(self, item):
            tree = self.scene_rig_tree
            w = QtWidgets.QWidget()
            w.setStyleSheet("background:transparent;")
            layout = QtWidgets.QHBoxLayout(w)
            layout.setContentsMargins(0, 0, 4, 0)
            layout.setSpacing(4)

            icon_label = QtWidgets.QLabel()
            rig_icon_path = self._rfb_icon("rman_lightning_grey.png")
            if os.path.exists(rig_icon_path):
                pix = QtGui.QPixmap(rig_icon_path).scaled(
                    16, 16, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation
                )
                icon_label.setPixmap(pix)
            icon_label.setFixedSize(16, 16)
            icon_label.setStyleSheet("background:transparent; border:none;")
            layout.addWidget(icon_label)

            name_label = QtWidgets.QLabel(item.text(0))
            name_label.setStyleSheet("color:#BFC3C6; font-family:Arial; font-size:11px; background:transparent; border:none;")
            layout.addWidget(name_label, 1)

            # Store reference so we can update the label on rename
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole + 1, id(name_label))
            w._name_label = name_label

            mute_btn = QtWidgets.QPushButton()
            mute_btn.setCheckable(True)
            mute_btn.setFixedSize(15, 15)
            mute_off = self._rfb_icon("muteRig_unselected.png")
            mute_on = self._rfb_icon("muteRig_selected.png")
            if os.path.exists(mute_off):
                mute_btn.setIcon(QtGui.QIcon(mute_off))
                mute_btn.setIconSize(QtCore.QSize(15, 15))
            mute_btn.setStyleSheet("QPushButton { background:transparent; border:none; padding:0; margin:0; }"
                                   "QPushButton:checked { background:transparent; }")

            solo_btn = QtWidgets.QPushButton()
            solo_btn.setCheckable(True)
            solo_btn.setFixedSize(15, 15)
            solo_off = self._rfb_icon("muteSolo_unselected.png")
            solo_on = self._rfb_icon("muteSolo_selected.png")
            if os.path.exists(solo_off):
                solo_btn.setIcon(QtGui.QIcon(solo_off))
                solo_btn.setIconSize(QtCore.QSize(15, 15))
            solo_btn.setStyleSheet("QPushButton { background:transparent; border:none; padding:0; margin:0; }"
                                   "QPushButton:checked { background:transparent; }")

            def on_mute_toggled(checked):
                icon = mute_on if checked else mute_off
                if os.path.exists(icon):
                    mute_btn.setIcon(QtGui.QIcon(icon))
                self._set_mute_solo_recursive(item, 'mute', checked)

            def on_solo_toggled(checked):
                icon = solo_on if checked else solo_off
                if os.path.exists(icon):
                    solo_btn.setIcon(QtGui.QIcon(icon))
                self._set_mute_solo_recursive(item, 'solo', checked)

            mute_btn.toggled.connect(on_mute_toggled)
            solo_btn.toggled.connect(on_solo_toggled)

            layout.addWidget(mute_btn)
            layout.addWidget(solo_btn)
            tree.setItemWidget(item, 0, w)

        def _unique_rig_name(self, base, parent_item=None):
            """Generate a unique rig name at the given level."""
            existing = set()
            if parent_item:
                for ci in range(parent_item.childCount()):
                    child = parent_item.child(ci)
                    if self._is_rig_item(child):
                        existing.add(self._get_rig_name(child))
            else:
                for ri in range(self.scene_rig_tree.topLevelItemCount()):
                    item = self.scene_rig_tree.topLevelItem(ri)
                    existing.add(self._get_rig_name(item))
            name = base
            n = 1
            while name in existing:
                n += 1
                name = "%s_%d" % (base, n)
            return name

        def _add_rig(self):
            if not self.scene_rig_tree:
                return
            self._rig_counter += 1
            selected = self.scene_rig_tree.currentItem()
            parent = selected if (selected and self._is_rig_item(selected)) else None
            name = self._unique_rig_name("LightRig_%d" % self._rig_counter, parent)
            item = QtWidgets.QTreeWidgetItem([name])
            item.setFlags(
                item.flags()
                | QtCore.Qt.ItemFlag.ItemIsDropEnabled
                | QtCore.Qt.ItemFlag.ItemIsDragEnabled
            )
            self._mark_as_rig(item)

            if parent:
                parent.addChild(item)
                parent.setExpanded(True)
            else:
                self.scene_rig_tree.addTopLevelItem(item)

            self._attach_rig_buttons(item)
            item.setText(0, '')
            self.scene_rig_tree.clearSelection()
            self.scene_rig_tree.setCurrentItem(None)
            self._save_rigs_to_blend()

        def _delete_rig(self):
            if not self.scene_rig_tree:
                return
            item = self.scene_rig_tree.currentItem()
            if item is None:
                return

            if self._is_rig_item(item):
                light_names = self._collect_all_descendant_lights_and_remove(item)
                for name in light_names:
                    self._return_light_to_scene_list(name)
                parent = item.parent()
                if parent:
                    parent.removeChild(item)
                else:
                    idx = self.scene_rig_tree.indexOfTopLevelItem(item)
                    if idx >= 0:
                        self.scene_rig_tree.takeTopLevelItem(idx)
            else:
                light_name = item.data(0, QtCore.Qt.ItemDataRole.UserRole) or item.text(0)
                parent = item.parent()
                if parent:
                    parent.removeChild(item)
                self._return_light_to_scene_list(light_name)
            self._save_rigs_to_blend()

        def _return_light_to_scene_list(self, light_name):
            ob = bpy.context.scene.objects.get(light_name)
            if ob and light_name not in self.light_nms:
                self.add_light_to_scene_list_wdgt(ob)
                self.light_nms.add(light_name)
                self._update_scene_lights_count()

        def _save_rigs_to_blend(self):
            rm = bpy.context.scene.renderman
            indices_to_remove = []
            for i, grp in enumerate(rm.light_mixer_groups):
                if grp.name.startswith("_rig_"):
                    indices_to_remove.append(i)
            for i in reversed(indices_to_remove):
                rm.light_mixer_groups.remove(i)

            if not self.scene_rig_tree:
                return

            def save_rig_recursive(item, path_prefix):
                rig_name = self._get_rig_name(item)
                if not rig_name:
                    return
                path = path_prefix + rig_name
                grp = rm.light_mixer_groups.add()
                grp.name = "_rig_" + path
                for ci in range(item.childCount()):
                    child = item.child(ci)
                    if self._is_rig_item(child):
                        save_rig_recursive(child, path + "/")
                    else:
                        light_name = child.data(0, QtCore.Qt.ItemDataRole.UserRole) or child.text(0)
                        ob = bpy.context.scene.objects.get(light_name)
                        if ob:
                            member = grp.members.add()
                            member.name = ob.name
                            member.light_ob = ob

            for ri in range(self.scene_rig_tree.topLevelItemCount()):
                save_rig_recursive(self.scene_rig_tree.topLevelItem(ri), "")

        def _restore_rigs_from_blend(self):
            rm = bpy.context.scene.renderman
            if not self.scene_rig_tree:
                return

            # Collect all rig groups sorted by path depth so parents are created first
            rig_groups = []
            for grp in rm.light_mixer_groups:
                if grp.name.startswith("_rig_"):
                    path = grp.name[5:]
                    rig_groups.append((path, grp))
            rig_groups.sort(key=lambda x: x[0].count("/"))

            # Map path → tree item
            rig_items = {}

            for path, grp in rig_groups:
                if not path:
                    continue
                parts = path.split("/")
                rig_name = parts[-1]
                if not rig_name:
                    continue
                parent_path = "/".join(parts[:-1])

                self._rig_counter += 1
                rig_item = QtWidgets.QTreeWidgetItem([rig_name])
                rig_item.setFlags(
                    rig_item.flags()
                    | QtCore.Qt.ItemFlag.ItemIsDropEnabled
                    | QtCore.Qt.ItemFlag.ItemIsDragEnabled
                )
                self._mark_as_rig(rig_item)

                if parent_path and parent_path in rig_items:
                    rig_items[parent_path].addChild(rig_item)
                else:
                    self.scene_rig_tree.addTopLevelItem(rig_item)

                self._attach_rig_buttons(rig_item)
                rig_item.setText(0, '')
                rig_items[path] = rig_item

                for member in grp.members:
                    if not member.light_ob:
                        continue
                    light_name = member.light_ob.name
                    child = QtWidgets.QTreeWidgetItem([light_name])
                    child.setData(0, QtCore.Qt.ItemDataRole.UserRole, light_name)
                    child.setFlags(child.flags() & ~QtCore.Qt.ItemFlag.ItemIsDropEnabled)
                    light_shader = shadergraph_utils.get_light_node(member.light_ob)
                    if light_shader:
                        icon_path = _qt_light_icon_path(light_shader.bl_label)
                        if icon_path and os.path.exists(icon_path):
                            child.setIcon(0, QtGui.QIcon(icon_path))
                    self._insert_light_in_rig(rig_item, child)
                    if self.scene_lights_list:
                        for row in range(self.scene_lights_list.count()):
                            list_item = self.scene_lights_list.item(row)
                            if list_item and list_item.text() == light_name:
                                self.scene_lights_list.takeItem(row)
                                self.light_nms.discard(light_name)
                                break
                rig_item.setExpanded(True)
            self._update_scene_lights_count()

        def _rig_item_clicked(self, item, column):
            modifiers = QtWidgets.QApplication.keyboardModifiers()
            multi = bool(modifiers & (QtCore.Qt.ShiftModifier | QtCore.Qt.ControlModifier))

            self._highlight_rig_selection(item)

            if self._is_rig_item(item):
                rig_key = "rig:" + self._get_rig_name(item)
                light_names = self._collect_descendant_lights(item)
                if light_names:
                    self._save_expanded_state()
                    self.refresh_lights()
                    for light_name in light_names:
                        ob = bpy.context.view_layer.objects.get(light_name)
                        if ob:
                            self.add_light(ob)
                    self._restore_expanded_state(rig_key)
                    if self.refresh_btn: self.refresh_btn.setEnabled(True)
            else:
                if not multi:
                    self._save_expanded_state()
                    self.refresh_lights()
                    parent_rig = item.parent()
                    if parent_rig:
                        self._current_rig_key = "rig:" + self._get_rig_name(parent_rig)
                    else:
                        self._current_rig_key = "__single__"
                light_name = item.data(0, QtCore.Qt.ItemDataRole.UserRole) or item.text(0)
                ob = bpy.context.view_layer.objects.get(light_name)
                if ob and ob.name not in self.lightcard_wdgts:
                    self.add_light(ob)
                    self._restore_expanded_state(self._current_rig_key)
                    if self.refresh_btn: self.refresh_btn.setEnabled(True)

        def _highlight_rig_selection(self, clicked_item):
            """Set orange background on selected rig items, blue on lights."""
            if not self.scene_rig_tree:
                return
            rig_bg = QtGui.QBrush(QtGui.QColor("#1F1F1F"))
            light_bg = QtGui.QBrush(QtGui.QColor("#1F1F1F"))
            rig_fg = QtGui.QBrush(QtGui.QColor("#0099FF"))
            light_fg = QtGui.QBrush(QtGui.QColor("#FFC400"))
            default_bg = QtGui.QBrush()
            default_fg = QtGui.QBrush(QtGui.QColor("#BFC3C6"))

            def clear_all(item):
                item.setBackground(0, default_bg)
                if self._is_rig_item(item):
                    w = self.scene_rig_tree.itemWidget(item, 0)
                    if w and hasattr(w, '_name_label'):
                        w._name_label.setStyleSheet("color:#BFC3C6; font-family:Arial; font-size:11px; background:transparent; border:none;")
                else:
                    item.setForeground(0, default_fg)
                for ci in range(item.childCount()):
                    clear_all(item.child(ci))

            for ri in range(self.scene_rig_tree.topLevelItemCount()):
                clear_all(self.scene_rig_tree.topLevelItem(ri))

            for sel in self.scene_rig_tree.selectedItems():
                if self._is_rig_item(sel):
                    sel.setBackground(0, rig_bg)
                    w = self.scene_rig_tree.itemWidget(sel, 0)
                    if w and hasattr(w, '_name_label'):
                        w._name_label.setStyleSheet("color:#0099FF; font-family:Arial; font-size:11px; background:transparent; border:none;")
                else:
                    sel.setBackground(0, light_bg)
                    sel.setForeground(0, light_fg)

        def _rig_item_double_clicked(self, item, column):
            if self._is_rig_item(item):
                w = self.scene_rig_tree.itemWidget(item, 0)
                if w and hasattr(w, '_name_label'):
                    from rman_utils.vendor.Qt import QtWidgets as _qw
                    line = _qw.QLineEdit(w._name_label.text(), w)
                    line.setStyleSheet("background:#151515; color:#BFC3C6; border:1px solid #0099FF; border-radius:2px; font-size:11px; padding:1px 4px;")
                    line.setGeometry(w._name_label.geometry())
                    line.selectAll()
                    line.show()
                    line.setFocus()

                    def finish_rename():
                        new_name = line.text().strip()
                        if new_name:
                            w._name_label.setText(new_name)
                        line.deleteLater()
                        self._save_rigs_to_blend()

                    line.installEventFilter(self._RenameKeyFilter(line, finish_rename))
                    # line.editingFinished.connect(finish_rename)
            else:
                # this is a light, remove it from the rig list
                tree = self.scene_rig_tree
                if not tree:
                    return

                light_name = item.data(0, QtCore.Qt.ItemDataRole.UserRole) or item.text(0)
                parent = item.parent()
                parent.removeChild(item)
                self._return_light_to_scene_list(light_name)
                self._save_rigs_to_blend()

        def _rig_item_renamed(self, item, column):
            self._save_rigs_to_blend()

        def _filter_rigs(self, text):
            if not self.scene_rig_tree:
                return
            needle = text.lower()

            def matches_recursive(item):
                if self._is_rig_item(item):
                    if needle in self._get_rig_name(item).lower():
                        return True
                    for ci in range(item.childCount()):
                        if matches_recursive(item.child(ci)):
                            return True
                else:
                    name = (item.data(0, QtCore.Qt.ItemDataRole.UserRole) or item.text(0)).lower()
                    if needle in name:
                        return True
                return False

            for i in range(self.scene_rig_tree.topLevelItemCount()):
                item = self.scene_rig_tree.topLevelItem(i)
                visible = matches_recursive(item) if needle else True
                item.setHidden(not visible)

        def _save_preset(self):
            rm = bpy.context.scene.renderman
            if not self.lightcard_wdgts:
                QtWidgets.QMessageBox.warning(self, "Save Preset", "No lights in the deck to save.")
                return

            name, ok = QtWidgets.QInputDialog.getText(self, "Save Preset", "Preset name:")
            if not ok or not name.strip():
                return
            name = name.strip()

            for grp in rm.light_mixer_groups:
                if grp.name == name:
                    QtWidgets.QMessageBox.warning(self, "Save Preset", "Name '%s' already exists." % name)
                    return

            grp = rm.light_mixer_groups.add()
            grp.name = name
            rm.light_mixer_groups_index = len(rm.light_mixer_groups) - 1
            for nm, wdgt in self.lightcard_wdgts.items():
                member = grp.members.add()
                member.name = wdgt.ob.name
                member.light_ob = wdgt.ob

                # save params
                wdgt.save_preset(member.params)

        def _load_preset(self):
            rm = bpy.context.scene.renderman
            names = [grp.name for grp in rm.light_mixer_groups if not grp.name.startswith("_rig_")]
            if not names:
                QtWidgets.QMessageBox.information(self, "Load Preset", "No presets saved.")
                return

            name, ok = QtWidgets.QInputDialog.getItem(self, "Load Preset", "Select preset:", names, 0, False)
            if not ok or not name:
                return

            for grp in rm.light_mixer_groups:
                if grp.name == name:
                    self.refresh_lights()
                    for member in grp.members:
                        if member.light_ob:
                            light_shader = shadergraph_utils.get_light_node(member.light_ob)
                            for param in member.params:
                                if hasattr(light_shader, param.name):
                                    setattr(light_shader, param.name, getattr(param, "value_%s" % param.type))
                            self.add_light(member.light_ob)
                            
                    if self.refresh_btn: self.refresh_btn.setEnabled(True)
                    break

        def _delete_preset(self):
            rm = bpy.context.scene.renderman
            names = [grp.name for grp in rm.light_mixer_groups if not grp.name.startswith("_rig_")]
            if not names:
                QtWidgets.QMessageBox.information(self, "Delete Preset", "No presets saved.")
                return

            name, ok = QtWidgets.QInputDialog.getItem(self, "Delete Preset", "Select preset to delete:", names, 0, False)
            if not ok or not name:
                return

            for i, grp in enumerate(rm.light_mixer_groups):
                if grp.name == name:
                    rm.light_mixer_groups.remove(i)
                    break

        def _setup_panel_collapse(self):
            rig_panel = self.m_ui.findChild(QtWidgets.QFrame, "sceneRigPanel")
            lights_panel = self.m_ui.findChild(QtWidgets.QFrame, "sceneLightsPanel")

            self._rig_panel = rig_panel
            self._lights_panel = lights_panel
            self._rig_collapsed = False
            self._lights_collapsed = False
            self._rig_expanded_width = 310
            self._lights_expanded_width = 330
            self._collapsed_width = 120

            btn_style = (
                "QPushButton { background:transparent; color:#707070; border:none; "
                "font-size:11px; font-weight:700; padding:0; margin:0; }"
                "QPushButton:hover { color:#FFFFFF; }"
            )

            if rig_panel:
                rig_title = self.m_ui.findChild(QtWidgets.QLabel, "sceneRigTitle")
                if rig_title:
                    parent_layout = rig_title.parent().layout() if rig_title.parent() else None
                    if parent_layout is None:
                        parent_layout = rig_panel.layout()
                    if parent_layout:
                        toggle = QtWidgets.QPushButton("◀")
                        toggle.setFixedSize(16, 16)
                        toggle.setStyleSheet(btn_style)
                        toggle.clicked.connect(self._toggle_rig_panel)
                        self._rig_toggle = toggle
                        idx = parent_layout.indexOf(rig_title)
                        row_layout = QtWidgets.QHBoxLayout()
                        row_layout.setContentsMargins(0, 0, 0, 0)
                        row_layout.setSpacing(4)
                        parent_layout.removeWidget(rig_title)
                        row_layout.addWidget(rig_title)
                        row_layout.addStretch()
                        row_layout.addWidget(toggle)
                        parent_layout.insertLayout(idx, row_layout)

            if lights_panel:
                lights_title = self.m_ui.findChild(QtWidgets.QLabel, "sceneLightsTitle")
                if lights_title:
                    parent_layout = lights_title.parent().layout() if lights_title.parent() else None
                    if parent_layout is None:
                        parent_layout = lights_panel.layout()
                    if parent_layout:
                        toggle = QtWidgets.QPushButton("◀")
                        toggle.setFixedSize(16, 16)
                        toggle.setStyleSheet(btn_style)
                        toggle.clicked.connect(self._toggle_lights_panel)
                        self._lights_toggle = toggle
                        idx = parent_layout.indexOf(lights_title)
                        row_layout = QtWidgets.QHBoxLayout()
                        row_layout.setContentsMargins(0, 0, 0, 0)
                        row_layout.setSpacing(4)
                        parent_layout.removeWidget(lights_title)
                        row_layout.addWidget(lights_title)
                        row_layout.addStretch()
                        row_layout.addWidget(toggle)
                        parent_layout.insertLayout(idx, row_layout)

        def _collapse_panel(self, panel, toggle, title_label, expanded_width, collapse):
            if not panel:
                return
            layout = panel.layout()
            if not layout:
                return

            if collapse:
                # Hide everything in the layout except the first item (title row)
                for i in range(1, layout.count()):
                    item = layout.itemAt(i)
                    if item.widget():
                        item.widget().setVisible(False)
                    elif item.layout():
                        for j in range(item.layout().count()):
                            sub = item.layout().itemAt(j)
                            if sub.widget():
                                sub.widget().setVisible(False)

                panel.setMinimumWidth(self._collapsed_width)
                panel.setMaximumWidth(self._collapsed_width)
                title_label.setVisible(True)
                toggle.setText("▶")
                panel.layout().setAlignment(QtCore.Qt.AlignTop)
            else:
                for i in range(layout.count()):
                    item = layout.itemAt(i)
                    if item.widget():
                        item.widget().setVisible(True)
                    elif item.layout():
                        for j in range(item.layout().count()):
                            sub = item.layout().itemAt(j)
                            if sub.widget():
                                sub.widget().setVisible(True)

                title_label.setVisible(True)
                panel.setMinimumWidth(expanded_width)
                panel.setMaximumWidth(expanded_width)
                toggle.setText("◀")

        def _toggle_rig_panel(self):
            self._rig_collapsed = not self._rig_collapsed
            rig_title = self.m_ui.findChild(QtWidgets.QLabel, "sceneRigTitle")
            self._collapse_panel(
                self._rig_panel, self._rig_toggle, rig_title,
                self._rig_expanded_width, self._rig_collapsed
            )

        def _toggle_lights_panel(self):
            self._lights_collapsed = not self._lights_collapsed
            lights_title = self.m_ui.findChild(QtWidgets.QLabel, "sceneLightsTitle")
            self._collapse_panel(
                self._lights_panel, self._lights_toggle, lights_title,
                self._lights_expanded_width, self._lights_collapsed
            )

        def _save_expanded_state(self):
            if self._current_rig_key is not None:
                expanded = set()
                for name, wdgt in self.lightcard_wdgts.items():
                    if wdgt.advanced_toggle_btn and wdgt.advanced_toggle_btn.isChecked():
                        expanded.add(name)
                self._rig_expanded_states[self._current_rig_key] = expanded

        def _restore_expanded_state(self, key):
            self._current_rig_key = key
            expanded = self._rig_expanded_states.get(key, set())
            for name in expanded:
                wdgt = self.lightcard_wdgts.get(name)
                if wdgt and wdgt.advanced_toggle_btn:
                    wdgt.advanced_toggle_btn.setChecked(True)

        def _toggle_help_overlay(self):
            if self._help_overlay and self._help_overlay.isVisible():
                self._help_overlay.hide()
                return

            if self._help_overlay is None:
                self._help_overlay = QtWidgets.QFrame(self)
                self._help_overlay.setStyleSheet(
                    "QFrame { background:rgba(18,18,18,240); border:1px solid #353535; border-radius:6px; }"
                )
                overlay_layout = QtWidgets.QVBoxLayout(self._help_overlay)
                overlay_layout.setContentsMargins(30, 24, 30, 24)
                overlay_layout.setSpacing(6)

                title = QtWidgets.QLabel("RenderMan Light Box")
                title.setStyleSheet("color:#0099FF; font-size:15px; font-weight:700; border:none; background:transparent;")
                overlay_layout.addWidget(title)

                subtitle = QtWidgets.QLabel("A unified lighting workspace for managing, organising and mixing lights in your scene.")
                subtitle.setWordWrap(True)
                subtitle.setStyleSheet("color:#9A9A9A; font-size:11px; border:none; background:transparent; margin-bottom:8px;")
                overlay_layout.addWidget(subtitle)

                left_sections = [
                    ("Light Rigs",
                     "Light rigs let you group related lights together to keep complex "
                     "scenes organised. For example, you might create rigs for "
                     "<i>Interior Lights</i>, <i>Exterior Fill</i> or <i>Character Key</i> "
                     "— then mute or solo an entire rig with one click.",
                     [
                         "Click <b>+</b> to create a new rig, <b>–</b> to delete",
                         "Drag lights from <b>Scene Lights</b> into a rig",
                         "Drag a light back to <b>Scene Lights</b> to unassign",
                         "<b>M</b> mutes all lights in a rig, <b>S</b> solos them",
                         "Double-click a rig name to rename it",
                         "Double-click a light to remove it from the rig",
                         "Single-click a rig to load all its lights",
                         "Rigs are saved with the .blend file",
                     ]),
                    ("Scene Lights",
                     "Every RenderMan light in the scene appears here automatically. "
                     "Lights assigned to a rig are removed from this list.",
                     [
                         "Single-click a light to view its card",
                         "<b>Ctrl+click</b> to toggle individual lights",
                         "<b>Shift+click</b> to select a range",
                     ]),
                    ("Filtering",
                     "The filter field searches by <b>name</b> and <b>light type</b>.",
                     [
                         'Type a name to filter — e.g. <b>key</b>',
                         'Type a light type — e.g. <b>dome</b>, <b>rect</b>, <b>disk</b>, <b>sphere</b>',
                         'Partial matches work — <b>cyl</b> finds PxrCylinderLight',
                     ]),
                ]

                right_sections = [
                    ("Light Cards",
                     "Each card gives you quick access to the most common light parameters.",
                     [
                         "Adjust <b>Intensity</b>, <b>Exposure</b> and <b>Temperature</b>",
                         "Click the colour swatch to pick a light colour",
                         "Click <b>✕</b> to remove a card from the deck",
                         "Expand <b>▸ LIGHT CONTROLS</b> for advanced settings",
                         "Double-click a slider handle to undo the last drag",
                     ]),
                    ("Presets",
                     "Save and recall light deck configurations.",
                     [
                         "<b>Presets › Save</b> stores the current deck",
                         "<b>Presets › Load</b> recalls a saved deck",
                         "<b>Presets › Delete</b> removes a saved preset",
                         "Presets are stored in the .blend file",
                     ]),
                    ("View Options",
                     "Customise the panel from the <b>View</b> menu.",
                     [
                         "<b>Show Intensity / Color</b> — toggle visibility",
                         "<b>Colored Sliders</b> — tint sliders to match the light",
                         "<b>Card Dimming</b> — dim unfocused cards",
                     ]),
                    ("Panels",
                     "Collapse the rig or lights panel using the <b>◀</b> button "
                     "in the title bar to free up space for cards.",
                     []),
                ]

                _heading_css = "color:#0099FF; font-size:12px; font-weight:700; border:none; background:transparent;"
                _desc_css = "color:#9A9A9A; font-size:11px; border:none; background:transparent;"
                _bullet_css = "color:#D8D8D8; font-size:11px; border:none; background:transparent; margin-left:8px;"

                def _build_column(sections_list):
                    col = QtWidgets.QWidget()
                    col.setStyleSheet("background:transparent;")
                    cl = QtWidgets.QVBoxLayout(col)
                    cl.setContentsMargins(0, 0, 0, 0)
                    cl.setSpacing(12)
                    for heading, desc, bullets in sections_list:
                        h = QtWidgets.QLabel(heading)
                        h.setStyleSheet(_heading_css)
                        cl.addWidget(h)
                        d = QtWidgets.QLabel(desc)
                        d.setWordWrap(True)
                        d.setStyleSheet(_desc_css)
                        cl.addWidget(d)
                        if bullets:
                            bt = "<br>".join("•  " + b for b in bullets)
                            bl = QtWidgets.QLabel(bt)
                            bl.setWordWrap(True)
                            bl.setStyleSheet(_bullet_css)
                            cl.addWidget(bl)
                    cl.addStretch()
                    return col

                columns = QtWidgets.QHBoxLayout()
                columns.setSpacing(30)
                columns.addWidget(_build_column(left_sections))

                divider = QtWidgets.QFrame()
                divider.setFrameShape(QtWidgets.QFrame.VLine)
                divider.setStyleSheet("color:#353535; background:#353535; max-width:1px; border:none;")
                columns.addWidget(divider)

                columns.addWidget(_build_column(right_sections))
                overlay_layout.addLayout(columns, 1)

                close_btn = QtWidgets.QPushButton("Close")
                close_btn.setFixedSize(80, 28)
                close_btn.setStyleSheet(
                    "QPushButton { background:#0099FF; color:#FFF; border:none; border-radius:4px; font-size:11px; font-weight:700; }"
                    "QPushButton:hover { background:#0088E0; }"
                )
                close_btn.clicked.connect(self._help_overlay.hide)
                overlay_layout.addWidget(close_btn, alignment=QtCore.Qt.AlignRight)

            w = min(860, self.width() - 40)
            h = min(700, self.height() - 40)
            x = (self.width() - w) // 2
            y = (self.height() - h) // 2
            self._help_overlay.setGeometry(x, y, w, h)
            self._help_overlay.raise_()
            self._help_overlay.show()

    RMAN_QT_LIGHTMIXER = LightMixerQtWrapper

    return RMAN_QT_LIGHTMIXER
class RENDERMAN_UL_LightMixer_Group_Members_List(bpy.types.UIList):

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        rm = context.scene.renderman
        light = item.light_ob
        layout.context_pointer_set("selected_light", light)        
        op = layout.operator('renderman.remove_light_from_light_mixer_group', text='', icon='REMOVE')
   
        light_shader = shadergraph_utils.get_light_node(light)
        if not light_shader:
            layout.label(text=light.name)
            layout.label(text='NO LIGHT SHADER')
            return 

        icon = rfb_icons.get_light_icon(light_shader.bl_label)
        op.group_index = rm.light_mixer_groups_index
        layout.label(text=light.name, icon_value=icon.icon_id)

        light_rm = shadergraph_utils.get_rman_light_properties_group(light)
        if light_shader.bl_label == 'PxrPortalLight':
            layout.prop(light_shader, 'enableTemperature', text='Temp')
            if light_shader.enableTemperature:
                layout.prop(light_shader, 'temperature', text='', slider=True)
            else:
                layout.prop(light_shader, 'tint', text='')        
            layout.prop(light_shader, 'intensityMult', slider=True)                
        else:
            if light_shader.bl_label == 'PxrEnvDayLight':
                layout.prop(light_shader, 'skyTint', text='')
            else:
                layout.prop(light_shader, 'enableTemperature', text='Temp')
                if light_shader.enableTemperature:
                    layout.prop(light_shader, 'temperature', text='', slider=True)
                else:
                    layout.prop(light_shader, 'lightColor', text='')
            layout.prop(light_shader, 'intensity', slider=True)
            layout.prop(light_shader, 'exposure', slider=True)        
        solo_icon = 'LIGHT'        
        if light.renderman.solo:
            solo_icon = 'OUTLINER_OB_LIGHT'
        layout.prop(light.renderman, 'solo', text='', icon=solo_icon, icon_only=True, emboss=False )
        mute_icon = 'HIDE_OFF'
        if light.renderman.mute:
            mute_icon = 'HIDE_ON'
        layout.prop(light.renderman, 'mute', text='', icon=mute_icon, icon_only=True, emboss=False)

class PRMAN_OT_Renderman_Open_Light_Mixer_Editor(CollectionPanel, bpy.types.Operator):

    bl_idname = "scene.rman_open_light_mixer_editor"
    bl_label = "RenderMan Light Mixer Editor"

    def updated_light_selected_name(self, context):
        light_ob = context.scene.objects.get(self.selected_light_name, None)
        if not light_ob:
            return
                
        if context.view_layer.objects.active:
            context.view_layer.objects.active.select_set(False)
        light_ob.select_set(True)
        context.view_layer.objects.active = light_ob   

    def light_list_items(self, context):
        pattern = re.compile(self.light_search_filter)   
        scene = context.scene
        rm = scene.renderman

        if self.do_light_filter and self.light_search_filter == '':
            return return_empty_list(label='No Lights Found')

        group_index = rm.light_mixer_groups_index
        lights_in_group = []
        object_groups = rm.light_mixer_groups
        object_group = object_groups[group_index]
        lights_in_group = [member.light_ob.name for member in object_group.members]        

        items = []
        for light in scene_utils.get_all_lights(context.scene, include_light_filters=False):
            if light.name not in lights_in_group:
                if self.do_light_filter and not re.match(pattern, light.name):
                    continue
                items.append((light.name, light.name, ''))
        if not items:
            return return_empty_list(label='No Lights Found') 
        elif self.do_light_filter:
            items.insert(0, ('0', 'Results (%d)' % len(items), '', '', 0))
        else:
            items.insert(0, ('0', 'Select Light', '', '', 0))                  
        return items

    def update_do_light_filter(self, context):
        self.selected_light_name = '0'

    selected_light_name: EnumProperty(name="Light", items=light_list_items, update=updated_light_selected_name)
    light_search_filter: StringProperty(name="Light Filter Search", default="")
    do_light_filter: BoolProperty(name="Filter", 
                                description="Search and add multiple lights",
                                default=False,
                                update=update_do_light_filter)    

    def check_light_mixer_links(self, context):
        scene = context.scene
        rm = scene.renderman
        
        for lg in rm.light_mixer_groups:
            delete_objs = []
            for j in range(len(lg.members)-1, -1, -1):
                member = lg.members[j]
                if member.light_ob is None or member.light_ob.name not in scene.objects:
                    delete_objs.insert(0, j)
            for j in delete_objs:
                lg.members.remove(j)
                lg.members_index -= 1                             

    def execute(self, context):
        self.check_light_mixer_links(context)
        return{'FINISHED'}         

    def cancel(self, context):
        if self.event and self.event.type == 'LEFTMOUSE':
            bpy.ops.scene.rman_open_light_mixer_editor('INVOKE_DEFAULT')
        else:
            self.check_light_mixer_links(context)
            
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.event = None         

    def invoke(self, context, event):
        
        if using_qt() and show_wip_qt():
            pystatus = _get_pyside6_status()
            if pystatus.found:
                global LIGHT_MIXER_WINDOW
                global RMAN_QT_LIGHTMIXER
                get_qt_lightmixer_class()
                if RMAN_QT_LIGHTMIXER:
                    rfb_qt.run_with_timer(LIGHT_MIXER_WINDOW, RMAN_QT_LIGHTMIXER)   
                    return {'FINISHED'}       
            else:
                self.report({'ERROR'}, "PySide not installed. See preferences.")
                return {'FINISHED'}       

        wm = context.window_manager
        width = rfb_config['editor_preferences']['lightmixer_editor']['width']
        self.event = event
        self.check_light_mixer_links(context)
        return wm.invoke_props_dialog(self, width=width)         

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        rm = scene.renderman
        self._draw_collection(context, layout, rm, "Light Mixer Groups",
                              "collection.add_remove",
                              "scene.renderman",
                              "light_mixer_groups", "light_mixer_groups_index", 
                              default_name='mixerGroup_%d' % len(rm.light_mixer_groups))

    def draw_item(self, layout, context, item):
        scene = context.scene
        rm = scene.renderman
        light_group = rm.light_mixer_groups[rm.light_mixer_groups_index]

        lights = [member.light_ob for member in light_group.members]
        row = layout.row(align=True)
        row.separator()        

        box = layout.box()
        row = box.row()
        split = row.split(factor=0.25)
        row = split.row()
        row.prop(self, 'do_light_filter', text='', icon='FILTER', icon_only=True)
        if not self.do_light_filter:
            row.prop(self, 'selected_light_name', text='')
            col = row.column()            
            if self.selected_light_name == '0' or self.selected_light_name == '':
                col.enabled = False
                op = col.operator("renderman.add_light_to_light_mixer_group", text='', icon='ADD')
                op.open_editor = False
            else:
                col.context_pointer_set('op_ptr', self) 
                col.context_pointer_set('selected_light', bpy.data.objects[self.selected_light_name])
                op = col.operator("renderman.add_light_to_light_mixer_group", text='', icon='ADD')
                op.do_scene_selected = False
                op.open_editor = False
        else:
            row.prop(self, 'light_search_filter', text='', icon='VIEWZOOM')
            row = box.row()
            split = row.split(factor=0.25)
            row = split.row()
            row.prop(self, 'selected_light_name', text='')
            col = row.column()
            if self.selected_light_name == '0' or self.selected_light_name == '':
                col.enabled = False
                op = col.operator("renderman.add_light_to_light_mixer_group", text='', icon='ADD')
                op.open_editor = False
            else:
                col.context_pointer_set('op_ptr', self) 
                col.context_pointer_set('selected_light', bpy.data.objects[self.selected_light_name])
                op = col.operator("renderman.add_light_to_light_mixer_group", text='', icon='ADD')
                op.do_scene_selected = False
                op.open_editor = False
        row = layout.row()
        split = row.split(factor=0.25)
        op = split.operator('renderman.convert_mixer_group_to_light_group', text='Convert to Light Group')
        op.group_index = rm.light_mixer_groups_index

        layout.template_list("RENDERMAN_UL_LightMixer_Group_Members_List", "Renderman_light_mixer_list",
                            light_group, "members", light_group, 'members_index', rows=6)

classes = [
    PRMAN_OT_Renderman_Open_Light_Mixer_Editor, 
    RENDERMAN_UL_LightMixer_Group_Members_List
]

#if not bpy.app.background and rfb_qt:
#    classes.append(LightMixerQtAppTimed)

def register():
    from ...rfb_utils import register_utils

    register_utils.rman_register_classes(classes)

def unregister():
    from ...rfb_utils import register_utils

    register_utils.rman_unregister_classes(classes)                                 
