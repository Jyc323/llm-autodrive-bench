"""A minimal stand-in for the `carla` module: enough API surface to run CarlaSim's code paths
(spawning, sensors, ticking, metrics, scenarios) without a server. Physics is a crude point mass.
It catches typos and wrong call shapes; it says nothing about real CARLA behaviour."""

import math
import types

import numpy as np


class Vector3D:
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.x, self.y, self.z = x, y, z


class Location(Vector3D):
    def __add__(self, o):
        return Location(self.x + o.x, self.y + o.y, self.z + o.z)

    def distance(self, o):
        return math.sqrt((self.x - o.x) ** 2 + (self.y - o.y) ** 2 + (self.z - o.z) ** 2)


class Rotation:
    def __init__(self, pitch=0.0, yaw=0.0, roll=0.0):
        self.pitch, self.yaw, self.roll = pitch, yaw, roll


class Transform:
    def __init__(self, location=None, rotation=None):
        self.location, self.rotation = location or Location(), rotation or Rotation()

    def get_forward_vector(self):
        r = math.radians(self.rotation.yaw)
        return Vector3D(math.cos(r), math.sin(r), 0)

    def get_right_vector(self):
        r = math.radians(self.rotation.yaw)
        return Vector3D(-math.sin(r), math.cos(r), 0)


class VehicleControl:
    def __init__(self, throttle=0.0, steer=0.0, brake=0.0, hand_brake=False, manual_gear_shift=False):
        self.throttle, self.steer, self.brake = throttle, steer, brake


class WalkerControl:
    def __init__(self, direction=None, speed=0.0):
        self.direction, self.speed = direction or Vector3D(), speed


class _Weather:
    def __init__(self):
        self.sun_altitude_angle = self.precipitation = self.precipitation_deposits = self.wetness = self.fog_density = 0


WeatherParameters = types.SimpleNamespace(ClearNoon=_Weather(), HardRainNoon=_Weather(), HardRainNight=_Weather())
LaneType = types.SimpleNamespace(Driving=1, Sidewalk=2, Parking=3, Shoulder=4)
TrafficLightState = types.SimpleNamespace(Red="Red", Yellow="Yellow", Green="Green")


class Waypoint:
    """Lanes are straight lines along +x at y = 0, 20, 40 ..., with a fork every 150 m."""

    def __init__(self, x, y):
        self.transform = Transform(Location(x, y, 0), Rotation(yaw=0))
        self.lane_width = 3.5
        self.is_junction = False
        self.lane_type = 1
        self.lane_id = -1

    def get_left_lane(self):
        return None

    def get_right_lane(self):
        if self.lane_type == 1:
            w = Waypoint(self.transform.location.x, self.transform.location.y + 3.0)
            w.lane_type = 3
            return w
        if self.lane_type == 3:
            w = Waypoint(self.transform.location.x, self.transform.location.y + 3.0)
            w.lane_type = 2
            return w
        return None

    def next(self, d):
        x, y = self.transform.location.x + d, self.transform.location.y
        if int(x) % 150 == 0 and int(x) > 0:
            return [Waypoint(x, y), Waypoint(x, y)]
        return [Waypoint(x, y)]


class Map:
    name = "Carla/Maps/Town10HD_Opt"

    def get_spawn_points(self):
        return [Transform(Location(10.0 + 7 * i, 20.0 * (i % 4), 0)) for i in range(20)]

    def generate_waypoints(self, d):
        return [Waypoint(x, y) for y in (0.0, 20.0, 40.0) for x in range(0, 600, int(d))]

    def get_waypoint(self, loc, project_to_road=True, lane_type=None):
        return Waypoint(loc.x, round(loc.y / 20.0) * 20.0)  # always the driving lane


class Image:
    def __init__(self, w, h, frame, t):
        self.width, self.height, self.frame, self.timestamp = w, h, frame, t
        self.raw_data = np.full((h, w, 4), 128, dtype=np.uint8).tobytes()


class Actor:
    _next = 1

    def __init__(self, world, bp, tf, parent=None):
        self.world, self.type_id, self.parent = world, bp.id, parent
        self.id = Actor._next
        Actor._next += 1
        self.tf = Transform(Location(tf.location.x, tf.location.y, tf.location.z), Rotation(yaw=tf.rotation.yaw))
        self.v, self.ctrl, self.cb, self.attrs = 0.0, VehicleControl(), None, bp.attrs
        self.attributes = dict(bp.attrs)

    def get_transform(self):
        return self.tf

    def get_location(self):
        return self.tf.location

    def get_velocity(self):
        f = self.tf.get_forward_vector()
        return Vector3D(f.x * self.v, f.y * self.v, 0)

    def apply_control(self, c):
        self.ctrl = c

    def set_transform(self, tf):
        self.tf = tf

    def listen(self, cb):
        self.cb = cb

    def stop(self):
        self.cb = None

    def destroy(self):
        self.world.actors = [a for a in self.world.actors if a is not self]

    def set_simulate_physics(self, b):
        self.physics = b

    def is_at_traffic_light(self):
        return getattr(self, "_tl", None) is not None

    def get_traffic_light(self):
        return getattr(self, "_tl", None)

    def get_speed_limit(self):
        return 30.0

    def get_physics_control(self):
        return types.SimpleNamespace(wheels=[types.SimpleNamespace(max_steer_angle=70.0)])

    def step(self, dt):
        c = self.ctrl
        if isinstance(c, VehicleControl):
            self.v = max(0.0, self.v + (c.throttle * 4 - c.brake * 8) * dt - 0.05 * dt)
            self.tf.rotation.yaw += c.steer * self.v * 6 * dt
            f = self.tf.get_forward_vector()
            self.tf.location = self.tf.location + Location(f.x * self.v * dt, f.y * self.v * dt, 0)
        elif isinstance(c, WalkerControl):
            d = c.direction
            self.tf.location = self.tf.location + Location(d.x * c.speed * dt, d.y * c.speed * dt, 0)


