"""Read the private Drive chart archive through the authenticated Apps Script web app."""

import base64
import binascii
import json
import os
from functools import lru_cache
from time import monotonic
from urllib.request import Request, urlopen


class DriveError(Exception):
    pass


def configured():
    return bool(os.environ.get("ANALOG_APPS_SCRIPT_URL"))


def _call(action, **parameters):
    url = os.environ.get("ANALOG_APPS_SCRIPT_URL", "")
    key = os.environ.get("ANALOG_APPS_SCRIPT_KEY", "")
    if not url.startswith("https://script.google.com/") or not key:
        raise DriveError("Apps Script URL or key is missing")
    body = json.dumps({"key": key, "action": action, **parameters}).encode()
    request = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=18) as response:
            result = json.load(response)
    except (OSError, ValueError) as error:
        raise DriveError("Could not read the Apps Script response") from error
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise DriveError("Apps Script rejected the request")
    return result


@lru_cache(maxsize=2)
def _catalog(period):
    try:
        payload = _call("catalog")["catalog"]
        return payload["originals"], payload["index"]
    except (KeyError, TypeError) as error:
        raise DriveError("Invalid analog chart catalog") from error


def catalog():
    return _catalog(int(monotonic() // 300))


def read_original(stamp):
    try:
        payload = base64.b64decode(_call("image", stamp=stamp)["image"], validate=True)
    except (KeyError, TypeError, binascii.Error) as error:
        raise DriveError("Invalid original image") from error
    if not payload.startswith((b"GIF87a", b"GIF89a")):
        raise DriveError("Original is not a GIF")
    return payload
