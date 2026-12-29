# Build notes

`custom_components/easytron`: `api.py` is the HTTP client, `coordinator.py` polls
and writes, `schedule.py` converts switching times, `entity.py` has the base
classes, `services.py` the actions. `card.py` offers the dashboard card, which is one
file without a build step: `www/schedule-card.js`. `quality_scale.yaml` lists how the
integration meets the Home Assistant quality rules. `flow_learner.py` learns the
needed flow temperature and does not know Home Assistant, `flow_observer.py` feeds
it with the rooms and the entities of the heat pump.

## Login and signing

1. `POST /api/user/token/challenge` with `udid=web&product=stiebel-eltron`
2. `hashed = md5(password + challenge)`
3. `POST /api/user/token/response` returns the encrypted session token
4. AES-256-CBC, key `SHA256(password)`, fixed IV (see `api.py`)
5. Signed calls: sort the parameters, join them as `k=v|...|`, append the session
   token, md5 → `request_signature`. Lists are signed as `[v1,v2]` but sent as
   repeated `key[]=v`. `reqcount` counts up. After `loginRejected: true` the
   client logs in again once.

`/api/version` and `/api/ping` work without login. The serial number in
`/api/version` identifies the base station; `uniqueid` in `/api/ping` is only a
short code and used if there is no serial number.

## Polling

- `dbmodules` is required. An empty list means the base station is starting.
- `allmodules` fails while the heatapp service is starting. The known rooms are
  kept then.
- Z-Way on port 8083 is only read. Writing there desynchronizes the heatapp
  service.
- The login has to fail three times in a row before the user is asked again.
- Devices and rooms are removed after three complete updates without them.

## Flow temperature

- The curve of the heat pump is a straight line through (outdoor, flow target),
  with older samples fading. It starts anew if a setting changes.
- Every finished day gives one correction of this curve. A room that is too cold
  by `d` needs `d * (1 + ratio)` more flow, with `ratio` = (flow - room) / (room -
  outdoor), because its valve is open and it gets as much heat as it loses.
- Days that were warm enough with a warmer flow are ignored. Averaging them kept
  the advice too high in the simulation.
- `test_finds_the_lowest_flow_temperature` follows the advice in a simulated house.
  Use it to check changes of the constants.
- Controlling the heat pump is not implemented. It would need limits, a fallback
  and an earlier start of the rooms: a warmer flow alone does not help as long as
  the valves are closed at night temperature.

## Safety

`markandremovedevice` must not be used. It also removes the device from the
radio network, and the base station needs a restart to recover. Only
`removedevice` is used.

## Open

- Setting the maximum temperature: no request known. The minimum follows the
  night temperature.
- `climate` uses `current_temperature` and similar properties, which Home
  Assistant replaces by `native_*` until 2027.11. The new names do not exist in
  2026.10 yet.
