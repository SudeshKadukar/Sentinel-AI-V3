
import os
import time
import json
import uuid
import threading
import urllib.request
from pathlib import Path

import cv2
import numpy as np


ROOT = Path(
    os.getenv(
        "SENTINEL_DATA",
        str(Path(__file__).parent / "data")
    )
)

ROOT.mkdir(exist_ok=True, parents=True)


def foot(o):
    a, b, c, d = o["box"]
    return ((a + c) / 2, d)


def fall_candidate(points):
    p = np.asarray(points)

    if p.shape != (17, 3):
        return False

    if min(p[[5, 6, 11, 12], 2]) < 0.5:
        return False

    dx, dy = np.abs(
        p[[5, 6], :2].mean(0)
        - p[[11, 12], :2].mean(0)
    )

    return bool(dx > 20 and dx > 1.5 * dy)


class Rules:

    def __init__(self):
        self.last = {}
        self.streak = {}
        self.heat = np.zeros((8, 12), dtype=int)

        self.sides = {}
        self.entries = 0
        self.exits = 0

        self.stationary = {}
        self.human = {}

        self.fall_seconds = 1
        self.injury_seconds = 10
        self.immobility_seconds = 30
        self.abandoned_seconds = 30
        self.cooldown = 30

    def evaluate(self, objects, w, h, zone):

        now = time.monotonic()
        events = []
        seen = set()
        active = set()

        vehicles = [
            o for o in objects
            if o["label"] in {
                "car",
                "truck",
                "bus",
                "motorcycle",
                "bicycle"
            }
        ]

        people = [
            o for o in objects
            if o["label"] == "person"
        ]

        for o in objects:

            label = o["label"]
            key = o["track_id"]

            active.add(key)

            x, y = foot(o)
            x /= w
            y /= h

            # All-object heatmap

            row = max(0, min(7, int(y * 8)))
            col = max(0, min(11, int(x * 12)))

            self.heat[row, col] += 1

            # Entry and exit counting

            side = (
                1 if y > 0.53
                else -1 if y < 0.47
                else 0
            )

            if side:
                old_side = self.sides.get(key)

                if old_side == -1 and side == 1:
                    self.entries += 1

                if old_side == 1 and side == -1:
                    self.exits += 1

                self.sides[key] = side

            kinds = []

            # Restricted safety zone

            if zone and (
                zone[0] <= x <= zone[2]
                and zone[1] <= y <= zone[3]
            ):
                kinds.append("zone_entry")

            # Human emergency monitoring

            if label == "person":

                a, b, c, d = o["box"]

                center = (
                    (a + c) / 2 / w,
                    (b + d) / 2 / h
                )

                horizontal = bool(
                    o.get("fall_candidate")
                )

                old = self.human.get(key)

                if old is None or now - old["last"] > 3:

                    old = {
                        "center": center,
                        "still": now,
                        "horizontal": (
                            now if horizontal else None
                        ),
                        "last": now
                    }

                movement = np.hypot(
                    center[0] - old["center"][0],
                    center[1] - old["center"][1]
                )

                if movement > 0.035:
                    old["center"] = center
                    old["still"] = now

                # Possible human fall

                if horizontal:

                    if old["horizontal"] is None:
                        old["horizontal"] = now

                    horizontal_time = (
                        now - old["horizontal"]
                    )

                    if horizontal_time >= self.fall_seconds:
                        kinds.append("possible_fall")

                    # Possible injury

                    if (
                        horizontal_time >= self.injury_seconds
                        and now - old["still"] >= self.injury_seconds
                    ):
                        kinds.append("possible_injury")

                else:
                    old["horizontal"] = None

                # Prolonged immobility

                if (
                    now - old["still"]
                    >= self.immobility_seconds
                ):
                    kinds.append("prolonged_immobility")

                old["last"] = now
                self.human[key] = old

            # Person and vehicle proximity

            if label == "person":

                for vehicle in vehicles:

                    vx, vy = foot(vehicle)

                    distance = np.hypot(
                        x - vx / w,
                        y - vy / h
                    )

                    if distance < 0.12:
                        kinds.append("image_proximity")
                        break

            # Possible unattended object

            if label in {
                "backpack",
                "handbag",
                "suitcase"
            }:

                sx, sy, t = self.stationary.get(
                    key, (x, y, now)
                )

                movement = np.hypot(
                    x - sx,
                    y - sy
                )

                nearby_person = any(
                    np.hypot(
                        x - foot(person)[0] / w,
                        y - foot(person)[1] / h
                    ) < 0.15
                    for person in people
                )

                if movement > 0.025 or nearby_person:
                    sx, sy, t = x, y, now

                self.stationary[key] = (sx, sy, t)

                if (
                    not nearby_person
                    and now - t >= self.abandoned_seconds
                ):
                    kinds.append("abandoned_object")

            # Optional custom safety model detections

            normalized_label = (
                label.lower()
                .replace("-", "_")
                .replace(" ", "_")
            )

            if normalized_label in {
                "fire",
                "smoke",
                "no_helmet",
                "no_hardhat",
                "no_vest",
                "no_safety_vest"
            }:
                kinds.append(normalized_label)

            # Alert confirmation and cooldown

            for kind in set(kinds):

                event_key = (key, kind)

                seen.add(event_key)

                self.streak[event_key] = (
                    self.streak.get(event_key, 0) + 1
                )

                last_alert = self.last.get(
                    event_key, -1000
                )

                if (
                    self.streak[event_key] >= 3
                    and now - last_alert >= self.cooldown
                ):

                    self.last[event_key] = now

                    events.append((kind, o))

        # Clean expired tracking records

        self.streak = {
            k: v
            for k, v in self.streak.items()
            if k in seen
        }

        self.last = {
            k: v
            for k, v in self.last.items()
            if now - v < 300
        }

        self.human = {
            k: v
            for k, v in self.human.items()
            if now - v["last"] < 3
        }

        self.stationary = {
            k: v
            for k, v in self.stationary.items()
            if k in active
        }

        self.sides = {
            k: v
            for k, v in self.sides.items()
            if k in active
        }

        return events


