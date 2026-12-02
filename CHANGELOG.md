# Changelog

All notable changes to this project will be documented in this file.

## [1.5.1] - 2026-12-02

### Fix: commands from Home Assistant never reached the thermometer

#### Problem
- Setting a target temperature (or starting/stopping a cook) from Home Assistant did nothing on the device. The log then filled with "Unexpected MQTT disconnection: 7", repeating every ~1.5 s.
- The MQTT certificate issued to the integration can only subscribe. The broker disconnects the client as soon as it publishes anything, so every command triggered the disconnect loop.

#### Fix
- Commands are now sent through the REST endpoint `POST /app/command/send`, like the official app. MQTT is used only to receive status updates and command receipts.
- Changing the target temperature of a running cook reuses that cook's `cookUuid`.
- `probeColor` is now `probe1`, `probe2`, etc. (was `bright`/`dark`).
- Maximum target temperature is now 212 °F (100 °C), the limit enforced by the server.
- Status updates reach Home Assistant faster (refresh debounce lowered from 10 s to 1 s).
- Fixes [Issue #12](https://github.com/djiesr/ThermoMaven-ha/issues/12) and the write-triggered case of [Issue #8](https://github.com/djiesr/ThermoMaven-ha/issues/8). Thanks @Grey-Lancaster ([PR #13](https://github.com/djiesr/ThermoMaven-ha/pull/13)).

### Fix: Celsius target temperature landed slightly below the requested value
- The device only keeps whole degrees Fahrenheit and dropped the decimal: 62 °C (143.6 °F) was stored as 143 °F (61.7 °C).
- The target is now rounded to the nearest whole °F before sending: 62 °C is stored as 144 °F (62.2 °C). Fahrenheit users are not affected.

### Fix: deprecated climate temperature properties
- The climate entity now uses the native temperature properties, removing the warnings about Home Assistant 2027.11. Thanks @PESHian ([PR #10](https://github.com/djiesr/ThermoMaven-ha/pull/10)).

#### Tested
- ThermoMaven G1 (WT10), Home Assistant 2026.11, in Celsius: target temperature changes from 0 to 100 °C were applied on the device, with no MQTT disconnection.

## [1.5.0] - 2026-11-23

### Fix: per-probe area and ambient sensors

#### Problem
- Area (zones 1-5) and ambient temperature sensors were created once per device and always read probe 1. On multi-probe devices (G2, P2, G4, P4), data from probes 2-4 was ignored, and all these sensors went unknown when probe 1 was docked.

#### Fix
- One set of five area sensors and one ambient sensor per probe. A docked probe only affects its own sensors.
- Fixes [Issue #5](https://github.com/djiesr/ThermoMaven-ha/issues/5) and [Issue #6](https://github.com/djiesr/ThermoMaven-ha/issues/6). Thanks @solidcitizen ([PR #7](https://github.com/djiesr/ThermoMaven-ha/pull/7)).

#### Breaking change
Entity IDs changed. Update your automations and dashboards:
- `sensor.thermomaven_<device>_area_N_*` -> `sensor.thermomaven_<device>_probe_P_area_N_*`
- `sensor.thermomaven_<device>_ambient` -> `sensor.thermomaven_<device>_probe_P_ambient_temperature`

#### Known limitation
- Target temperature and cook time/mode/state sensors still read probe 1 only.

## [1.4.9] - 2026-03-14 🌍

### 🐛 Fix MQTT broker for European countries (UK, FR, DE, etc.)

#### Problem
- In Europe (e.g. UK), MQTT failed with "Unexpected MQTT disconnection: 7".
- The API correctly used the European server (`.de`), but the MQTT broker was chosen from the `clientId` region code (e.g. "UK", "FR"). `MQTT_BROKERS` only has keys "US" and "EU", so European country codes fell back to the **US** broker while the certificate from the European API is for the **EU** broker → connection refused.

#### Fix
- Map any European country code from `clientId` (UK, FR, DE, AT, etc.) to the **EU** broker using `EUROPEAN_COUNTRIES`.
- Non-European regions (US, CA, AU, NZ, ZA) keep using the US broker (unchanged).

#### Impact
- ✅ UK and all European users: MQTT now connects to the correct EU broker.
- ✅ US/CA/AU/NZ: no change (still US broker).
- Fixes [Issue #3](https://github.com/djiesr/ThermoMaven-ha/issues/3).

## [1.4.7] - 2026-03-13

### 🐛 Fix « indisponible » après connexion (Beta)

#### Problème
- Entités (températures, batterie, etc.) passaient en **indisponible** quelques secondes après la connexion.
- Logs : `Cannot update device None: device_id=None, devices=1` et `No lastStatusCmd in device data!`.

#### Corrections
- **Liste d’appareils préservée :** `_latest_mqtt_data` n’est plus écrasé par les messages `status:report` ; seuls les messages `user:device:list` mettent à jour la liste. Les rapports de température sont stockés dans un cache par `device_id` (`_device_status_reports`) et rattachés aux appareils à chaque refresh du coordinateur.
- **deviceId dans status:report :** recherche à la racine, puis dans `cmdData`, puis extraction depuis le topic MQTT si besoin.
- **Cas 1 appareil sans deviceId :** si l’API ne renvoie qu’un appareil sans `deviceId` et qu’un seul rapport est reçu, association automatique pour garder les entités disponibles.

#### Fichiers modifiés
- `thermomaven_api.py` : cache `_device_status_reports`, condition sur `_latest_mqtt_data`, fallback deviceId.
- `__init__.py` : enrichissement des devices avec `lastStatusCmd` depuis le cache après déduplication.

## [1.4.6] - 2025-02-14 🌍

### 🌍 European API Server Fix

#### API Endpoint Alignment with Official App
- **Fixed European API URL** to match ThermoMaven official app
  - Changed from: `api-de.iot.thermomaven.com`
  - Changed to: `api.iot.thermomaven.de`
  
- **Why this matters:**
  - The official ThermoMaven app uses `api.iot.thermomaven.de` for European countries
  - Ensures compatibility for users in Europe (France, Germany, UK, etc.)
  - Fixes potential connection issues reported outside North America

- **Affected regions:** All European countries (AT, BE, BG, CH, CZ, DE, DK, ES, FI, FR, HU, IE, IS, IT, LU, NL, NO, PL, PT, RO, RS, SE, SK, TR, UK)

#### User Impact
- ✅ European users: Improved connection reliability
- ✅ Alignment with app's regional architecture
- ✅ No changes for US/CA/AU/NZ (still using api.iot.thermomaven.com)

## [1.4.5] - 2025-01-19 🌍

### 🌍 Documentation & Translations

#### README Improvements
- **Translated README to English**
  - Professional English documentation
  - Better international accessibility
  - Clear installation and configuration steps
  
- **Added Roadmap section**
  - Future features planned for v1.5.0
  - Target Temperature sync, Cook Time control, Cooking Mode management
  - Community-driven development goals

#### Climate Translation Fix
- **Fixed climate entity translations**
  - Added `_attr_translation_key` to all climate entities
  - Climate names now properly translated based on HA language
  - Works with all 6 supported languages (EN, FR, ES, PT, DE, ZH)
  
- **Translation keys:**
  - `probe_1_control`, `probe_2_control`, etc.
  - Consistent with sensor naming convention

#### User Experience
- ✅ All entities display in user's language
- ✅ Professional English documentation
- ✅ Clear future development plan
- ✅ Better international support

## [1.4.4] - 2025-01-19 🐛

### 🐛 Critical Fixes

#### Climate Temperature Persistence
- **Fixed target temperature not persisting**
  - Temperature was reverting immediately after being set
  - Coordinator refresh was overwriting user input before device confirmation
  
- **Solution implemented:**
  - Added local temperature cache (`_target_temperature_override`)
  - Temperature updates instantly in UI
  - MQTT command sent in background
  - Smart cache clearing when device confirms (±0.5°F tolerance)
  
#### API Flooding Prevention ⚡
- **CRITICAL: Stopped flooding API with continuous requests**
  - API was being called every few seconds unnecessarily
  - Now API is called ONLY when needed:
    * First startup (initial device discovery)
    * Manual sync via `thermomaven.sync_devices` service
    * MQTT first connection
  
- **Performance improvements:**
  - ✅ Reduced API calls by ~95%
  - ✅ MQTT handles all real-time updates automatically
  - ✅ No more forced coordinator refresh after climate commands
  - ✅ Added `_ever_had_devices` flag to prevent repeated syncs
  - ✅ Climate entities rely on MQTT confirmation instead of polling
  
- **User experience:**
  - ✅ Faster response times
  - ✅ Less server load
  - ✅ More reliable MQTT updates
  - ✅ Smoother climate control

## [1.4.1] - 2025-01-19 🔧

### 🔧 HACS & Documentation Improvements

#### HACS Compatibility
- **Fixed `.hacs.json` configuration**
  - Removed deprecated `default_branch: release`
  - Now uses `main` branch correctly
  - Better version detection in HACS
  - Fixed version format for HACS compatibility

#### Documentation
- **Simplified README**
  - Focused on Home Assistant users
  - Clear installation steps (HACS + Manual)
  - Detailed configuration process
  - Complete entity list and examples
  - Practical Lovelace cards and automations
  - Troubleshooting guide for common issues
  
- Removed technical Python client details
- Better focus on Home Assistant usage

#### All v1.4.0 Features Included
- Climate control entities
- Temperature control via MQTT
- Start/stop cooking sessions
- HVAC and Preset modes

## [1.4.0] - 2025-01-19 🎉

### 🎛️ NEW FEATURE - Climate Control

#### ✨ Climate Entities Added!
- **Full temperature control via MQTT**
  - Set target temperature for each probe
  - Start/stop cooking sessions
  - View current and target temperatures in one entity
  - Preset modes for cooking states

#### 🌡️ Climate Features
- **Climate entity for each probe**:
  - `climate.thermomaven_[device]_probe_1_control`
  - `climate.thermomaven_[device]_probe_2_control`
  - Additional probes for 4-probe models
  
- **Control capabilities**:
  - Set target temperature (32°F - 572°F / 0°C - 300°C)
  - Turn on/off (start/stop cooking)
  - HVAC modes: Off, Heat, Auto
  - Preset modes: Cooking, Ready, Resting, Remove
  
- **Real-time MQTT commands**:
  - Commands published via MQTT to device
  - Automatic topic detection from device list
  - Fallback to standard topic format
  
#### 🔧 Technical Implementation
- **New API methods**:
  - `async_set_probe_temperature()` - Modify target temperature
  - `async_start_cooking()` - Start cooking with target temp
  - `async_stop_cooking()` - Stop/pause cooking
  - `_get_device_pub_topic()` - Auto-detect publish topics

- **MQTT command structure**:
  - Command type: `WT:probe:control`
  - Cooking actions: 1=start, 2=stop, 3=modify
  - Temperature in tenths of degrees F (e.g., 650 = 65.0°F)
  - Probe color detection (bright/dark)

#### 🌍 Translations
- Added climate entity translations in 6 languages
- Consistent naming with sensor entities

## [1.3.0] - 2025-01-18 🎉

### 🏆 MAJOR UPDATE - Reload/Restart Fix

#### ✅ RELOAD NOW WORKS!
- **Complete fix for reload/restart issues**
  - Existing sensors properly refresh after reload
  - Forces coordinator refresh with 0.5s delay for entity registration
  - All sensors update with latest temperature data
  - **NO MORE "Unavailable" after reload!** ✅

#### 🔧 Technical Improvements
- **Optimized startup sequence**:
  1. Login API
  2. Create Coordinator
  3. Setup MQTT (BEFORE first refresh)
  4. Wait actively for MQTT device list (max 10s)
  5. First data refresh with complete data
  6. Create sensors with correct deviceId
  
- **MQTT synchronization enhanced**:
  - Active waiting mechanism for MQTT device list
  - Flag system to track when device list is received
  - Timeout protection (10s) if MQTT is slow
  - Prevents sensor creation with incomplete data

- **Coordinator refresh timing optimized**:
  - Entities fully registered before refresh triggered
  - Proper async handling for entity updates
  - Forces listener update after reload

#### 📊 Complete Sensor Suite
- **17 sensors per thermometer** working perfectly:
  - 5 area temperature sensors (Tip → Handle)
  - Ambient & target temperature
  - 3 cooking time sensors (total, current, remaining)
  - Cooking mode & state
  - Device battery & probe battery
  - WiFi signal strength (RSSI)

- **Real-time MQTT updates** fully functional
- **Temperature, battery, cooking time** - all working!

#### 🌍 Multi-Language Support
- **6 languages fully supported**:
  - 🇬🇧 English (en) - default
  - 🇫🇷 French (fr) - complete translation
  - 🇪🇸 Spanish (es) - complete translation
  - 🇵🇹 Portuguese (pt) - complete translation
  - 🇩🇪 German (de) - complete translation
  - 🇨🇳 Chinese Simplified (zh-Hans) - complete translation

- **Translation system** for all sensor names and states
- **Automatic language detection** from Home Assistant

#### ⚡ Performance Improvements
- **Smart API caching**: API called only every 5 minutes instead of every 10 seconds (98% reduction)
- **MQTT as primary data source** for real-time updates
- **Intelligent device merging** between API and MQTT data
- **Persistent cache system** for device mappings

#### 🔧 Bug Fixes
- Fixed sensor duplication issue during integration reloads
- Fixed MQTT updates not applying to sensors after restart
- Fixed "unavailable" sensor states after reload
- Fixed device ID mismatch between API and MQTT
- Improved device name matching for shared devices
- Fixed MQTT timeout issues on slow connections
- Fixed duplicate entity errors on reload

#### 📚 Documentation
- Added `ARCHITECTURE.md` with technical architecture
- Added `DIAGNOSTIC_GUIDE.md` with troubleshooting steps
- Added `STARTUP_SEQUENCE.md` with detailed startup flow
- Added `TRANSLATIONS.md` with translation guide
- Updated `README.md` with new features
- Comprehensive changelog with version history

---

## [1.2.9] - 2025-01-18

### 🔧 Fixed
- **Critical: Existing sensors not updating after reload**
  - Force coordinator listeners update
  - After reload, existing sensors weren't being notified of new data
  - Added `coordinator.async_update_listeners()` to force entity refresh
  - Existing sensors now update immediately after reload
  - Fixes "Unavailable" state on reload ✅

### 🔍 Enhanced Logging
- Added sensor setup diagnostics
- Shows when entities already exist vs newly created
- Device IDs in coordinator now logged for troubleshooting

---

## [1.2.8] - 2025-01-18

### 🔧 Fixed
- **Critical: MQTT reload timeout**
  - Fixed integration reload not receiving device list
  - Detects if MQTT is already running (reload case)
  - Forces fresh `user:device:list` request on reload
  - Prevents 10-second timeout waiting for device list
  - Sensors now work immediately after reload ✅

### 📊 Result
- ✅ First add: Works perfectly with temperature display
- ✅ Reload: Now gets fresh device list, no timeout
- ✅ Sensors functional in both scenarios

---

## [1.2.7] - 2025-01-18

### 🔧 Fixed
- **Critical: Syntax errors**: Fixed indentation errors
  - Fixed `SyntaxError` in `__init__.py` line 136
  - Fixed `IndentationError` in `thermomaven_api.py` line 141
  
### 🧹 Improved
- **Logs cleaned up**: Reduced verbosity significantly
  - API JSON responses moved to DEBUG level
  - Compact temperature updates: `✅ Temperature updated: Device = 82.2°F (27.9°C)`
  - Final result shows `lastStatusCmd` presence: `[True]` or `[False]`
  - Sensors warn only when data is missing

### 📊 Enhanced
- Serial number format: `WTA0CC30A14A6B2ESA | MQTT: 216510650012434433`

---

## [1.2.6] - 2025-01-18

### 🔧 Fixed
- **DeviceInfo parameter error**: Removed invalid `serial_mqtt` parameter
  - Fixed `TypeError: unexpected keyword argument 'serial_mqtt'`
  - Serial number now shows: `SN | MQTT: device_id` format
  - Both identifiers visible in single field

---

## [1.2.5] - 2025-01-18

### 🔧 Fixed
- **Critical: Sensor values not populating**
  - Force coordinator refresh after sensor creation
  - Sensors now immediately show values instead of "Unavailable"
  - `native_value` is called right after entity registration
  - Temperature data properly loaded on first display

### 🔍 Improved  
- **Diagnostic information enhanced**
  - Serial number now shows both physical SN and MQTT ID
  - Format: `WTA0CC30A14A6B2ESA (MQTT ID: 216510650012434433)`
  - Easier troubleshooting with both identifiers visible
  - API Share ID visible in attributes

### 📝 Result
- ✅ Sensors show temperature immediately after creation
- ✅ No more "Unavailable" state on initial load
- ✅ Diagnostic info clearly visible in device page

---

## [1.2.4] - 2025-01-18

### 🔧 Fixed
- **Critical: MQTT device list validation**
  - Fixed integration reload/restart issues
  - MQTT flag now resets properly on each setup
  - Wait function validates that `user:device:list` is received (not just `status:report`)
  - Device deduplication prevents duplicate entities
  - Fixes "unique ID already exists" errors on reload

### 🐛 Bug Fixes
- Fixed duplicate device entries in coordinator data
- Fixed MQTT wait returning immediately with stale data
- Proper cmdType validation in wait loop

### 🎯 Result
- ✅ Clean reload without duplicate entities
- ✅ Sensors created only once with correct deviceId
- ✅ MQTT updates work immediately after reload

---

## [1.2.3] - 2025-01-18

### ✨ Added
- **Device diagnostic information**
  - Serial number now visible in device page
  - Configuration URL added (links to ThermoMaven app)
  - Suggested area (Kitchen) for new devices

### 🔍 Improved
- **Battery sensor diagnostics**
  - Now shows detailed diagnostic info in attributes:
    - `mqtt_device_id`: MQTT identifier used for real-time updates
    - `api_share_id`: API share identifier if device is shared
    - `device_serial`: Physical serial number
    - `from_user`: User who shared the device
    - `share_status`: Sharing status
  - Centralized `DeviceInfo` creation for consistency
  - Better device information display in Home Assistant UI

### 📚 Documentation
- Added `DIAGNOSTIC_GUIDE.md` with troubleshooting steps
- Detailed explanation of all diagnostic attributes
- Common problems and solutions

---

## [1.2.2] - 2025-01-18

### 🔧 Fixed
- **MQTT synchronization at startup**
  - Integration now waits for MQTT device list before creating sensors
  - Added active waiting mechanism for MQTT device list (max 10 seconds)
  - MQTT setup moved before first data refresh
  - Flag system to track when MQTT device list is received
  - Prevents sensor creation with incomplete data
  - Ensures sensors are always created with correct `deviceId`

### 🚀 Improved
- Startup sequence optimized: MQTT → Wait → Refresh → Create sensors
- Better logging for MQTT readiness state
- Timeout protection (10s) if MQTT is slow to respond

---

## [1.2.1] - 2025-01-18

### 🔧 Fixed
- **Device persistence after restart**
  - Added intelligent caching system to preserve merged device data
  - Devices now maintain their `deviceId` mapping after Home Assistant restart
  - MQTT updates continue to work correctly after reboot
  - Cache stores device mappings by both name and ID for reliability
  - Automatic restoration of `deviceId` for shared devices on startup

### 🚀 Improved
- Better logging for cache operations
- More resilient device matching after restarts

---

## [1.2.0] - 2025-01-18

### ✨ Added
- **17 sensors per device** (up from 2):
  - 🌡️ **5 Area Temperature sensors** (Tip, Area 2-4, Handle)
  - 🌡️ **Ambient Temperature sensor**
  - 🌡️ **Target Temperature sensor**
  - ⏱️ **3 Cooking Time sensors** (Total, Current, Remaining)
  - 🔋 **Probe Battery sensor** (separate from device battery)
  - 📡 **Cooking Mode sensor** (smart, manual, etc.)
  - 📡 **Cooking State sensor** (cooking, charged, charging, idle, standby)
  - 📶 **WiFi Signal sensor** (RSSI in dBm)

- **🌍 Multi-language support**:
  - English (en) - default
  - French (fr) - complete translation
  - Spanish (es) - complete translation
  - Portuguese (pt) - complete translation
  - German (de) - complete translation
  - Chinese Simplified (zh-Hans) - complete translation
  - Translation system for all sensor names and states

- **⚡ Performance improvements**:
  - Smart API caching (API called only every 5 minutes instead of every 10 seconds)
  - MQTT as primary data source for real-time updates
  - Intelligent device merging between API and MQTT data

### 🔧 Fixed
- Fixed sensor duplication issue during integration reloads
- Fixed MQTT updates not applying to sensors
- Fixed "unavailable" sensor states
- Fixed device ID mismatch between API and MQTT
- Improved device name matching for shared devices

### 🏗️ Changed
- Area temperature labels improved: "Area 1 Tip" and "Area 5 Handle"
- Cooking State now uses Home Assistant translation system
- Better logging for debugging API and MQTT data flow
- Entity registry used for persistent device tracking

### 📚 Documentation
- Added `TRANSLATIONS.md` with translation guide
- Updated `README.md` with new features
- Added comprehensive changelog

---

## [1.1.5] - Previous Version

### Features
- Basic temperature and battery monitoring
- MQTT support
- Multi-region support (US, EU, Canada)

---

## Version History Summary

- **1.3.0**: 🎉 Major update - Reload fix + complete sensor suite + multi-language
- **1.2.x**: Bug fixes for reload/restart issues and MQTT synchronization
- **1.2.0**: Major update with 15+ new sensors and translations
- **1.1.5**: Bug fixes and region improvements
- **1.1.3-1.1.4**: Region handling improvements
- **1.1.2**: Working MQTT support (US only)
- **1.1.0-1.1.1**: Initial releases

---

## Upgrade Notes

### Upgrading to 1.3.0
- **No breaking changes**
- New sensors will appear automatically
- Translation will apply based on your Home Assistant language
- If sensors show "Unavailable" after upgrade, simply **reload the integration**

### Configuration Changes
- No configuration changes required
- Existing devices will continue to work
- New sensors are added automatically

