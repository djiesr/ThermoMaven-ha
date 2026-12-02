"""Climate platform for ThermoMaven."""
import asyncio
import logging
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature, ATTR_TEMPERATURE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, DEVICE_MODELS

_LOGGER = logging.getLogger(__name__)

# Cooking states to HVAC modes
COOKING_STATE_TO_HVAC = {
    "cooking": HVACMode.HEAT,
    "ready": HVACMode.OFF,
    "resting": HVACMode.AUTO,
    "remove": HVACMode.OFF,
}

# Preset modes for cooking states
PRESET_COOKING = "cooking"
PRESET_READY = "ready"
PRESET_RESTING = "resting"
PRESET_REMOVE = "remove"

PRESET_MODES = [PRESET_COOKING, PRESET_READY, PRESET_RESTING, PRESET_REMOVE]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ThermoMaven climate entities."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    api = hass.data[DOMAIN][entry.entry_id]["api"]
    
    # Wait for coordinator data
    if not coordinator.data or not coordinator.data.get("devices"):
        _LOGGER.debug("⏳ Waiting for coordinator data...")
        await asyncio.sleep(2)
        
        if not coordinator.data or not coordinator.data.get("devices"):
            _LOGGER.error("❌ No devices after waiting")
            return
    
    _LOGGER.debug("✅ Coordinator has %d device(s), proceeding with climate setup", 
                 len(coordinator.data.get("devices", [])))
    
    entities_to_add = []
    devices = coordinator.data.get("devices", [])
    
    for device in devices:
        device_id = str(device.get("deviceId"))
        
        if not device_id or device_id == "None":
            _LOGGER.warning("Skipping device with invalid deviceId: %s", device.get("deviceName"))
            continue
        
        device_model = device.get("deviceModel", "Unknown")
        num_probes = _get_num_probes(device_model)
        
        _LOGGER.debug("➕ Adding climate entities for device: %s (%s)", device.get("deviceName"), device_id)
        
        # Add climate entity for each probe
        for probe_num in range(1, num_probes + 1):
            entities_to_add.append(
                ThermoMavenClimate(
                    coordinator, api, device, probe_num, entry.entry_id
                )
            )
    
    if entities_to_add:
        _LOGGER.debug("🌡️ Adding %d climate entities", len(entities_to_add))
        async_add_entities(entities_to_add, update_before_add=False)
    else:
        _LOGGER.warning("⚠️ No climate entities to add")
    
    _LOGGER.debug("✅ Climate setup complete")


def _get_num_probes(device_model: str) -> int:
    """Get number of probes for a device model."""
    probe_counts = {
        "WT02": 2,  # P2
        "WT06": 4,  # P4
        "WT07": 2,  # G2
        "WT09": 4,  # G4
        "WT10": 1,  # G1
        "WT11": 1,  # P1
    }
    return probe_counts.get(device_model, 1)


