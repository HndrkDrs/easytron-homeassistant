"""Constants for the EASYTRON integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "easytron"
MANUFACTURER = "Stiebel Eltron"
MODEL = "EASYTRON heatapp Zentrale"

DEFAULT_USERNAME = "Expert"

# Options for observing the flow temperature
CONF_OBSERVE_FLOW = "observe_flow"
CONF_FLOW_TARGET = "flow_target"
CONF_OUTDOOR = "outdoor_temperature"
CONF_FLOW_TEMPERATURE = "flow_temperature"
CONF_HEATING = "heating_active"
CONF_CURVE_SLOPE = "curve_slope"
CONF_ROOM_SETPOINT = "room_setpoint"
CONF_EXCLUDED_ROOMS = "excluded_rooms"
CONF_TOLERANCE = "tolerance"
DEFAULT_TOLERANCE = 0.5

UPDATE_INTERVAL = timedelta(minutes=2)
# Schedules, version and the Z-Wave mesh change rarely.
SLOW_UPDATE_INTERVAL = timedelta(minutes=5)
VERSION_UPDATE_INTERVAL = timedelta(minutes=15)

# A device is "offline" after this long without contact ...
OFFLINE_THRESHOLD = timedelta(hours=1)
# ... and needs attention after this long.
SILENT_THRESHOLD = timedelta(days=1)
# A device or room is gone after being missing in this many complete updates.
STALE_UPDATES = 3
# The login may fail while the base station starts up.
MAX_AUTH_FAILURES = 3

# Device types reported by dbmodules
TYPE_SENSOR = "sensor"
TYPE_THERMOSTAT = "thermostat"
TYPE_REPEATER = "repeater_bare"
BATTERY_TYPES = frozenset({TYPE_SENSOR, TYPE_THERMOSTAT})

# change_mode values of /api/room/settemperature
CHANGE_TARGET = 0
CHANGE_NIGHT = 1
CHANGE_DAY = 2

# roomstatus codes from /api/room/list, as named in the heatapp app.
# A code is a state (1-18) plus an offset for what the room is doing:
#   41-58 heating, 81-98 cooling, 121-138 neither ("static").
# 99 is a fault in the room and says nothing about its state.
ROOMSTATUS_FAULT = 99
ROOMSTATUS_HEATING_OFFSET = 40
ROOMSTATUS_COOLING_OFFSET = 80
ROOMSTATUS_OFFSETS = (0, ROOMSTATUS_HEATING_OFFSET, ROOMSTATUS_COOLING_OFFSET, 120)
ROOMSTATE_LAST = 18

ROOMSTATE_WINDOW_OPEN = 18
# automatic day / night, day / night, automatic day 2
ROOMSTATES_SCHEDULE = frozenset({1, 2, 4, 5, 14})
# "magic wand": the target was changed by hand
ROOMSTATES_MANUAL = frozenset({11})
ROOMSTATE_STANDBY = 12
# standby and summer operation: the room is not heated
ROOMSTATES_OFF = frozenset({ROOMSTATE_STANDBY, 17})