class Blueprint:
    def __init__(self, id_):
        self.id, self.attrs = id_, {}

    def set_attribute(self, k, v):
        self.attrs[k] = v

    def has_attribute(self, k):
        return k in ("role_name", "is_invincible")

    def get_attribute(self, k):
        return types.SimpleNamespace(recommended_values=["0,0,0"]) if k == "color" else "4"


class Library:
    ids = ["vehicle.tesla.model3", "vehicle.mercedes.sprinter", "vehicle.audi.a2", "walker.pedestrian.0001",
           "sensor.camera.rgb", "sensor.other.collision", "sensor.other.lane_invasion"]

    def find(self, i):
        return Blueprint(i)

    def filter(self, pat):
        pre = pat.rstrip("*")
        return [Blueprint(i) for i in self.ids if i.startswith(pre) and (pat.endswith("*") or i == pat)]


class Settings:
    synchronous_mode, fixed_delta_seconds = False, None


class ActorList(list):
    def filter(self, pat):
        pre = pat.rstrip("*")
        return ActorList(a for a in self if a.type_id.startswith(pre))


class World:
    def __init__(self):
        self.map, self.t, self.frame, self.actors = Map(), 0.0, 0, []
        self.settings = Settings()

    def get_map(self):
        return self.map

    def get_settings(self):
        return self.settings

    def apply_settings(self, s):
        self.settings = s

    def set_weather(self, w):
        pass

    def get_blueprint_library(self):
        return Library()

    def spawn_actor(self, bp, tf, attach_to=None):
        a = Actor(self, bp, tf, attach_to)
        self.actors.append(a)
        return a

    try_spawn_actor = spawn_actor

    def get_actors(self, ids=None):
        return ActorList(a for a in self.actors if ids is None or a.id in ids)

    def get_traffic_lights_from_waypoint(self, wp, d):
        return []

    def get_snapshot(self):
        return types.SimpleNamespace(timestamp=types.SimpleNamespace(elapsed_seconds=self.t))

    def tick(self):
        dt = self.settings.fixed_delta_seconds or 0.05
        self.t += dt
        self.frame += 1
        for a in self.actors:
            if a.parent is None:
                a.step(dt)
        for a in self.actors:
            every = 2 if a.attrs.get("sensor_tick") else 1  # like CARLA: sensor_tick 0 = every tick
            if a.cb and a.type_id == "sensor.camera.rgb" and self.frame % every == 0:
                a.cb(Image(int(a.attrs["image_size_x"]), int(a.attrs["image_size_y"]), self.frame, self.t))
        return self.frame


class TrafficManager:
    def set_synchronous_mode(self, b): pass
    def set_random_device_seed(self, s): pass
    def get_port(self): return 8000
    def vehicle_percentage_speed_difference(self, a, p): pass
    def distance_to_leading_vehicle(self, a, d): pass


class Client:
    def __init__(self, host, port):
        self.world = World()

    def set_timeout(self, t): pass
    def get_world(self): return self.world
    def load_world(self, name): return self.world
    def reload_world(self, reset_settings=True):
        self.world.actors = []
        return self.world
    def get_available_maps(self): return ["/Game/Carla/Maps/Town10HD_Opt"]
    def get_trafficmanager(self, port): return TrafficManager()
    def start_recorder(self, f, b): pass
    def stop_recorder(self): pass
    def get_server_version(self): return "fake"
    def set_replayer_time_factor(self, f): pass
    def stop_replayer(self, keep): pass

    def replay_file(self, name, start, duration, follow_id, replay_sensors=False):
        bp = Blueprint("vehicle.tesla.model3"); bp.set_attribute("role_name", "hero")
        hero = self.world.spawn_actor(bp, Transform(Location(0, 0, 0)))
        hero.ctrl = VehicleControl(throttle=0.5)
        self.world.spawn_actor(Blueprint("walker.pedestrian.0001"), Transform(Location(30, 4, 0)))
        return "ok"
    def get_client_version(self): return "fake"

    def apply_batch_sync(self, cmds, tick=False):
        out = []
        for c in cmds:
            if isinstance(c, _Spawn):
                a = self.world.spawn_actor(c.bp, c.tf)
                out.append(types.SimpleNamespace(error="", actor_id=a.id))
            else:
                self.world.actors = [a for a in self.world.actors if a.id != c.id]
                out.append(types.SimpleNamespace(error="", actor_id=c.id))
        return out


class _Spawn:
    def __init__(self, bp, tf):
        self.bp, self.tf = bp, tf

    def then(self, other):
        return self


class _Destroy:
    def __init__(self, i):
        self.id = i


command = types.SimpleNamespace(SpawnActor=_Spawn, DestroyActor=_Destroy, FutureActor=None,
                                SetAutopilot=lambda *a: None)