class ThermoMavenClimate(CoordinatorEntity, ClimateEntity):
    """Representation of a ThermoMaven Climate entity."""

    _attr_has_entity_name = True
    _attr_native_temperature_unit = UnitOfTemperature.FAHRENHEIT
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT, HVACMode.AUTO]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE |
        ClimateEntityFeature.PRESET_MODE |
        ClimateEntityFeature.TURN_ON |
        ClimateEntityFeature.TURN_OFF
    )
    _attr_preset_modes = PRESET_MODES
    _attr_min_temp = 32  # 0°C
    # The real API enforces a hard server-side cap of 212.0°F (2120 tenths)
    # on setParams[0].setTemperature - confirmed live via a REST 400:
    # "Invalid Parameter: $.setParams[0].setTemperature: must have a maximum
    # value of 2120". Anything above this used to just silently fail/disconnect
    # under the old MQTT-publish approach; now it fails cleanly, but the slider
    # should not offer values the device will reject in the first place.
    _attr_max_temp = 212
    _attr_target_temperature_step = 1

    def __init__(self, coordinator, api, device, probe_num, entry_id):
        """Initialize the climate entity."""
        super().__init__(coordinator)
        self._api = api
        self._device = device
        self._probe_num = probe_num
        self._entry_id = entry_id
        self._target_temperature_override = None  # Cache local pour la température cible
        
        device_id = str(device.get("deviceId"))
        device_name = device.get("deviceName", "ThermoMaven")
        device_model = device.get("deviceModel", "Unknown")
        
        # Unique ID
        self._attr_unique_id = f"{device_id}_probe_{probe_num}_climate"
        
        # Entity name and translation
        self._attr_name = f"Probe {probe_num} Control"
        self._attr_translation_key = f"probe_{probe_num}_control"
        
        # Device info
        model_name = DEVICE_MODELS.get(device_model, device_model)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=device_name,
            manufacturer="ThermoMaven",
            model=model_name,
        )
        
        _LOGGER.debug("Created climate entity: %s (probe %d)", device_name, probe_num)

    @property
    def native_current_temperature(self) -> float | None:
        """Return the current temperature."""
        if not self.coordinator.data:
            return None
        
        devices = self.coordinator.data.get("devices", [])
        device_id = str(self._device.get("deviceId"))
        
        for device in devices:
            if str(device.get("deviceId")) == device_id:
                last_status = device.get("lastStatusCmd")
                if not last_status:
                    return None
                
                cmd_data = last_status.get("cmdData", {})
                probes = cmd_data.get("probes", [])
                
                if self._probe_num <= len(probes):
                    probe_data = probes[self._probe_num - 1]
                    cur_temp = probe_data.get("curTemperature")
                    if cur_temp is not None:
                        # Temperature is in tenths of degrees F
                        return cur_temp / 10.0
        
        return None

    @property
    def native_target_temperature(self) -> float | None:
        """Return the target temperature."""
        # Si on a une température override locale (récemment définie), l'utiliser
        if self._target_temperature_override is not None:
            return self._target_temperature_override
        
        # Sinon, lire depuis les données du coordinator
        if not self.coordinator.data:
            return None
        
        devices = self.coordinator.data.get("devices", [])
        device_id = str(self._device.get("deviceId"))
        
        for device in devices:
            if str(device.get("deviceId")) == device_id:
                last_status = device.get("lastStatusCmd")
                if not last_status:
                    return None
                
                cmd_data = last_status.get("cmdData", {})
                probes = cmd_data.get("probes", [])
                
                if self._probe_num <= len(probes):
                    probe_data = probes[self._probe_num - 1]
                    set_params = probe_data.get("setParams", [])
                    
                    if set_params and len(set_params) > 0:
                        set_temp = set_params[0].get("setTemperature")
                        if set_temp is not None:
                            # Temperature is in tenths of degrees F
                            temp_from_device = set_temp / 10.0
                            # Si la température de l'appareil correspond à notre override, effacer l'override
                            if self._target_temperature_override is not None and abs(temp_from_device - self._target_temperature_override) < 0.5:
                                _LOGGER.debug("Temperature confirmed by device, clearing override")
                                self._target_temperature_override = None
                            return temp_from_device
        
        return None

    if not hasattr(ClimateEntity, "native_temperature_unit"):
        # Older Home Assistant versions read the original property names.
        _attr_temperature_unit = _attr_native_temperature_unit
        current_temperature = native_current_temperature
        target_temperature = native_target_temperature

    @property
    def hvac_mode(self) -> HVACMode:
        """Return current HVAC mode."""
        cooking_state = self._get_cooking_state()
        
        if cooking_state:
            return COOKING_STATE_TO_HVAC.get(cooking_state, HVACMode.OFF)
        
        return HVACMode.OFF

    @property
    def preset_mode(self) -> str | None:
        """Return current preset mode."""
        cooking_state = self._get_cooking_state()
        
        if cooking_state == "cooking":
            return PRESET_COOKING
        elif cooking_state == "ready":
            return PRESET_READY
        elif cooking_state == "resting":
            return PRESET_RESTING
        elif cooking_state == "remove":
            return PRESET_REMOVE
        
        return None

    def _get_cooking_state(self) -> str | None:
        """Get the cooking state for this probe."""
        if not self.coordinator.data:
            return None
        
        devices = self.coordinator.data.get("devices", [])
        device_id = str(self._device.get("deviceId"))
        
        for device in devices:
            if str(device.get("deviceId")) == device_id:
                last_status = device.get("lastStatusCmd")
                if not last_status:
                    return None
                
                cmd_data = last_status.get("cmdData", {})
                probes = cmd_data.get("probes", [])
                
                if self._probe_num <= len(probes):
                    probe_data = probes[self._probe_num - 1]
                    return probe_data.get("cookingState")
        
        return None

    async def async_set_temperature(self, **kwargs) -> None:
        """Set new target temperature."""
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is None:
            return
        
        _LOGGER.debug("Setting target temperature to %.1f°F for probe %d", temperature, self._probe_num)
        
        # Stocker la température localement immédiatement
        self._target_temperature_override = temperature
        # Forcer la mise à jour de l'interface
        self.async_write_ha_state()
        
        # Get probe color (bright/dark)
        probe_color = self._get_probe_color()
        
        # Convert temperature to tenths. The device only keeps whole °F and
        # truncates the decimal (62°C = 143.6°F was stored as 143°F = 61.7°C),
        # so round to the nearest whole °F first.
        temp_tenths = int(round(temperature)) * 10
        
        # Send command via MQTT
        success = await self._api.async_set_probe_temperature(
            device_id=str(self._device.get("deviceId")),
            device_type=self._device.get("deviceModel", "WT02"),
            probe_color=probe_color,
            target_temperature=temp_tenths
        )
        
        if success:
            _LOGGER.debug("✅ Temperature command sent successfully - waiting for MQTT confirmation")
            # Pas besoin de forcer un refresh, l'appareil va répondre via MQTT automatiquement
            # Le _on_mqtt_message va déclencher le refresh quand le status:report arrive
        else:
            _LOGGER.error("❌ Failed to send temperature command")
            # Annuler l'override si la commande a échoué
            self._target_temperature_override = None
            self.async_write_ha_state()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new HVAC mode."""
        _LOGGER.debug("Setting HVAC mode to %s for probe %d", hvac_mode, self._probe_num)
        
        probe_color = self._get_probe_color()
        
        # Map HVAC mode to cooking action
        if hvac_mode == HVACMode.HEAT:
            # Start cooking avec la température cible actuelle
            target_temp = self.native_target_temperature or 165
            self._target_temperature_override = target_temp  # Sauvegarder l'override
            self.async_write_ha_state()
            
            await self._api.async_start_cooking(
                device_id=str(self._device.get("deviceId")),
                device_type=self._device.get("deviceModel", "WT02"),
                probe_color=probe_color,
                target_temperature=int(round(target_temp)) * 10
            )
        elif hvac_mode == HVACMode.OFF:
            # Stop cooking
            await self._api.async_stop_cooking(
                device_id=str(self._device.get("deviceId")),
                device_type=self._device.get("deviceModel", "WT02"),
                probe_color=probe_color
            )
        
        # Pas besoin de forcer un refresh, MQTT va mettre à jour automatiquement
        _LOGGER.debug("HVAC mode command sent - waiting for MQTT confirmation")

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set new preset mode."""
        _LOGGER.debug("Setting preset mode to %s for probe %d", preset_mode, self._probe_num)
        
        # Map preset to HVAC mode
        if preset_mode == PRESET_COOKING:
            await self.async_set_hvac_mode(HVACMode.HEAT)
        elif preset_mode in [PRESET_READY, PRESET_REMOVE]:
            await self.async_set_hvac_mode(HVACMode.OFF)
        elif preset_mode == PRESET_RESTING:
            await self.async_set_hvac_mode(HVACMode.AUTO)

    async def async_turn_on(self) -> None:
        """Turn the entity on."""
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        """Turn the entity off."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    def _get_probe_color(self) -> str:
        """Get the probeColor identifier for this probe (e.g. "probe1")."""
        return f"probe{self._probe_num}"

