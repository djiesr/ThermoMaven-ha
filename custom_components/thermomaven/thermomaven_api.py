"""ThermoMaven API wrapper."""
import asyncio
import hashlib
import json
import logging
import random
import ssl
import tempfile
import time
import uuid
from typing import Any

import aiohttp
import paho.mqtt.client as mqtt
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.hazmat.primitives import serialization

from homeassistant.core import HomeAssistant

from .const import API_BASE_URL_COM, API_BASE_URL_DE, EUROPEAN_COUNTRIES, MQTT_BROKERS, MQTT_PORT

_LOGGER = logging.getLogger(__name__)


class ThermoMavenAPI:
    """ThermoMaven API client."""

    def __init__(
        self,
        hass: HomeAssistant,
        email: str,
        password: str,
        app_key: str,
        app_id: str,
        region: str = "US",
    ):
        """Initialize the API."""
        self.hass = hass
        self.email = email
        self.password = password
        self.app_key = app_key
        self.app_id = app_id
        self.region = region
        self.token = None
        self.user_id = None
        self.device_sn = "".join(random.choices("0123456789abcdef", k=16))
        self._mqtt_device_list_received = False  # Flag pour savoir si on a reçu la liste MQTT
        
        # Determine API base URL based on region
        if region in EUROPEAN_COUNTRIES:
            self.api_base_url = API_BASE_URL_DE
            _LOGGER.debug("Using European API (DE) for region %s", region)
        else:
            self.api_base_url = API_BASE_URL_COM
            _LOGGER.debug("Using Global API (COM) for region %s", region)
        
        self.mqtt_client = None
        self.mqtt_config = None
        self.coordinator = None
        self._latest_mqtt_data = None
        self._device_list = []  # Dedicated storage for the MQTT device list, so later
                                 # messages (e.g. status:report) don't overwrite it and
                                 # break pubTopic lookup (see _get_device_pub_topic).
        self._device_status: dict[str, dict] = {}  # device_id -> latest status:report cmdData,
                                                     # used to recover cookUuid/cookingMode/startClient
                                                     # when building a cooking:action command.
        
        # Fichiers temporaires pour les certificats
        self.cert_files = []

    def _generate_sign(self, params_str: str, body_str: str = "") -> str:
        """Generate MD5 signature."""
        sign_str = self.app_key + "|" + params_str
        if body_str:
            sign_str += "|" + body_str
        sign_str = sign_str.replace("\n", "")
        return hashlib.md5(sign_str.encode("utf-8")).hexdigest()

    def _build_headers(self, body: dict | None = None) -> dict:
        """Build request headers with signature."""
        timestamp = str(int(time.time() * 1000))
        nonce = str(uuid.uuid4()).replace("-", "").lower()
        token_value = self.token if self.token else "none"

        params = {
            "x-appId": self.app_id,
            "x-appVersion": "1804",
            "x-deviceSn": self.device_sn,
            "x-lang": "en_US",
            "x-nonce": nonce,
            "x-region": self.region,
            "x-timestamp": timestamp,
            "x-token": token_value,
        }

        params_sorted = sorted(params.items())
        params_str = ";".join([f"{k}={v}" for k, v in params_sorted])

        if body:
            body_str = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
        else:
            body_str = ""

        sign = self._generate_sign(params_str, body_str)

        headers = params.copy()
        headers["x-sign"] = sign
        headers["Content-Type"] = "application/json"
        headers["User-Agent"] = "okhttp/4.12.0"

        return headers

    async def async_login(self) -> dict[str, Any]:
        """Login to ThermoMaven API."""
        endpoint = f"{self.api_base_url}/app/account/login"
        password_md5 = hashlib.md5(self.password.encode("utf-8")).hexdigest()

        payload = {
            "accountName": self.email,
            "accountPassword": password_md5,
            "deviceInfo": "google sdk_gphone_x86_64 11",
        }

        headers = self._build_headers(payload)
        body_str = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)

        async with aiohttp.ClientSession() as session:
            async with session.post(
                endpoint, data=body_str, headers=headers
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    if data.get("code") == "0":
                        self.token = data["data"]["token"]
                        self.user_id = data["data"]["userId"]
                        _LOGGER.debug("Login successful for user %s", self.email)
                        return data
                raise Exception(f"Login failed: {await response.text()}")

    async def async_get_devices(self) -> list[dict]:
        """Get list of devices."""
        _LOGGER.debug("=== API DEVICE REQUEST ===")
        
        my_devices = await self._async_request("POST", "/app/device/share/my/device/list", {})
        shared_devices = await self._async_request("POST", "/app/device/share/shared/device/list", {})
        
        _LOGGER.debug("My devices response: %s", json.dumps(my_devices, indent=2))
        _LOGGER.debug("Shared devices response: %s", json.dumps(shared_devices, indent=2))
        
        devices = []
        if my_devices and my_devices.get("code") == "0":
            my_data = my_devices.get("data", [])
            devices.extend(my_data)
            
        if shared_devices and shared_devices.get("code") == "0":
            shared_data = shared_devices.get("data", [])
            devices.extend(shared_data)
        
        _LOGGER.debug("API returned: %d devices (My: %d, Shared: %d)", 
                    len(devices),
                    len(my_data) if my_devices and my_devices.get("code") == "0" else 0,
                    len(shared_data) if shared_devices and shared_devices.get("code") == "0" else 0)
            
        return devices

    async def async_get_user_info(self) -> dict:
        """Get user information."""
        result = await self._async_request("POST", "/app/user/get", {})
        if result and result.get("code") == "0":
            return result.get("data", {})
        return {}

    async def async_get_mqtt_certificate(self) -> dict:
        """Get MQTT certificate configuration."""
        result = await self._async_request("POST", "/app/mqtt/cert/apply", {})
        if result and result.get("code") == "0":
            return result.get("data", {})
        return {}

    async def _async_request(self, method: str, endpoint: str, body: dict) -> dict:
        """Make an authenticated request."""
        url = f"{self.api_base_url}{endpoint}"
        headers = self._build_headers(body)
        
        if body:
            body_str = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
        else:
            body_str = ""

        async with aiohttp.ClientSession() as session:
            async with session.request(
                method, url, data=body_str if body else None, headers=headers
            ) as response:
                if response.status == 200:
                    return await response.json()
                _LOGGER.error(
                    "Request to %s failed: %s", endpoint, await response.text()
                )
                return {}

    async def async_wait_for_mqtt_device_list(self, timeout=10):
        """Wait for MQTT to receive the device list."""
        _LOGGER.debug("⏳ Waiting for MQTT device list (timeout: %ds)...", timeout)
        start_time = time.time()
        
        while not self._mqtt_device_list_received:
            if time.time() - start_time > timeout:
                _LOGGER.warning("⚠️ Timeout waiting for MQTT device list after %ds", timeout)
                return False
            await asyncio.sleep(0.5)  # Check every 500ms
        
        _LOGGER.debug("✅ MQTT device list received in %.1fs", time.time() - start_time)
        return True
    
    async def async_setup_mqtt(self, coordinator):
        """Setup MQTT connection."""
        self.coordinator = coordinator
        
        # Reset flag and latest data to wait for fresh device list
        self._mqtt_device_list_received = False
        self._latest_mqtt_data = None  # Effacer les anciennes données MQTT
        self._device_list = []
        _LOGGER.debug("🔄 Reset MQTT flag and data, waiting for fresh device list...")
        
        # Check if MQTT is already running (reload case)
        mqtt_already_running = self.mqtt_client is not None and hasattr(self.mqtt_client, '_thread') and self.mqtt_client._thread is not None
        
        if mqtt_already_running:
            _LOGGER.debug("♻️ MQTT already running, no need to re-setup")
            # MQTT est déjà connecté, pas besoin de refaire le sync
            # Les mises à jour arrivent déjà automatiquement
        else:
            # Get MQTT certificate
            self.mqtt_config = await self.async_get_mqtt_certificate()
            if not self.mqtt_config:
                _LOGGER.error("Failed to get MQTT certificate")
                return False

            # Download and convert certificate in executor
            await self.hass.async_add_executor_job(self._setup_mqtt_sync)
            
            # Le on_connect callback va trigger le sync automatiquement
            # Pas besoin de le faire ici
        
        return True

    def _setup_mqtt_sync(self):
        """Setup MQTT synchronously (runs in executor)."""
        import requests
        
        # Download P12 certificate
        response = requests.get(self.mqtt_config["p12Url"])
        if response.status_code != 200:
            _LOGGER.error("Failed to download P12 certificate")
            return False
        
        p12_file = tempfile.NamedTemporaryFile(delete=False, suffix=".p12")
        p12_file.write(response.content)
        p12_file.close()
        self.cert_files.append(p12_file.name)
        
        # Convert P12 to PEM
        with open(p12_file.name, "rb") as f:
            p12_data = f.read()
        
        private_key, certificate, _ = pkcs12.load_key_and_certificates(
            p12_data, self.mqtt_config["p12Password"].encode()
        )
        
        # Save certificate
        cert_pem = certificate.public_bytes(serialization.Encoding.PEM)
        cert_file = tempfile.NamedTemporaryFile(delete=False, suffix=".crt", mode="wb")
        cert_file.write(cert_pem)
        cert_file.close()
        self.cert_files.append(cert_file.name)
        
        # Save private key
        key_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        key_file = tempfile.NamedTemporaryFile(delete=False, suffix=".key", mode="wb")
        key_file.write(key_pem)
        key_file.close()
        self.cert_files.append(key_file.name)
        
        # Setup MQTT client
        client_id = self.mqtt_config["clientId"]
        region_from_client = client_id.split("-")[2] if "-" in client_id else "US"
        # Map European country codes (UK, FR, DE, etc.) to EU broker; others use US
        mqtt_region = "EU" if region_from_client in EUROPEAN_COUNTRIES else region_from_client
        broker = MQTT_BROKERS.get(mqtt_region, MQTT_BROKERS["US"])
        
        self.mqtt_client = mqtt.Client(
            client_id=client_id,
            protocol=mqtt.MQTTv311,
            callback_api_version=mqtt.CallbackAPIVersion.VERSION1,
        )
        
        self.mqtt_client.on_connect = self._on_mqtt_connect
        self.mqtt_client.on_message = self._on_mqtt_message
        self.mqtt_client.on_disconnect = self._on_mqtt_disconnect
        
        # Configure TLS
        self.mqtt_client.tls_set(
            certfile=cert_file.name,
            keyfile=key_file.name,
            cert_reqs=ssl.CERT_REQUIRED,
            tls_version=ssl.PROTOCOL_TLSv1_2,
        )
        
        # Connect
        self.mqtt_client.connect(broker, MQTT_PORT, keepalive=60)
        self.mqtt_client.loop_start()
        
        _LOGGER.debug(
            "MQTT client started for region %s (broker: %s)",
            region_from_client,
            "EU" if mqtt_region == "EU" else "US",
        )
        return True

    def _on_mqtt_connect(self, client, userdata, flags, rc):
        """Handle MQTT connection."""
        if rc == 0:
            _LOGGER.debug("Connected to MQTT broker")
            # Subscribe to topics
            for topic in self.mqtt_config["subTopics"]:
                client.subscribe(topic)
                _LOGGER.debug("Subscribed to %s", topic)
            
            # Trigger device list sync SEULEMENT lors de la première connexion
            # Le message MQTT user:device:list sera publié par le broker
            if not self._mqtt_device_list_received:
                _LOGGER.debug("Triggering initial device list synchronization via API")
                self.hass.add_job(self._trigger_device_sync())
            else:
                _LOGGER.debug("Device list already received, skipping API sync")
        else:
            _LOGGER.error("Failed to connect to MQTT broker: %s", rc)

    def _extract_device_id_from_topic(self, topic: str) -> str | None:
        """Extract device ID from device-specific MQTT topic.
        Topic format: device/WT10/216510650012434433/pub
        """
        parts = topic.split("/")
        if len(parts) >= 4 and parts[0] == "device":
            return parts[2]  # deviceId
        return None

    def _on_mqtt_message(self, client, userdata, msg):
        """Handle MQTT message."""
        try:
            data = json.loads(msg.payload.decode("utf-8"))
            cmd_type = data.get("cmdType", "")
            
            # Log compact header
            _LOGGER.debug("📨 MQTT: %s on %s", cmd_type, msg.topic)
            
            # Full message only at debug level
            _LOGGER.debug("Full message: %s", json.dumps(data, indent=2))
            
            # Pour les messages sur un topic device/..., le payload n'a souvent pas deviceId :
            # l'ajouter depuis le topic pour que le coordinator puisse mettre à jour le bon device.
            if "status:report" in cmd_type or "device:cmd:receipt" in cmd_type:
                topic_device_id = self._extract_device_id_from_topic(msg.topic)
                if topic_device_id and not data.get("deviceId"):
                    data = {**data, "deviceId": topic_device_id}
                    _LOGGER.debug("Set deviceId from topic: %s", topic_device_id)
            
            self._latest_mqtt_data = data

            # Trigger coordinator update on device list changes
            if cmd_type == "user:device:list":
                # Log the device data for debugging
                cmd_data = data.get("cmdData", {})
                devices = cmd_data.get("devices", [])
                _LOGGER.debug("Device list updated via MQTT: %d devices found", len(devices))
                
                # Store separately from _latest_mqtt_data, which gets overwritten by
                # every subsequent message (status:report, etc.) and would otherwise
                # make _get_device_pub_topic fall back to a guessed topic.
                self._device_list = devices
                
                # Marquer que la liste MQTT a été reçue
                self._mqtt_device_list_received = True
                _LOGGER.debug("✅ MQTT device list received and processed")
                
                # Log device details for debugging
                for device in devices:
                    device_id = device.get("deviceId")
                    device_name = device.get("deviceName", "Unknown")
                    device_sn = device.get("deviceSn", "Unknown")
                    _LOGGER.debug("MQTT Device: %s, ID: %s, SN: %s", device_name, device_id, device_sn)
                
                _LOGGER.debug("Full MQTT device data: %s", json.dumps(devices, indent=2))
                
                # Subscribe to each device's topic for real-time updates
                for device in devices:
                    device_topics = device.get("subTopics", [])
                    for topic in device_topics:
                        _LOGGER.debug("Subscribing to device topic: %s", topic)
                        self.mqtt_client.subscribe(topic)
                
                if self.coordinator:
                    self.hass.add_job(self.coordinator.async_request_refresh())
            
            # Handle temperature updates
            elif "status:report" in cmd_type:
                _LOGGER.debug("=== TEMPERATURE UPDATE VIA MQTT ===")
                cmd_data = data.get("cmdData", {})
                device_id = data.get("deviceId") or cmd_data.get("deviceId")
                if not device_id:
                    device_id = self._extract_device_id_from_topic(msg.topic)

                # Log compact info instead of full JSON
                temp = "N/A"
                probes = cmd_data.get("probes", [])
                if probes:
                    cur_temp = probes[0].get("curTemperature")
                    if cur_temp:
                        temp_f = cur_temp / 10.0
                        temp = f"{temp_f}°F"
                
                _LOGGER.debug("🌡️ Temperature update: Device %s = %s (Battery: %s%%)", 
                           device_id, temp, cmd_data.get("batteryValue", "?"))
                
                # Store per-probe state so write commands can recover cookUuid/
                # cookingMode/startClient (see _get_probe_state / async_send_command).
                if device_id:
                    self._device_status[str(device_id)] = cmd_data
                
                # Store the status report data for the coordinator to use
                if self.coordinator:
                    _LOGGER.debug("Triggering coordinator refresh for temperature update")
                    self.hass.add_job(self.coordinator.async_request_refresh())
                else:
                    _LOGGER.warning("No coordinator available for temperature update")
                    
        except Exception as err:
            _LOGGER.error("Error processing MQTT message: %s", err)

    def _on_mqtt_disconnect(self, client, userdata, rc):
        """Handle MQTT disconnection."""
        if rc != 0:
            _LOGGER.warning("Unexpected MQTT disconnection: %s", rc)

    async def _trigger_device_sync(self):
        """Trigger device synchronization by calling API endpoints.
        
        This causes the MQTT broker to publish the user:device:list message,
        which is needed for device discovery.
        """
        try:
            # Small delay to ensure MQTT subscription is active
            await asyncio.sleep(1)
            
            _LOGGER.debug("Calling API endpoints to trigger MQTT device list...")
            # These API calls will trigger the MQTT broker to send user:device:list
            await self.async_get_devices()
            _LOGGER.debug("Device sync triggered successfully")
        except Exception as err:
            _LOGGER.error("Failed to trigger device sync: %s", err)

    def _get_probe_state(self, device_id: str, probe_color: str) -> dict:
        """Get the last known MQTT status for a specific probe, or {} if unknown."""
        cmd_data = self._device_status.get(str(device_id), {})
        for probe in cmd_data.get("probes", []):
            if probe.get("probeColor") == probe_color:
                return probe
        return {}

    async def async_send_command(self, device_id: str, cmd_type: str, cmd_data: dict) -> dict:
        """Send a write command via the REST command channel.

        MQTT here is receive-only (status reports + command receipts). The
        broker's IoT policy only authorizes this cert to subscribe, not
        publish, to device topics - any attempt to publish a command gets
        the client disconnected (reason code 7) within ~100ms. The real app
        sends commands through this REST endpoint instead; the device then
        executes it and reports the result back over MQTT as
        device:cmd:receipt (see _on_mqtt_message).
        """
        cmd_id = str(uuid.uuid4()).replace("-", "")
        body = {
            "deviceId": str(device_id),
            "deviceType": "thermometer",
            "cmdType": cmd_type,
            "cmdId": cmd_id,
            "cmdData": cmd_data,
        }
        return await self._async_request("POST", "/app/command/send", body)

    async def async_set_probe_temperature(
        self, device_id: str, device_type: str, probe_color: str, target_temperature: int
    ) -> bool:
        """Set target temperature for a probe.

        There is no standalone "modify settings" action in the real protocol -
        cookingAction=1 (START) is also how the app mutates the target of an
        already-running cook, keyed by reusing that cook's cookUuid. If the
        probe isn't currently cooking, this starts a fresh cook at this target.
        
        Args:
            device_id: Device ID
            device_type: Device model (e.g., "WT10")
            probe_color: Probe color identifier (e.g. "probe1")
            target_temperature: Target temperature in tenths of degrees F (e.g., 650 = 65.0°F)
        
        Returns:
            True if the command was accepted by the server
        """
        probe_state = self._get_probe_state(device_id, probe_color)
        cmd_data = {
            "probeColor": probe_color,
            "cookingAction": 1,
            "cookingMode": probe_state.get("cookingMode", "manual"),
            "cookUuid": probe_state.get("cookUuid") or str(uuid.uuid4()).replace("-", ""),
            "startClient": probe_state.get("startClient", "android"),
            "setParams": [{"setTemperature": target_temperature}],
        }
        # When mutating a cook started on the device itself, the app sends
        # cookingData: null instead of an object.
        cmd_data["cookingData"] = None if probe_state.get("startClient") == "device" else {
            "dataType": "manual", "dataId": "", "dataName": "Manual cook", "dataImgUrl": "",
        }

        try:
            result = await self.async_send_command(device_id, f"{device_type}:cooking:action", cmd_data)
            if result.get("code") == "0":
                _LOGGER.debug("✅ Temperature command sent successfully")
                return True
            _LOGGER.error("❌ Failed to send temperature command: %s", result)
            return False
        except Exception as err:
            _LOGGER.error("Error sending temperature command: %s", err)
            return False

    async def async_start_cooking(
        self, device_id: str, device_type: str, probe_color: str, target_temperature: int
    ) -> bool:
        """Start a fresh cook with target temperature.
        
        Args:
            device_id: Device ID
            device_type: Device model (e.g., "WT10")
            probe_color: Probe color identifier (e.g. "probe1")
            target_temperature: Target temperature in tenths of degrees F
        
        Returns:
            True if the command was accepted by the server
        """
        cmd_data = {
            "probeColor": probe_color,
            "cookingAction": 1,
            "cookingMode": "manual",
            "cookUuid": str(uuid.uuid4()).replace("-", ""),
            "startClient": "android",
            "setParams": [{"setTemperature": target_temperature}],
            "cookingData": {"dataType": "manual", "dataId": "", "dataName": "Manual cook", "dataImgUrl": ""},
        }

        try:
            result = await self.async_send_command(device_id, f"{device_type}:cooking:action", cmd_data)
            if result.get("code") == "0":
                _LOGGER.debug("✅ Start cooking command sent successfully")
                return True
            _LOGGER.error("❌ Failed to send start cooking command: %s", result)
            return False
        except Exception as err:
            _LOGGER.error("Error sending start cooking command: %s", err)
            return False

    async def async_stop_cooking(
        self, device_id: str, device_type: str, probe_color: str
    ) -> bool:
        """Stop cooking.

        Per the real protocol, STOP can report executeResult: "success" while
        silently no-op'ing if the probe is still inserted/docked - the cook
        only actually ends once the probe is physically removed. That's
        expected device behavior, not a bug here.
        
        Args:
            device_id: Device ID
            device_type: Device model (e.g., "WT10")
            probe_color: Probe color identifier (e.g. "probe1")
        
        Returns:
            True if the command was accepted by the server
        """
        probe_state = self._get_probe_state(device_id, probe_color)
        cmd_data = {
            "probeColor": probe_color,
            "cookingAction": 2,
            "cookUuid": probe_state.get("cookUuid", ""),
        }

        try:
            result = await self.async_send_command(device_id, f"{device_type}:cooking:action", cmd_data)
            if result.get("code") == "0":
                _LOGGER.debug("✅ Stop cooking command sent successfully")
                return True
            _LOGGER.error("❌ Failed to send stop cooking command: %s", result)
            return False
        except Exception as err:
            _LOGGER.error("Error sending stop cooking command: %s", err)
            return False

    def _get_device_pub_topic(self, device_id: str) -> str | None:
        """Get the publish topic for a device from MQTT device list.
        
        Args:
            device_id: Device ID
        
        Returns:
            Publish topic string or None if not found
        """
        if not self._device_list:
            _LOGGER.warning("No MQTT device list available for pub topic detection")
            return None
        
        for device in self._device_list:
            if str(device.get("deviceId")) == str(device_id):
                # Check for pubTopics first
                pub_topics = device.get("pubTopics", [])
                if pub_topics:
                    _LOGGER.debug("Found pubTopic for device %s: %s", device_id, pub_topics[0])
                    return pub_topics[0]
                
                # Fallback: construct from subTopic pattern
                sub_topics = device.get("subTopics", [])
                if sub_topics:
                    # Format: app/WT10/216510650012434433/sub → app/WT10/216510650012434433/pub
                    sub_topic = sub_topics[0]
                    pub_topic = sub_topic.replace("/sub", "/pub")
                    _LOGGER.debug("Constructed pubTopic from subTopic for device %s: %s", device_id, pub_topic)
                    return pub_topic
                
                # Last fallback: device model pattern
                device_model = device.get("deviceModel")
                if device_model:
                    pub_topic = f"app/{device_model}/{device_id}/pub"
                    _LOGGER.debug("Constructed pubTopic from model for device %s: %s", device_id, pub_topic)
                    return pub_topic
        
        # Ultimate fallback: standard format (may not work for all models)
        fallback_topic = f"app/device/{device_id}/pub"
        _LOGGER.warning("Using fallback pubTopic for device %s: %s", device_id, fallback_topic)
        return fallback_topic

    async def async_disconnect_mqtt(self):
        """Disconnect MQTT client."""
        if self.mqtt_client:
            await self.hass.async_add_executor_job(self.mqtt_client.disconnect)
            await self.hass.async_add_executor_job(self.mqtt_client.loop_stop)
        
        # Clean up certificate files
        for file_path in self.cert_files:
            try:
                import os
                os.unlink(file_path)
            except Exception:
                pass

