# EASYTRON (Stiebel Eltron heatapp) for Home Assistant

Control the radiator thermostats and floor heating of a **Stiebel Eltron
EASYTRON Connect** base station from Home Assistant. Every heating room becomes
a thermostat. The integration talks to the base station in your own network; no
cloud is involved.

This is an unofficial project, not affiliated with Stiebel Eltron or EbV. It is
based on [siperdudeuk/easytron-homeassistant](https://github.com/siperdudeuk/easytron-homeassistant).

## Supported devices

- Base station EASYTRON Connect (`EZE`, "heatapp-Software-Zentrale"), tested
  with firmware 2.2.39533
- Everything paired with it: radiator thermostats, room sensors, floor heating
  controllers and Z-Wave repeaters

Other base stations from the heatapp! family use a similar interface and may
work, but have not been tested.

## What you can do with it

- Lower single rooms when nobody is there, or when a window is open
- Follow the weekly schedule stored in the base station and change it from Home
  Assistant, with up to three times a day
- Get a message when a thermostat loses contact or its battery runs low
- Find out how low the flow temperature of your heat pump can be

## Installation

Requires Home Assistant 2026.10 or newer.

1. Open the **Marketplace** (called HACS in older versions) and add
   `https://github.com/HndrkDrs/easytron-homeassistant` as a custom repository of
   the type **Integration**.
2. Download **EASYTRON (Stiebel Eltron heatapp)** and restart Home Assistant.
3. Open **Settings → Devices & services**. If the base station was discovered,
   select **Add** there. Otherwise select **Add integration → EASYTRON**.

Without the Marketplace, copy `custom_components/easytron` into the `custom_components`
folder of your configuration and restart.

| Field | Meaning |
|---|---|
| Host | IP address or host name of the base station. It follows a changed address if discovery works in your network. |
| Username | The user for the web page of the base station, `Expert` by default |
| Password | The password of this user |

Address and login can be changed later with **⋮ → Reconfigure**. If the base
station rejects the login, Home Assistant asks for it again. The only options are
those for the [flow temperature](#flow-temperature-advice).

## Install updates automatically

The Marketplace checks custom repositories for new versions only every two days. With the
included blueprint, a new release is installed within about ten minutes:

1. Add the integration **Feedreader** with the address
   `https://github.com/HndrkDrs/easytron-homeassistant/releases.atom`.
2. Import the blueprint:

   [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FHndrkDrs%2Feasytron-homeassistant%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Feasytron%2Fauto_update.yaml)
3. Create an automation from it. Select the feed and the update entity that the
   Marketplace created for this integration.
4. Open the Marketplace once and accept its warning. Until then it rejects
   installations by automations.

Home Assistant **restarts by itself** after an update, because new code is only
used after a restart. This can be switched off. Pre-releases and older versions
are ignored, and there is no restart if the installation failed. The code runs
unattended in your Home Assistant, so only use this with repositories you trust.

## Entities

Entries marked with ○ are disabled at first. Enable them on the device page.

**Per room**

| Entity | Meaning |
|---|---|
| Thermostat | `auto` follows the schedule, `heat` is a target set by hand, `off` is standby. The presets `comfort` and `sleep` use the day and night temperature. |
| Day temperature, night temperature | The two temperatures of the schedule |
| Start of day, start of night | Shows Monday, changes all weekdays. Breaks during the day stay. 00:00 as start of night means the end of the day. For single weekdays use the [dashboard card](#dashboard-card). |
| Target temperature | The current target as a sensor, so that Home Assistant keeps long-term statistics of it |
| Standby | Whether the room is off |
| ○ Minimum and maximum temperature | Limits for the target, read-only |

**Per device**: temperature, battery, last contact and connectivity;
○ device failure, pairing complete, Z-Wave node ID, age of the last radio message

**Base station**: heating, all rooms in standby, service mode, devices without
contact, lowest battery, system errors and a restart button; ○ values about the
Z-Wave network, and buttons for pairing and reorganizing it

A repair message appears if a battery powered device had no contact for more than
a day.

## Dashboard card

The integration brings a card that shows and edits the weekly schedule of a
room. Add it to a dashboard with **Add card → EASYTRON**, or in YAML:

```yaml
type: custom:easytron-schedule-card
entity: climate.office
title: Schedule # optional
```

Select a weekday to change its times. A tap on other weekdays or rooms copies
them. Nothing is sent to the base station before you select **Save**. If the card
is missing after an update, reload the page in the browser.

## Flow temperature advice

The colder the water for heating is, the less electricity a heat pump needs. The
integration can learn from your rooms how warm it has to be. **It only observes
and recommends, it changes nothing at the heat pump.** This is off at first.

You need the entities of your heat pump from another integration. Select them
with the gear icon (**Configure**) on the integration page:

| Option | Meaning |
|---|---|
| Observe the flow temperature | Switches everything in this section on or off |
| Flow target, outdoor temperature | Required. What the heat pump aims at for this heating circuit, and the sensor it uses for that |
| Actual flow temperature, heat pump is heating | Optional, for the number of starts and how well the target is kept |
| Setting: slope, setting: room temperature | Optional. The two settings of the heating curve. If selected, new values for them are recommended, and changes are noticed. |
| Tolerance | How far a room may stay below its target on average, 0.5 °C by default |
| Rooms without influence | Rooms that shall not decide how warm the flow gets |

These sensors are added to the base station:

| Entity | Meaning |
|---|---|
| Flow temperature advice | Collecting data, lower, keep or raise |
| Recommended flow temperature | For the current outdoor temperature. The attributes contain the current and the recommended heating curve. |
| Limiting room | The room that was furthest below its target. The attributes list all rooms. |
| Recommended slope, recommended room temperature setting | New values for the heating curve, if the settings were selected |
| Next warm-up | When the first room would have to start warming up to be warm at the start of its day. Known after three warm-ups. |
| Heat pump starts yesterday | With the hours of heating and the mean deviation from the target as attributes |

**How it learns:** The base station does not report valve positions. A room is
therefore judged once its target has not changed for four hours. If a room was too
cold on average, the flow should be warmer. If all rooms were warm enough, one
degree less is recommended, as nobody knows yet how far it can go. Follow the
advice in small steps and give it about three days after each change.

The first advice needs three days of heating, so there is none in summer. A
new slope is only recommended after a week with different outdoor temperatures.
Until then the whole curve is moved.

**Good to know**

- One room can keep the flow warm for the whole house. If the limiting room is
  always the same, its schedule, its radiator or the balancing of the heating may
  be the better place to start.
- The colder the flow, the longer rooms take to warm up after the night.
- Rooms that are off, have an open window or lost contact are not judged.
- It works best if the heat pump itself does not lower the flow at night.
- One degree in the room temperature setting is expected to move the flow by one
  degree plus the steepness of the curve. This was measured with a Stiebel Eltron
  heat pump. With other ones the recommended setting may be less exact, but it is
  corrected with the next days.

## Actions

The first two actions work with thermostats as targets. The others accept
`config_entry_id`, which is only needed with several base stations.

| Action | Fields | Meaning |
|---|---|---|
| `easytron.get_schedule` | target | Returns the times with the day temperature for every weekday |
| `easytron.set_schedule` | target, `monday` … `sunday` | Replaces the times of the given weekdays. Other weekdays stay as they are. |
| `easytron.set_room_target_temperature` | `room_id`, `temperature` | Sets the target of a room by its number. `climate.set_temperature` does the same for a thermostat. |
| `easytron.start_inclusion` | – | Allows pairing a device for about 28 seconds |
| `easytron.start_exclusion` | – | Allows unpairing a device for about 28 seconds |
| `easytron.network_heal` | – | Reorganizes the Z-Wave network, takes about 50 minutes |
| `easytron.remove_device` | `device_id` | Deletes a device from the base station without unpairing it |

Up to three times are possible per weekday, and the night temperature applies in
between. The app only uses steps of ten minutes. An empty list means the night
temperature all day, but at least one weekday needs a time. Some base stations
have a second day temperature: `type: L` selects it for a time.

## Examples

Different times on the weekend, for two rooms at once:

```yaml
actions:
  - action: easytron.set_schedule
    target:
      entity_id:
        - climate.office
        - climate.bathroom
    data:
      saturday: &weekend
        - from: "08:00"
          to: "11:30"
        - from: "17:00"
          to: "24:00"
      sunday: *weekend
```

Turn a room off while its window is open:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.office_window
    to: ["on", "off"]
    for: "00:02:00"
actions:
  - action: "climate.turn_{{ 'off' if trigger.to_state.state == 'on' else 'on' }}"
    target:
      entity_id: climate.office
```

Report a weak battery:

```yaml
triggers:
  - trigger: numeric_state
    entity_id: sensor.easytron_lowest_battery
    below: 15
actions:
  - action: persistent_notification.create
    data:
      title: Heating
      message: "Replace the battery of {{ trigger.to_state.attributes.worst_device }}"
```

## How data is updated

The integration polls the base station every two minutes, schedules and the
Z-Wave network every five minutes. After a change it reads the rooms again after
two seconds. What was learned about the flow temperature is stored every 15
minutes and deleted together with the integration.

Thermostats are battery powered. They fetch a new target when they wake up,
about every five minutes. Until then they are listed in the attribute
`waiting_for_thermostats`.

## Known limitations

- All thermostats of a room share one target.
- Standby is a single scene for all rooms. To turn one room on, the integration
  ends the scene and puts the other rooms back into standby. On a real base
  station this has only been tested with one room so far.
- After a change of the schedule the integration reads it back and reports an
  error if the base station stored something else.
- It is not known what the base station does without any time in the whole week.
  Home Assistant therefore shows such a schedule as unknown and does not write it.
- Whether a room is being heated is only shown if the base station reports it.
  The tested system did not do so yet.
- Discovery recognizes the network adapter of one known base station. Others may
  have to be added by hand.

## Troubleshooting

- **Cannot connect:** Open the address of the base station in a browser. After a
  restart it needs a few minutes until all devices are there.
- **A thermostat does not follow:** Look at *Last contact*. Without contact for
  hours, replace the battery or bring the device closer to the base station or a
  repeater.
- **Reporting a problem:** Download the diagnostics on the integration page and
  attach them to an [issue](https://github.com/HndrkDrs/easytron-homeassistant/issues).
  Login, addresses and serial numbers are removed. Names of rooms and devices
  are still included.

> [!WARNING]
> The base station also offers its Z-Wave controller on port 8083 **without a
> password**. Never make it reachable from the internet.

## Removal

1. Delete the entry under **Settings → Devices & services → EASYTRON**.
2. Remove the repository in the Marketplace and restart Home Assistant.
3. If you use it, delete the update automation and the feed.

Nothing is changed on the base station.

## Development

```
pip install -r requirements_test.txt
ruff check . && ruff format --check . && pytest --cov
```

To publish a release, raise `version` in `custom_components/easytron/manifest.json`
on `main`. GitHub creates the release as soon as all checks pass. What is known
about the interface is in [docs/api-erkenntnisse.md](docs/api-erkenntnisse.md)
(German) and [BUILD_NOTES.md](BUILD_NOTES.md).

## License

MIT, see [LICENSE](LICENSE).