# Automatic photographic evidence

def evidence(frame):

    ROOT.mkdir(
        exist_ok=True,
        parents=True
    )

    name = uuid.uuid4().hex + ".jpg"

    path = ROOT / name

    if not cv2.imwrite(str(path), frame):
        raise IOError("Evidence image saving failed")

    return name


# Emergency priority

def severity(kind):

    critical = {
        "possible_fall",
        "possible_injury",
        "fire",
        "smoke",
        "image_proximity"
    }

    high = {
        "prolonged_immobility",
        "zone_entry",
        "no_helmet",
        "no_hardhat",
        "no_vest",
        "no_safety_vest",
        "abandoned_object"
    }

    if kind in critical:
        return "critical"

    if kind in high:
        return "high"

    return "medium"


# Telegram and MQTT notifications

def notify(event):

    def send():

        kind = event.get("kind", "unknown")
        priority = severity(kind)

        # Telegram notification

        try:

            token = os.getenv("TELEGRAM_TOKEN")
            chat = os.getenv("TELEGRAM_CHAT_ID")

            if token and chat:

                message = (
                    "SENTINEL AI SAFETY ALERT\n"
                    f"Event: {kind.replace('_', ' ').title()}\n"
                    f"Priority: {priority.upper()}\n"
                    "Please investigate the incident."
                )

                body = json.dumps({
                    "chat_id": chat,
                    "text": message
                }).encode()

                url = (
                    "https://api.telegram.org/bot"
                    + token
                    + "/sendMessage"
                )

                request = urllib.request.Request(
                    url,
                    data=body,
                    headers={
                        "Content-Type": "application/json"
                    }
                )

                with urllib.request.urlopen(
                    request,
                    timeout=8
                ) as response:
                    response.read()

        except Exception as exc:
            print(
                "Telegram notification failed:",
                type(exc).__name__,
                flush=True
            )

        # MQTT notification

        try:

            host = os.getenv("MQTT_HOST")

            if host:

                import paho.mqtt.publish as publish

                auth = None

                if os.getenv("MQTT_USER"):
                    auth = {
                        "username": os.environ["MQTT_USER"],
                        "password": os.getenv(
                            "MQTT_PASSWORD", ""
                        )
                    }

                payload = dict(event)
                payload["severity"] = priority

                publish.single(
                    "sentinel/advisory",
                    json.dumps(payload),
                    hostname=host,
                    port=int(
                        os.getenv("MQTT_PORT", "1883")
                    ),
                    qos=1,
                    auth=auth
                )

        except Exception as exc:
            print(
                "MQTT notification failed:",
                type(exc).__name__,
                flush=True
            )

    if (
        os.getenv("TELEGRAM_TOKEN")
        or os.getenv("MQTT_HOST")
    ):

        threading.Thread(
            target=send,
            daemon=True
        ).start()
